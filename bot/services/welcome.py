import logging
from datetime import UTC, datetime, timedelta

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message, User

from bot.database.repositories.channels import Channel
from bot.database.repositories.templates import TemplateRecord, TemplateRepo
from bot.database.repositories.users import UserRepo
from bot.keyboards.user import kb_bye_poll
from bot.texts.ru import DEFAULT_BYE_TEXT, DEFAULT_WELCOME_TEXT, esc

logger = logging.getLogger(__name__)


def parse_buttons_text(raw: str) -> list[list[dict[str, str]]]:
    rows: list[list[dict[str, str]]] = []
    for line in raw.strip().splitlines():
        line = line.strip()
        if not line:
            continue
        row: list[dict[str, str]] = []
        for chunk in line.split(";"):
            chunk = chunk.strip()
            if "|" not in chunk:
                continue
            label, url = chunk.split("|", 1)
            label = label.strip()
            url = url.strip()
            if label and (url.startswith("http://") or url.startswith("https://") or url.startswith("tg://")):
                row.append({"text": label, "url": url})
        if row:
            rows.append(row)
    return rows


def build_url_markup(buttons: list[list[dict[str, str]]]) -> InlineKeyboardMarkup | None:
    if not buttons:
        return None
    kb_rows: list[list[InlineKeyboardButton]] = []
    for row in buttons:
        btns = [
            InlineKeyboardButton(text=str(b["text"]), url=str(b["url"]))
            for b in row
            if b.get("text") and b.get("url")
        ]
        if btns:
            kb_rows.append(btns)
    return InlineKeyboardMarkup(inline_keyboard=kb_rows) if kb_rows else None


def render_template_text(
    template_text: str,
    channel_title: str,
    first_name: str,
    last_name: str = "",
    username: str | None = None,
) -> str:
    full_name = " ".join(p for p in (first_name, last_name) if p).strip() or "пользователь"
    uname_display = f"@{username.lstrip('@')}" if username else (first_name or "друг")
    replacements = {
        "{first_name}": esc(first_name or "друг"),
        "{full_name}": esc(full_name),
        "{username}": esc(uname_display),
        "{channel_title}": esc(channel_title),
    }
    out = template_text
    for key, val in replacements.items():
        out = out.replace(key, val)
    return out


def extract_content_from_message(msg: Message) -> tuple[str, str | None, str]:
    text = msg.html_text or ""
    if msg.photo:
        return "photo", msg.photo[-1].file_id, text
    if msg.video:
        return "video", msg.video.file_id, text
    if msg.animation:
        return "animation", msg.animation.file_id, text
    if msg.video_note:
        return "video_note", msg.video_note.file_id, ""
    if msg.document:
        return "document", msg.document.file_id, text
    return "text", None, text


class WelcomeService:
    def __init__(self, bot: Bot, template_repo: TemplateRepo, user_repo: UserRepo) -> None:
        self.bot = bot
        self.template_repo = template_repo
        self.user_repo = user_repo

    async def pick_welcome_template(
        self,
        channel: Channel,
        invite_link_id: int | None,
    ) -> TemplateRecord | None:
        if invite_link_id is not None:
            link_tpl = await self.template_repo.get_slot(
                channel.chat_id, step_order=0, variant="A", invite_link_id=invite_link_id
            )
            if link_tpl is not None and link_tpl.is_active:
                return link_tpl

        tpl_a = await self.template_repo.get_slot(channel.chat_id, step_order=0, variant="A")
        if channel.ab_welcome_enabled:
            tpl_b = await self.template_repo.get_slot(channel.chat_id, step_order=0, variant="B")
            if tpl_a and tpl_a.is_active and tpl_b and tpl_b.is_active:
                chosen = tpl_a if tpl_a.ab_sent_count <= tpl_b.ab_sent_count else tpl_b
                await self.template_repo.increment_ab_count(chosen.id)
                return chosen
            if tpl_b and tpl_b.is_active and (not tpl_a or not tpl_a.is_active):
                return tpl_b
        return tpl_a

    async def send_content(
        self,
        chat_id: int,
        content_type: str,
        text: str,
        file_id: str | None = None,
        reply_markup: InlineKeyboardMarkup | None = None,
        disable_notification: bool = False,
    ) -> Message | None:
        try:
            if content_type == "photo" and file_id:
                return await self.bot.send_photo(
                    chat_id, file_id, caption=text or None, reply_markup=reply_markup,
                    disable_notification=disable_notification,
                )
            if content_type == "video" and file_id:
                return await self.bot.send_video(
                    chat_id, file_id, caption=text or None, reply_markup=reply_markup,
                    disable_notification=disable_notification,
                )
            if content_type == "animation" and file_id:
                return await self.bot.send_animation(
                    chat_id, file_id, caption=text or None, reply_markup=reply_markup,
                    disable_notification=disable_notification,
                )
            if content_type == "video_note" and file_id:
                return await self.bot.send_video_note(
                    chat_id, file_id, reply_markup=reply_markup,
                    disable_notification=disable_notification,
                )
            if content_type == "document" and file_id:
                return await self.bot.send_document(
                    chat_id, file_id, caption=text or None, reply_markup=reply_markup,
                    disable_notification=disable_notification,
                )
            if not text:
                return None
            return await self.bot.send_message(
                chat_id, text, reply_markup=reply_markup,
                disable_notification=disable_notification,
                disable_web_page_preview=True,
            )
        except TelegramForbiddenError:
            await self.user_repo.mark_reachable(chat_id, False)
            return None
        except TelegramBadRequest as e:
            logger.debug("Failed to send content to %s: %s", chat_id, e)
            return None

    async def send_welcome_and_schedule_funnel(
        self,
        target_chat_id: int,
        channel: Channel,
        user: User,
        invite_link_id: int | None = None,
    ) -> None:
        tpl = await self.pick_welcome_template(channel, invite_link_id)
        if tpl is None:
            text = render_template_text(
                DEFAULT_WELCOME_TEXT,
                channel.title,
                user.first_name,
                user.last_name or "",
                user.username,
            )
            await self.send_content(target_chat_id, "text", text)
        elif tpl.is_active:
            text = render_template_text(
                tpl.text,
                channel.title,
                user.first_name,
                user.last_name or "",
                user.username,
            )
            markup = build_url_markup(tpl.buttons)
            await self.send_content(target_chat_id, tpl.content_type, text, tpl.file_id, markup)

        steps = await self.template_repo.list_funnel_steps(channel.chat_id)
        now = datetime.now(UTC)
        for step in steps:
            if not step.is_active:
                continue
            send_at = (now + timedelta(seconds=max(1, step.delay_sec))).isoformat()
            await self.template_repo.enqueue_scheduled(user.id, channel.chat_id, step.id, send_at)

    async def send_bye(self, channel: Channel, user: User, invite_url: str | None = None) -> None:
        tpl = await self.template_repo.get_slot(channel.chat_id, step_order=-1, variant="A")
        if tpl is None or not tpl.is_active:
            return
        raw_text = tpl.text or DEFAULT_BYE_TEXT
        text = render_template_text(
            raw_text,
            channel.title,
            user.first_name,
            user.last_name or "",
            user.username,
        )
        markup = build_url_markup(tpl.buttons) or kb_bye_poll(channel.chat_id, invite_url)
        await self.send_content(user.id, tpl.content_type, text, tpl.file_id, markup)

import logging
from datetime import UTC, datetime

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.types import InlineKeyboardMarkup

from bot.database.repositories.admin import AdminRepo
from bot.texts.ru import parse_tz_offset

logger = logging.getLogger(__name__)


class Notifier:
    def __init__(self, bot: Bot, admin_repo: AdminRepo, owner_id: int) -> None:
        self.bot = bot
        self.admin_repo = admin_repo
        self.owner_id = owner_id

    async def is_quiet_now(self) -> bool:
        cfg = await self.admin_repo.get_setting("quiet_hours", {"enabled": False, "start": "23:00", "end": "08:00"})
        if not cfg or not cfg.get("enabled"):
            return False
        tz_name = await self.admin_repo.get_setting("timezone", "UTC+3")
        tz = parse_tz_offset(str(tz_name))
        now = datetime.now(UTC).astimezone(tz)
        cur_min = now.hour * 60 + now.minute

        sh, sm = (int(x) for x in str(cfg.get("start", "23:00")).split(":"))
        eh, em = (int(x) for x in str(cfg.get("end", "08:00")).split(":"))
        start_m = sh * 60 + sm
        end_m = eh * 60 + em
        if start_m <= end_m:
            return start_m <= cur_min < end_m
        return cur_min >= start_m or cur_min < end_m

    async def notify_owner(
        self,
        text: str,
        reply_markup: InlineKeyboardMarkup | None = None,
    ) -> None:
        silent = await self.is_quiet_now()
        try:
            await self.bot.send_message(
                chat_id=self.owner_id,
                text=text,
                reply_markup=reply_markup,
                disable_notification=silent,
                disable_web_page_preview=True,
            )
        except (TelegramBadRequest, TelegramForbiddenError) as e:
            logger.warning("Failed to notify owner %s: %s", self.owner_id, e)

    async def notify_admins(
        self,
        text: str,
        chat_id: int | None = None,
        reply_markup: InlineKeyboardMarkup | None = None,
    ) -> None:
        silent = await self.is_quiet_now()
        recipients = {self.owner_id}
        for adm in await self.admin_repo.list_admins():
            if chat_id is None or not adm.allowed_channels or chat_id in adm.allowed_channels:
                recipients.add(adm.user_id)

        for uid in recipients:
            try:
                await self.bot.send_message(
                    chat_id=uid,
                    text=text,
                    reply_markup=reply_markup,
                    disable_notification=silent,
                    disable_web_page_preview=True,
                )
            except (TelegramBadRequest, TelegramForbiddenError):
                pass

    async def log_event(self, text: str) -> None:
        log_chat_id = await self.admin_repo.get_setting("log_chat_id")
        if not log_chat_id:
            return
        silent = await self.is_quiet_now()
        try:
            await self.bot.send_message(
                chat_id=int(log_chat_id),
                text=text,
                disable_notification=silent,
                disable_web_page_preview=True,
            )
        except (TelegramBadRequest, TelegramForbiddenError) as e:
            logger.warning("Failed to send to log_chat %s: %s", log_chat_id, e)

from aiogram import Router
from aiogram.types import ChatMemberUpdated, InlineKeyboardButton, InlineKeyboardMarkup

from bot.database.repositories.channels import ChannelRepo
from bot.database.repositories.links import LinkRepo
from bot.database.repositories.members import MemberRepo
from bot.database.repositories.templates import TemplateRepo
from bot.database.repositories.users import UserRepo
from bot.keyboards.callbacks import NavCB
from bot.services.notifier import Notifier
from bot.services.welcome import WelcomeService
from bot.texts.ru import ALERT_CHANNEL_DETECTED, ALERT_NO_RIGHTS, esc

router = Router(name="chat_members")

ACTIVE_MEMBER_STATUSES = {"member", "administrator", "creator", "restricted"}


def _kb_new_channel(chat_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Настроить канал",
                    callback_data=NavCB(screen="ch", id=chat_id).pack(),
                ),
                InlineKeyboardButton(
                    text="Скрыть",
                    callback_data=NavCB(screen="dismiss").pack(),
                ),
            ]
        ]
    )


@router.my_chat_member()
async def on_my_chat_member(
    event: ChatMemberUpdated,
    channel_repo: ChannelRepo,
    notifier: Notifier,
) -> None:
    chat = event.chat
    if chat.type not in ("channel", "supergroup"):
        return

    new_m = event.new_chat_member
    if new_m.status == "administrator":
        ch, is_new = await channel_repo.upsert(chat.id, chat.title or str(chat.id), chat.username)
        can_invite = bool(getattr(new_m, "can_invite_users", False))
        if not can_invite:
            await notifier.notify_admins(ALERT_NO_RIGHTS.format(title=esc(ch.title)), chat_id=chat.id)
        if is_new:
            text = ALERT_CHANNEL_DETECTED.format(title=esc(ch.title), chat_id=ch.chat_id)
            await notifier.notify_admins(text, chat_id=ch.chat_id, reply_markup=_kb_new_channel(ch.chat_id))
            await notifier.log_event(text)
    elif new_m.status in ("left", "kicked", "member", "restricted"):
        await channel_repo.set_active(chat.id, False)


@router.chat_member()
async def on_chat_member(
    event: ChatMemberUpdated,
    channel_repo: ChannelRepo,
    user_repo: UserRepo,
    member_repo: MemberRepo,
    link_repo: LinkRepo,
    template_repo: TemplateRepo,
    welcome: WelcomeService,
) -> None:
    chat = event.chat
    if chat.type not in ("channel", "supergroup"):
        return

    old_st = event.old_chat_member.status
    new_st = event.new_chat_member.status
    user = event.new_chat_member.user
    if user.is_bot:
        return

    await user_repo.upsert(user.id, user.username, user.first_name, user.last_name or "")

    was_in = old_st in ACTIVE_MEMBER_STATUSES
    now_in = new_st in ACTIVE_MEMBER_STATUSES

    if not was_in and now_in:
        link_id: int | None = None
        if event.invite_link is not None:
            link = await link_repo.upsert(
                chat_id=chat.id,
                invite_url=event.invite_link.invite_link,
                name=event.invite_link.name or "",
            )
            link_id = link.id
        await member_repo.record_join(chat.id, user.id, link_id)
    elif was_in and not now_in:
        await member_repo.record_leave(chat.id, user.id)
        await template_repo.cancel_funnel_for_user(chat.id, user.id)
        ch = await channel_repo.get(chat.id)
        if ch is not None:
            await welcome.send_bye(ch, user)

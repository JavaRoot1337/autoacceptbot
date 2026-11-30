from datetime import UTC, datetime

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.database.repositories.admin import AdminRecord
from bot.database.repositories.channels import ChannelRepo
from bot.database.repositories.requests import RequestRepo
from bot.database.repositories.users import UserRepo
from bot.keyboards.admin import kb_main_menu
from bot.keyboards.callbacks import NavCB
from bot.middlewares.auth import IsAdminFilter, allowed_channel_ids
from bot.services.ui import UIManager
from bot.texts.ru import fmt_num, parse_tz_offset

router = Router(name="admin_start")
router.message.filter(IsAdminFilter(True))
router.callback_query.filter(IsAdminFilter(True))


async def render_main_menu_text(
    channel_repo: ChannelRepo,
    request_repo: RequestRepo,
    user_repo: UserRepo,
    allowed_ids: list[int] | None,
) -> tuple[str, int]:
    channels = await channel_repo.list_for_admin(allowed_ids)
    active_cnt = sum(1 for ch in channels if ch.mode != "hold")
    tz = parse_tz_offset("UTC+3")
    today_start = (
        datetime.now(UTC).astimezone(tz).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)
    )
    stats_today = await request_repo.count_stats(since_iso=today_start.isoformat())
    buf_total = await request_repo.count_hold()
    total_users, reachable_users = await user_repo.count_totals()

    text = (
        "<b>Панель управления</b>\n\n"
        f"Каналов: {len(channels)} (активных: {active_cnt})\n"
        f"Заявок сегодня: {fmt_num(stats_today['total'])} | В буфере: {fmt_num(buf_total)}\n"
        f"В базе: {fmt_num(total_users)} (доступны для рассылки: {fmt_num(reachable_users)})"
    )
    return text, len(channels)


async def show_main_menu(
    user_id: int,
    is_owner: bool,
    admin_record: AdminRecord | None,
    channel_repo: ChannelRepo,
    request_repo: RequestRepo,
    user_repo: UserRepo,
    ui: UIManager,
    prefer_message: Message | None = None,
) -> None:
    allowed = allowed_channel_ids(is_owner, admin_record)
    text, ch_count = await render_main_menu_text(channel_repo, request_repo, user_repo, allowed)
    await ui.show_screen(
        user_id=user_id,
        text=text,
        reply_markup=kb_main_menu(ch_count, is_owner, admin_record),
        prefer_message=prefer_message,
    )


@router.message(CommandStart())
async def on_admin_start(
    message: Message,
    state: FSMContext,
    is_admin: bool,
    is_owner: bool,
    admin_record: AdminRecord | None,
    channel_repo: ChannelRepo,
    request_repo: RequestRepo,
    user_repo: UserRepo,
    ui: UIManager,
) -> None:
    if not is_admin or message.from_user is None or message.chat.type != "private":
        return
    await state.clear()
    await ui.delete_user_message(message)
    await show_main_menu(
        message.from_user.id,
        is_owner,
        admin_record,
        channel_repo,
        request_repo,
        user_repo,
        ui,
    )


@router.callback_query(NavCB.filter(F.screen == "menu"))
async def on_nav_menu(
    cq: CallbackQuery,
    state: FSMContext,
    is_admin: bool,
    is_owner: bool,
    admin_record: AdminRecord | None,
    channel_repo: ChannelRepo,
    request_repo: RequestRepo,
    user_repo: UserRepo,
    ui: UIManager,
) -> None:
    if not is_admin:
        await cq.answer()
        return
    await state.clear()
    await cq.answer()
    await show_main_menu(
        cq.from_user.id,
        is_owner,
        admin_record,
        channel_repo,
        request_repo,
        user_repo,
        ui,
        prefer_message=cq.message if isinstance(cq.message, Message) else None,
    )


@router.callback_query(NavCB.filter(F.screen == "dismiss"))
async def on_dismiss(cq: CallbackQuery) -> None:
    await cq.answer()
    if isinstance(cq.message, Message):
        try:
            await cq.message.delete()
        except (TelegramBadRequest, TelegramForbiddenError):
            pass

from datetime import UTC, datetime, timedelta

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from bot.database.repositories.admin import AdminRecord
from bot.database.repositories.channels import ChannelRepo
from bot.database.repositories.members import MemberRepo
from bot.database.repositories.requests import RequestRepo
from bot.database.repositories.users import UserRepo
from bot.keyboards.admin import kb_stats
from bot.keyboards.callbacks import NavCB, StatCB
from bot.middlewares.auth import IsAdminFilter, allowed_channel_ids
from bot.services.exporter import build_stats_json, build_users_csv
from bot.services.ui import UIManager
from bot.texts.ru import esc, fmt_num, parse_tz_offset

router = Router(name="admin_stats")
router.message.filter(IsAdminFilter(True))
router.callback_query.filter(IsAdminFilter(True))

PERIOD_NAMES = {
    "today": "Сегодня",
    "yesterday": "Вчера",
    "7d": "7 дней",
    "30d": "30 дней",
    "all": "Всё время",
}


def _period_bounds(period: str) -> tuple[str | None, str | None]:
    tz = parse_tz_offset("UTC+3")
    now_local = datetime.now(UTC).astimezone(tz)
    today_start = now_local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)

    if period == "today":
        return today_start.isoformat(), None
    if period == "yesterday":
        y_start = (now_local - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)
        return y_start.isoformat(), today_start.isoformat()
    if period == "7d":
        return (datetime.now(UTC) - timedelta(days=7)).isoformat(), None
    if period == "30d":
        return (datetime.now(UTC) - timedelta(days=30)).isoformat(), None
    return None, None


async def show_stats_screen(
    user_id: int,
    period: str,
    chat_id: int,
    is_owner: bool,
    admin_record: AdminRecord | None,
    channel_repo: ChannelRepo,
    request_repo: RequestRepo,
    member_repo: MemberRepo,
    user_repo: UserRepo,
    ui: UIManager,
    prefer: Message | None = None,
) -> None:
    allowed = allowed_channel_ids(is_owner, admin_record)
    channels = await channel_repo.list_for_admin(allowed)
    since_iso, until_iso = _period_bounds(period)
    target_ch = chat_id if chat_id != 0 else None

    st = await request_repo.count_stats(since_iso, until_iso, target_ch)
    left_cnt = await member_repo.count_left_since(since_iso, until_iso, target_ch)
    new_users = await user_repo.count_new_since(since_iso or "1970-01-01", until_iso)

    approved = st["approved"]
    retention = round(max(0.0, ((approved - left_cnt) / approved) * 100), 1) if approved > 0 else 100.0
    ch_title = "Все каналы" if chat_id == 0 else next((c.title for c in channels if c.chat_id == chat_id), str(chat_id))

    text = (
        f"<b>Статистика — {esc(ch_title)} ({PERIOD_NAMES.get(period, period)})</b>\n\n"
        f"Заявок: {fmt_num(st['total'])}\n"
        f"Одобрено: {fmt_num(approved)} | Отклонено: {fmt_num(st['declined'])} | В буфере: {fmt_num(st['buffered'])}\n"
        f"Отписок: {fmt_num(left_cnt)} | Удержание: {retention}%\n"
        f"Новых в базе ЛС: {fmt_num(new_users)}"
    )
    await ui.show_screen(user_id, text, kb_stats(period, chat_id, channels), prefer)


@router.callback_query(NavCB.filter(F.screen == "stats"))
async def on_nav_stats(
    cq: CallbackQuery,
    state: FSMContext,
    is_owner: bool,
    admin_record: AdminRecord | None,
    channel_repo: ChannelRepo,
    request_repo: RequestRepo,
    member_repo: MemberRepo,
    user_repo: UserRepo,
    ui: UIManager,
) -> None:
    await state.clear()
    await cq.answer()
    await show_stats_screen(
        cq.from_user.id,
        "7d",
        0,
        is_owner,
        admin_record,
        channel_repo,
        request_repo,
        member_repo,
        user_repo,
        ui,
        cq.message if isinstance(cq.message, Message) else None,
    )


@router.callback_query(StatCB.filter())
async def on_stats_action(
    cq: CallbackQuery,
    callback_data: StatCB,
    bot: Bot,
    is_owner: bool,
    admin_record: AdminRecord | None,
    channel_repo: ChannelRepo,
    request_repo: RequestRepo,
    member_repo: MemberRepo,
    user_repo: UserRepo,
    ui: UIManager,
) -> None:
    period = callback_data.period
    chat_id = callback_data.chat_id
    act = callback_data.action
    prefer = cq.message if isinstance(cq.message, Message) else None

    if act == "csv":
        rows = await user_repo.export_all(chat_id if chat_id != 0 else None)
        await cq.answer()
        await bot.send_document(
            cq.from_user.id, BufferedInputFile(build_users_csv(rows), filename="users_export.csv")
        )
        return

    if act == "json":
        since_iso, until_iso = _period_bounds(period)
        target_ch = chat_id if chat_id != 0 else None
        payload = {
            "period": period,
            "chat_id": target_ch,
            "requests": await request_repo.count_stats(since_iso, until_iso, target_ch),
            "left": await member_repo.count_left_since(since_iso, until_iso, target_ch),
            "users": await user_repo.export_all(target_ch),
        }
        await cq.answer()
        await bot.send_document(
            cq.from_user.id, BufferedInputFile(build_stats_json(payload), filename="stats_export.json")
        )
        return

    if act == "cycle_ch":
        allowed = allowed_channel_ids(is_owner, admin_record)
        channels = await channel_repo.list_for_admin(allowed)
        ids = [0, *[c.chat_id for c in channels]]
        idx = ids.index(chat_id) if chat_id in ids else 0
        chat_id = ids[(idx + 1) % len(ids)]

    await cq.answer()
    await show_stats_screen(
        cq.from_user.id,
        period,
        chat_id,
        is_owner,
        admin_record,
        channel_repo,
        request_repo,
        member_repo,
        user_repo,
        ui,
        prefer,
    )

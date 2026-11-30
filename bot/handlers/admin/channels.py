import re
from datetime import UTC, datetime

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.database.repositories.admin import AdminRecord
from bot.database.repositories.channels import Channel, ChannelRepo
from bot.database.repositories.requests import RequestRepo
from bot.handlers.admin.states import AdminStates
from bot.keyboards.admin import (
    kb_cancel,
    kb_channel_buffer,
    kb_channel_card,
    kb_channel_mode,
    kb_channel_schedule,
    kb_channels_list,
)
from bot.keyboards.callbacks import ChanActCB, NavCB
from bot.middlewares.auth import IsAdminFilter, allowed_channel_ids, has_perm
from bot.services.approve_queue import ApproveQueue, QueueTask
from bot.services.notifier import Notifier
from bot.services.ui import UIManager
from bot.texts.ru import MODE_LABELS, esc, fmt_duration, format_delay_label, parse_tz_offset

router = Router(name="admin_channels")
router.message.filter(IsAdminFilter(True))
router.callback_query.filter(IsAdminFilter(True))

TIMEZONES = ["UTC+3", "UTC+2", "UTC+4", "UTC+5", "UTC+0", "UTC+6", "UTC-5"]


def parse_delay_input(raw: str) -> tuple[int, int] | None:
    text = raw.strip().lower().replace("–", "-")
    m = re.fullmatch(r"(\d+)(m)?(?:\s*-\s*(\d+)(m)?)?", text)
    if not m:
        return None
    v1 = int(m.group(1)) * (60 if m.group(2) == "m" else 1)
    if m.group(3) is None:
        if v1 < 0 or v1 > 86400:
            return None
        return v1, v1
    v2 = int(m.group(3)) * (60 if m.group(4) == "m" else 1)
    if v1 < 0 or v2 > 86400 or v1 > v2:
        return None
    return v1, v2


async def _show_channels_list(
    user_id: int,
    is_owner: bool,
    admin_record: AdminRecord | None,
    channel_repo: ChannelRepo,
    request_repo: RequestRepo,
    ui: UIManager,
    prefer_message: Message | None = None,
) -> None:
    allowed = allowed_channel_ids(is_owner, admin_record)
    channels = await channel_repo.list_for_admin(allowed)
    tz = parse_tz_offset("UTC+3")
    today_iso = (
        datetime.now(UTC).astimezone(tz).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC).isoformat()
    )

    lines = ["<b>Каналы</b>\n"]
    if not channels:
        lines.append("Подключённых каналов пока нет.")
    for ch in channels:
        dot = "○" if ch.mode == "hold" else "●"
        mode_lbl = MODE_LABELS.get(ch.mode, ch.mode)
        if ch.mode == "hold":
            buf = await request_repo.count_hold(ch.chat_id)
            lines.append(f"{dot} {esc(ch.title)} — {mode_lbl} | буфер: {buf}")
        else:
            st = await request_repo.count_stats(since_iso=today_iso, chat_id=ch.chat_id)
            lines.append(f"{dot} {esc(ch.title)} — {mode_lbl} | сегодня: {st['total']}")

    lines.append(
        "\nЧтобы добавить канал, назначьте бота администратором с правом «Пригласительные ссылки»."
    )
    await ui.show_screen(
        user_id=user_id,
        text="\n".join(lines),
        reply_markup=kb_channels_list(channels),
        prefer_message=prefer_message,
    )


async def show_channel_card(
    user_id: int,
    ch: Channel,
    request_repo: RequestRepo,
    ui: UIManager,
    prefer_message: Message | None = None,
) -> None:
    buf = await request_repo.count_hold(ch.chat_id)
    mode_lbl = MODE_LABELS.get(ch.mode, ch.mode)
    if ch.mode == "delay":
        mode_lbl = f"{mode_lbl} ({format_delay_label(ch.delay_min, ch.delay_max)})"
    cap_lbl = "Вкл" if ch.captcha.get("enabled") else "Выкл"
    op_cnt = len(ch.op_channels) if ch.op_enabled else 0
    op_lbl = f"{op_cnt} кан." if op_cnt > 0 else "Выкл"
    ar_on = "Вкл" if ch.antiraid.get("enabled", True) else "Выкл"
    ar_lbl = f"{ar_on} ({ch.antiraid.get('threshold', 50)} / {ch.antiraid.get('window_sec', 60)} сек)"

    text = (
        f"<b>Канал: {esc(ch.title)}</b>\n"
        f"ID: <code>{ch.chat_id}</code>\n\n"
        f"Режим: {mode_lbl}\n"
        f"Капча: {cap_lbl} | ОП: {op_lbl}\n"
        f"Анти-рейд: {ar_lbl}\n"
        f"Буфер заявок: {buf}"
    )
    await ui.show_screen(
        user_id=user_id,
        text=text,
        reply_markup=kb_channel_card(ch.chat_id, buf),
        prefer_message=prefer_message,
    )


async def show_mode_screen(user_id: int, ch: Channel, ui: UIManager, prefer: Message | None = None) -> None:
    mode_lbl = MODE_LABELS.get(ch.mode, ch.mode)
    text = (
        f"<b>Режим приёма — {esc(ch.title)}</b>\n"
        f"Текущий: {mode_lbl}\n\n"
        "• Мгновенный — одобрение сразу через очередь.\n"
        "• Отложенный — одобрение через заданный интервал.\n"
        "• Пауза — заявки копятся в буфере до ручного решения."
    )
    await ui.show_screen(user_id, text, kb_channel_mode(ch), prefer)


async def show_schedule_screen(user_id: int, ch: Channel, ui: UIManager, prefer: Message | None = None) -> None:
    wh = ch.work_hours
    wh_lbl = f"{wh.get('start', '09:00')} – {wh.get('end', '23:00')} ({ch.timezone})" if wh.get("enabled") else "Круглосуточно"
    outside = "копить и принять утром" if wh.get("enabled") else "—"
    text = (
        f"<b>Задержка и график — {esc(ch.title)}</b>\n\n"
        f"Задержка: {format_delay_label(ch.delay_min, ch.delay_max)}\n"
        f"Окно работы: {wh_lbl}\n"
        f"Вне окна: {outside}"
    )
    await ui.show_screen(user_id, text, kb_channel_schedule(ch), prefer)


async def show_buffer_screen(
    user_id: int, ch: Channel, request_repo: RequestRepo, ui: UIManager, prefer: Message | None = None
) -> None:
    cnt = await request_repo.count_hold(ch.chat_id)
    oldest = await request_repo.oldest_hold(ch.chat_id)
    if oldest is not None:
        dt = datetime.fromisoformat(oldest.created_at).astimezone(parse_tz_offset(ch.timezone))
        ago_sec = max(0, int((datetime.now(UTC) - datetime.fromisoformat(oldest.created_at)).total_seconds()))
        oldest_line = f"Самая старая заявка: {dt.strftime('%H:%M')} ({fmt_duration(ago_sec)} назад)"
    else:
        oldest_line = "Самая старая заявка: —"

    text = (
        f"<b>Буфер заявок — {esc(ch.title)}</b>\n\n"
        f"Ожидают решения: {cnt}\n"
        f"{oldest_line}"
    )
    await ui.show_screen(user_id, text, kb_channel_buffer(ch.chat_id, cnt), prefer)


@router.callback_query(NavCB.filter(F.screen == "chs"))
async def on_channels_list(
    cq: CallbackQuery,
    state: FSMContext,
    is_owner: bool,
    admin_record: AdminRecord | None,
    channel_repo: ChannelRepo,
    request_repo: RequestRepo,
    ui: UIManager,
) -> None:
    await state.clear()
    await cq.answer()
    await _show_channels_list(
        cq.from_user.id,
        is_owner,
        admin_record,
        channel_repo,
        request_repo,
        ui,
        cq.message if isinstance(cq.message, Message) else None,
    )


@router.callback_query(NavCB.filter(F.screen == "chs_sync"))
async def on_channels_sync(
    cq: CallbackQuery,
    bot: Bot,
    is_owner: bool,
    admin_record: AdminRecord | None,
    channel_repo: ChannelRepo,
    request_repo: RequestRepo,
    ui: UIManager,
) -> None:
    channels = await channel_repo.list_all(only_active=False)
    for ch in channels:
        try:
            chat = await bot.get_chat(ch.chat_id)
            me = await bot.get_chat_member(ch.chat_id, bot.id)
            if me.status == "administrator":
                await channel_repo.upsert(ch.chat_id, chat.title or ch.title, chat.username)
            else:
                await channel_repo.set_active(ch.chat_id, False)
        except (TelegramBadRequest, TelegramForbiddenError):
            await channel_repo.set_active(ch.chat_id, False)

    await cq.answer("Список обновлён.")
    await _show_channels_list(
        cq.from_user.id,
        is_owner,
        admin_record,
        channel_repo,
        request_repo,
        ui,
        cq.message if isinstance(cq.message, Message) else None,
    )


@router.callback_query(NavCB.filter(F.screen == "ch"))
async def on_channel_card(
    cq: CallbackQuery,
    callback_data: NavCB,
    state: FSMContext,
    channel_repo: ChannelRepo,
    request_repo: RequestRepo,
    ui: UIManager,
) -> None:
    await state.clear()
    ch = await channel_repo.get(callback_data.id)
    if ch is None:
        await cq.answer("Канал не найден.", show_alert=True)
        return
    await cq.answer()
    await show_channel_card(
        cq.from_user.id, ch, request_repo, ui, cq.message if isinstance(cq.message, Message) else None
    )


@router.callback_query(NavCB.filter(F.screen == "ch_mode"))
async def on_nav_mode(
    cq: CallbackQuery, callback_data: NavCB, channel_repo: ChannelRepo, ui: UIManager
) -> None:
    ch = await channel_repo.get(callback_data.id)
    if ch is None:
        await cq.answer("Канал не найден.", show_alert=True)
        return
    await cq.answer()
    await show_mode_screen(cq.from_user.id, ch, ui, cq.message if isinstance(cq.message, Message) else None)


@router.callback_query(NavCB.filter(F.screen == "ch_sched"))
async def on_nav_sched(
    cq: CallbackQuery, callback_data: NavCB, state: FSMContext, channel_repo: ChannelRepo, ui: UIManager
) -> None:
    await state.clear()
    ch = await channel_repo.get(callback_data.id)
    if ch is None:
        await cq.answer("Канал не найден.", show_alert=True)
        return
    await cq.answer()
    await show_schedule_screen(
        cq.from_user.id, ch, ui, cq.message if isinstance(cq.message, Message) else None
    )


@router.callback_query(NavCB.filter(F.screen == "ch_buf"))
async def on_nav_buf(
    cq: CallbackQuery,
    callback_data: NavCB,
    state: FSMContext,
    channel_repo: ChannelRepo,
    request_repo: RequestRepo,
    ui: UIManager,
) -> None:
    await state.clear()
    ch = await channel_repo.get(callback_data.id)
    if ch is None:
        await cq.answer("Канал не найден.", show_alert=True)
        return
    await cq.answer()
    await show_buffer_screen(
        cq.from_user.id, ch, request_repo, ui, cq.message if isinstance(cq.message, Message) else None
    )


@router.callback_query(ChanActCB.filter())
async def on_channel_action(
    cq: CallbackQuery,
    callback_data: ChanActCB,
    state: FSMContext,
    is_owner: bool,
    admin_record: AdminRecord | None,
    channel_repo: ChannelRepo,
    request_repo: RequestRepo,
    approve_queue: ApproveQueue,
    notifier: Notifier,
    ui: UIManager,
) -> None:
    ch = await channel_repo.get(callback_data.chat_id)
    if ch is None:
        await cq.answer("Канал не найден.", show_alert=True)
        return

    act = callback_data.action
    prefer = cq.message if isinstance(cq.message, Message) else None

    if act == "mode":
        if not has_perm(is_owner, admin_record, "channels"):
            await cq.answer("Нет прав на настройку канала.", show_alert=True)
            return
        await channel_repo.set_mode(ch.chat_id, callback_data.val)
        await notifier.log_event(f"Режим {ch.title} изменён на {callback_data.val} (админ {cq.from_user.id})")
        ch = await channel_repo.get(ch.chat_id) or ch
        await cq.answer("Режим обновлён.")
        await show_mode_screen(cq.from_user.id, ch, ui, prefer)
        return

    if act in ("hlim", "dlim"):
        await cq.answer()
        await state.update_data(chat_id=ch.chat_id)
        await state.set_state(
            AdminStates.waiting_hourly_limit if act == "hlim" else AdminStates.waiting_daily_limit
        )
        label = "в час" if act == "hlim" else "в сутки"
        await ui.show_screen(
            cq.from_user.id,
            f"Отправьте максимальное число одобрений {label} (0 — выключить лимит).",
            kb_cancel("ch_mode", ch.chat_id),
            prefer,
        )
        return

    if act == "delay_set":
        await cq.answer()
        await state.update_data(chat_id=ch.chat_id)
        await state.set_state(AdminStates.waiting_delay)
        await ui.show_screen(
            cq.from_user.id,
            "Отправьте задержку в секундах одним числом (например, 30) или диапазоном (например, 10-60).\n"
            "Для минут добавьте m (например, 5m или 2m-10m).",
            kb_cancel("ch_sched", ch.chat_id),
            prefer,
        )
        return

    if act == "delay_rst":
        await channel_repo.set_delay(ch.chat_id, 0, 0)
        ch = await channel_repo.get(ch.chat_id) or ch
        await cq.answer("Задержка сброшена.")
        await show_schedule_screen(cq.from_user.id, ch, ui, prefer)
        return

    if act == "wh_tog":
        wh = dict(ch.work_hours)
        wh["enabled"] = not bool(wh.get("enabled", False))
        await channel_repo.set_work_hours(ch.chat_id, wh)
        ch = await channel_repo.get(ch.chat_id) or ch
        await cq.answer("Окно работы переключено.")
        await show_schedule_screen(cq.from_user.id, ch, ui, prefer)
        return

    if act == "wh_set":
        await cq.answer()
        await state.update_data(chat_id=ch.chat_id)
        await state.set_state(AdminStates.waiting_work_hours)
        await ui.show_screen(
            cq.from_user.id,
            "Отправьте окно работы в формате ЧЧ:ММ-ЧЧ:ММ (например, 09:00-23:00).",
            kb_cancel("ch_sched", ch.chat_id),
            prefer,
        )
        return

    if act == "tz_set":
        idx = TIMEZONES.index(ch.timezone) if ch.timezone in TIMEZONES else -1
        new_tz = TIMEZONES[(idx + 1) % len(TIMEZONES)]
        await channel_repo.set_work_hours(ch.chat_id, ch.work_hours, timezone=new_tz)
        ch = await channel_repo.get(ch.chat_id) or ch
        await cq.answer(f"Часовой пояс: {new_tz}")
        await show_schedule_screen(cq.from_user.id, ch, ui, prefer)
        return

    if act == "buf_all":
        reqs = await request_repo.list_hold(ch.chat_id)
        for r in reqs:
            await request_repo.update_status(r.id, "queued")
            approve_queue.enqueue(QueueTask("approve", r.id, ch.chat_id, r.user_id))
        await cq.answer(f"В очередь отправлено: {len(reqs)}")
        await show_buffer_screen(cq.from_user.id, ch, request_repo, ui, prefer)
        return

    if act == "buf_dec":
        reqs = await request_repo.list_hold(ch.chat_id)
        for r in reqs:
            approve_queue.enqueue(QueueTask("decline", r.id, ch.chat_id, r.user_id, send_welcome=False))
        await cq.answer(f"На отклонение: {len(reqs)}")
        await show_buffer_screen(cq.from_user.id, ch, request_repo, ui, prefer)
        return

    if act == "buf_n":
        await cq.answer()
        await state.update_data(chat_id=ch.chat_id)
        await state.set_state(AdminStates.waiting_buffer_n)
        await ui.show_screen(
            cq.from_user.id,
            "Сколько первых заявок из буфера принять? Отправьте целое число.",
            kb_cancel("ch_buf", ch.chat_id),
            prefer,
        )
        return

    if act == "raid_cap":
        cap = dict(ch.captcha)
        cap["enabled"] = True
        await channel_repo.set_captcha(ch.chat_id, cap)
        await channel_repo.set_mode(ch.chat_id, "instant")
        await cq.answer("Включена капча и снята пауза.")
        return

    if act == "raid_off":
        await channel_repo.set_mode(ch.chat_id, "instant")
        await cq.answer("Пауза снята (режим: Мгновенный).")
        return

    if act == "disable":
        await channel_repo.set_active(ch.chat_id, False)
        await cq.answer("Канал отключён от панели.")
        await _show_channels_list(
            cq.from_user.id, is_owner, admin_record, channel_repo, request_repo, ui, prefer
        )


@router.message(AdminStates.waiting_delay)
async def on_delay_input(
    message: Message, state: FSMContext, channel_repo: ChannelRepo, ui: UIManager
) -> None:
    if message.from_user is None or not message.text:
        return
    await ui.delete_user_message(message)
    data = await state.get_data()
    chat_id = int(data["chat_id"])
    parsed = parse_delay_input(message.text)
    if parsed is None:
        await ui.show_screen(
            message.from_user.id,
            "Нужно целое число от 0 до 86400 (в секундах) или интервал вида 10-60.\n"
            "Попробуйте ещё раз или нажмите «Отмена».",
            kb_cancel("ch_sched", chat_id),
        )
        return
    await channel_repo.set_delay(chat_id, parsed[0], parsed[1])
    await state.clear()
    ch = await channel_repo.get(chat_id)
    if ch is not None:
        await show_schedule_screen(message.from_user.id, ch, ui)


@router.message(AdminStates.waiting_work_hours)
async def on_work_hours_input(
    message: Message, state: FSMContext, channel_repo: ChannelRepo, ui: UIManager
) -> None:
    if message.from_user is None or not message.text:
        return
    await ui.delete_user_message(message)
    data = await state.get_data()
    chat_id = int(data["chat_id"])
    m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)\s*-\s*([01]?\d|2[0-3]):([0-5]\d)", message.text.strip())
    if not m:
        await ui.show_screen(
            message.from_user.id,
            "Неверный формат. Отправьте часы вида 09:00-23:00.",
            kb_cancel("ch_sched", chat_id),
        )
        return
    start_s = f"{int(m.group(1)):02d}:{m.group(2)}"
    end_s = f"{int(m.group(3)):02d}:{m.group(4)}"
    ch = await channel_repo.get(chat_id)
    if ch is not None:
        wh = {"enabled": True, "start": start_s, "end": end_s}
        await channel_repo.set_work_hours(chat_id, wh)
        ch = await channel_repo.get(chat_id) or ch
        await state.clear()
        await show_schedule_screen(message.from_user.id, ch, ui)


@router.message(AdminStates.waiting_hourly_limit)
@router.message(AdminStates.waiting_daily_limit)
async def on_limit_input(
    message: Message, state: FSMContext, channel_repo: ChannelRepo, ui: UIManager
) -> None:
    if message.from_user is None or not message.text:
        return
    await ui.delete_user_message(message)
    data = await state.get_data()
    chat_id = int(data["chat_id"])
    if not message.text.strip().isdigit():
        await ui.show_screen(
            message.from_user.id,
            "Нужно целое число от 0 и выше.",
            kb_cancel("ch_mode", chat_id),
        )
        return
    val = int(message.text.strip())
    cur_state = await state.get_state()
    if cur_state == AdminStates.waiting_hourly_limit.state:
        await channel_repo.set_limits(chat_id, hourly=val)
    else:
        await channel_repo.set_limits(chat_id, daily=val)
    await state.clear()
    ch = await channel_repo.get(chat_id)
    if ch is not None:
        await show_mode_screen(message.from_user.id, ch, ui)


@router.message(AdminStates.waiting_buffer_n)
async def on_buffer_n_input(
    message: Message,
    state: FSMContext,
    channel_repo: ChannelRepo,
    request_repo: RequestRepo,
    approve_queue: ApproveQueue,
    ui: UIManager,
) -> None:
    if message.from_user is None or not message.text:
        return
    await ui.delete_user_message(message)
    data = await state.get_data()
    chat_id = int(data["chat_id"])
    if not message.text.strip().isdigit() or int(message.text.strip()) <= 0:
        await ui.show_screen(
            message.from_user.id,
            "Нужно целое положительное число.",
            kb_cancel("ch_buf", chat_id),
        )
        return
    n = int(message.text.strip())
    reqs = await request_repo.list_hold(chat_id, limit=n)
    for r in reqs:
        await request_repo.update_status(r.id, "queued")
        approve_queue.enqueue(QueueTask("approve", r.id, chat_id, r.user_id))
    await state.clear()
    ch = await channel_repo.get(chat_id)
    if ch is not None:
        await show_buffer_screen(message.from_user.id, ch, request_repo, ui)

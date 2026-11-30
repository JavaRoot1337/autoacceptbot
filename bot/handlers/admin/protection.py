import re

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.database.repositories.channels import Channel, ChannelRepo
from bot.database.repositories.lists import ListRepo
from bot.handlers.admin.states import AdminStates
from bot.keyboards.admin import (
    kb_cancel,
    kb_channel_captcha,
    kb_channel_filters,
    kb_channel_op,
    kb_list_manage,
    kb_lists_home,
)
from bot.keyboards.callbacks import ListCB, NavCB, ProtCB
from bot.middlewares.auth import IsAdminFilter
from bot.services.ui import UIManager
from bot.texts.ru import CAPTCHA_TYPE_LABELS, esc

router = Router(name="admin_protection")
router.message.filter(IsAdminFilter(True))
router.callback_query.filter(IsAdminFilter(True))


async def show_captcha_screen(user_id: int, ch: Channel, ui: UIManager, prefer: Message | None = None) -> None:
    cap = ch.captcha
    st = "Вкл" if cap.get("enabled") else "Выкл"
    ctype = CAPTCHA_TYPE_LABELS.get(str(cap.get("type", "button")), "1 кнопка")
    timeout_m = max(1, int(cap.get("timeout_sec", 600)) // 60)
    t_act = "Напомнить и отклонить" if cap.get("timeout_action") == "remind_decline" else "Отклонить"
    autodel = int(cap.get("auto_delete_sec", 5))
    del_lbl = f"Да (через {autodel} сек)" if autodel > 0 else "Нет"

    text = (
        f"<b>Капча — {esc(ch.title)}</b>\n\n"
        f"Статус: {st}\n"
        f"Тип: {ctype}\n"
        f"Таймаут: {timeout_m} мин\n"
        f"Действие по таймауту: {t_act}\n"
        f"Удалять сообщение капчи: {del_lbl}"
    )
    await ui.show_screen(user_id, text, kb_channel_captcha(ch), prefer)


async def show_op_screen(user_id: int, ch: Channel, ui: UIManager, prefer: Message | None = None) -> None:
    st = "Вкл" if ch.op_enabled else "Выкл"
    lines = [f"<b>Обязательная подписка — {esc(ch.title)}</b>\n", f"Статус: {st}", "Подключённые каналы:"]
    if not ch.op_channels:
        lines.append("— Нет каналов")
    else:
        for i, sp in enumerate(ch.op_channels, start=1):
            lines.append(f"{i}. {esc(str(sp.get('title', '')))} (<code>{sp.get('chat_id')}</code>)")
    err_lbl = "пропускать заявку и писать владельцу" if ch.op_bypass_on_error else "держать заявку и писать владельцу"
    lines.append(f"\nПри ошибке прав в спонсоре: {err_lbl}.")
    await ui.show_screen(user_id, "\n".join(lines), kb_channel_op(ch), prefer)


async def show_filters_screen(user_id: int, ch: Channel, ui: UIManager, prefer: Message | None = None) -> None:
    ar = ch.antiraid
    flt = ch.filters
    ar_on = "Вкл" if ar.get("enabled", True) else "Выкл"
    ar_act = "Капча" if ar.get("action") == "captcha" else "Пауза"
    req_un = "Отклонять" if flt.get("require_username") else "Пропускать"
    sw = flt.get("stop_words", [])
    rx = flt.get("regex_patterns", [])
    act_lbl = "В буфер" if flt.get("action") == "hold" else "Отклонять"
    scripts = "Блокировать" if flt.get("block_foreign_scripts") else "Выкл"
    cd = int(flt.get("cooldown_max", 0))
    cd_lbl = f"макс. {cd} входа / 24 ч" if cd > 0 else "Выкл"

    text = (
        f"<b>Фильтры и анти-рейд — {esc(ch.title)}</b>\n\n"
        f"Анти-рейд: {ar_on} ({ar.get('threshold', 50)} заявок / {ar.get('window_sec', 60)} сек -> {ar_act})\n"
        f"Без @username: {req_un}\n"
        f"Стоп-слова / regex: {len(sw) + len(rx)} шт -> {act_lbl}\n"
        f"Чужие алфавиты (араб./иероглифы): {scripts}\n"
        f"Кулдаун повторов: {cd_lbl}"
    )
    await ui.show_screen(user_id, text, kb_channel_filters(ch), prefer)


async def show_list_screen(user_id: int, kind: str, list_repo: ListRepo, ui: UIManager, prefer: Message | None = None) -> None:
    table = "blacklist" if kind == "bl" else "whitelist"
    title = "Чёрный список (ЧС)" if kind == "bl" else "Белый список (БС)"
    total = await list_repo.count(table)
    recent = await list_repo.list_recent(table, limit=10)
    lines = [f"<b>{title}</b>\n", f"Всего записей: {total}"]
    if recent:
        lines.append("\nПоследние:")
        for row in recent:
            target = str(row["user_id"]) if row["user_id"] else f"@{row['username']}"
            scope = "глоб." if row["chat_id"] is None else f"кан. {row['chat_id']}"
            lines.append(f"• <code>{esc(target)}</code> ({scope})")
    await ui.show_screen(user_id, "\n".join(lines), kb_list_manage(kind), prefer)


@router.callback_query(NavCB.filter(F.screen == "ch_cap"))
async def on_nav_cap(cq: CallbackQuery, callback_data: NavCB, state: FSMContext, channel_repo: ChannelRepo, ui: UIManager) -> None:
    await state.clear()
    ch = await channel_repo.get(callback_data.id)
    if ch is None:
        await cq.answer("Канал не найден.", show_alert=True)
        return
    await cq.answer()
    await show_captcha_screen(cq.from_user.id, ch, ui, cq.message if isinstance(cq.message, Message) else None)


@router.callback_query(NavCB.filter(F.screen == "ch_op"))
async def on_nav_op(cq: CallbackQuery, callback_data: NavCB, state: FSMContext, channel_repo: ChannelRepo, ui: UIManager) -> None:
    await state.clear()
    ch = await channel_repo.get(callback_data.id)
    if ch is None:
        await cq.answer("Канал не найден.", show_alert=True)
        return
    await cq.answer()
    await show_op_screen(cq.from_user.id, ch, ui, cq.message if isinstance(cq.message, Message) else None)


@router.callback_query(NavCB.filter(F.screen == "ch_flt"))
async def on_nav_flt(cq: CallbackQuery, callback_data: NavCB, state: FSMContext, channel_repo: ChannelRepo, ui: UIManager) -> None:
    await state.clear()
    ch = await channel_repo.get(callback_data.id)
    if ch is None:
        await cq.answer("Канал не найден.", show_alert=True)
        return
    await cq.answer()
    await show_filters_screen(cq.from_user.id, ch, ui, cq.message if isinstance(cq.message, Message) else None)


@router.callback_query(ProtCB.filter())
async def on_prot_action(
    cq: CallbackQuery,
    callback_data: ProtCB,
    state: FSMContext,
    channel_repo: ChannelRepo,
    ui: UIManager,
) -> None:
    ch = await channel_repo.get(callback_data.chat_id)
    if ch is None:
        await cq.answer("Канал не найден.", show_alert=True)
        return
    act = callback_data.action
    prefer = cq.message if isinstance(cq.message, Message) else None

    if act == "cap_tog":
        cap = dict(ch.captcha)
        cap["enabled"] = not bool(cap.get("enabled", False))
        await channel_repo.set_captcha(ch.chat_id, cap)
        ch = await channel_repo.get(ch.chat_id) or ch
        await cq.answer("Статус капчи изменён.")
        await show_captcha_screen(cq.from_user.id, ch, ui, prefer)
        return

    if act == "cap_type":
        cap = dict(ch.captcha)
        order = ["button", "random", "math"]
        cur = str(cap.get("type", "button"))
        cap["type"] = order[(order.index(cur) + 1) % len(order)] if cur in order else "button"
        await channel_repo.set_captcha(ch.chat_id, cap)
        ch = await channel_repo.get(ch.chat_id) or ch
        await cq.answer()
        await show_captcha_screen(cq.from_user.id, ch, ui, prefer)
        return

    if act == "cap_to":
        await cq.answer()
        await state.update_data(chat_id=ch.chat_id)
        await state.set_state(AdminStates.waiting_captcha_timeout)
        await ui.show_screen(
            cq.from_user.id,
            "Отправьте таймаут капчи в минутах (от 1 до 1440).",
            kb_cancel("ch_cap", ch.chat_id),
            prefer,
        )
        return

    if act == "cap_tact":
        cap = dict(ch.captcha)
        cap["timeout_action"] = "remind_decline" if cap.get("timeout_action") != "remind_decline" else "decline"
        await channel_repo.set_captcha(ch.chat_id, cap)
        ch = await channel_repo.get(ch.chat_id) or ch
        await cq.answer()
        await show_captcha_screen(cq.from_user.id, ch, ui, prefer)
        return

    if act == "cap_del":
        cap = dict(ch.captcha)
        cap["auto_delete_sec"] = 0 if int(cap.get("auto_delete_sec", 5)) > 0 else 5
        await channel_repo.set_captcha(ch.chat_id, cap)
        ch = await channel_repo.get(ch.chat_id) or ch
        await cq.answer()
        await show_captcha_screen(cq.from_user.id, ch, ui, prefer)
        return

    if act == "op_tog":
        await channel_repo.set_op(ch.chat_id, enabled=not ch.op_enabled)
        ch = await channel_repo.get(ch.chat_id) or ch
        await cq.answer()
        await show_op_screen(cq.from_user.id, ch, ui, prefer)
        return

    if act == "op_add":
        await cq.answer()
        await state.update_data(chat_id=ch.chat_id)
        await state.set_state(AdminStates.waiting_op_sponsor)
        await ui.show_screen(
            cq.from_user.id,
            "Добавьте бота админом в канал-спонсор, затем перешлите сюда любой пост из него "
            "или отправьте его ID / @username (при необходимости добавьте инвайт-ссылку через пробел).",
            kb_cancel("ch_op", ch.chat_id),
            prefer,
        )
        return

    if act == "op_rm":
        idx = int(callback_data.val)
        channels = list(ch.op_channels)
        if 0 <= idx < len(channels):
            channels.pop(idx)
            await channel_repo.set_op(ch.chat_id, channels=channels)
        ch = await channel_repo.get(ch.chat_id) or ch
        await cq.answer("Канал ОП удалён.")
        await show_op_screen(cq.from_user.id, ch, ui, prefer)
        return

    if act == "op_err":
        await channel_repo.set_op(ch.chat_id, bypass_on_error=not ch.op_bypass_on_error)
        ch = await channel_repo.get(ch.chat_id) or ch
        await cq.answer()
        await show_op_screen(cq.from_user.id, ch, ui, prefer)
        return

    if act == "ar_tog":
        ar = dict(ch.antiraid)
        ar["enabled"] = not bool(ar.get("enabled", True))
        await channel_repo.set_antiraid(ch.chat_id, ar)
        ch = await channel_repo.get(ch.chat_id) or ch
        await cq.answer()
        await show_filters_screen(cq.from_user.id, ch, ui, prefer)
        return

    if act == "ar_thr":
        await cq.answer()
        await state.update_data(chat_id=ch.chat_id)
        await state.set_state(AdminStates.waiting_antiraid_threshold)
        await ui.show_screen(
            cq.from_user.id,
            "Отправьте порог анти-рейда в формате <code>заявок/секунд</code> (например, <code>50/60</code>).",
            kb_cancel("ch_flt", ch.chat_id),
            prefer,
        )
        return

    if act == "ar_act":
        ar = dict(ch.antiraid)
        ar["action"] = "captcha" if ar.get("action") != "captcha" else "hold"
        await channel_repo.set_antiraid(ch.chat_id, ar)
        ch = await channel_repo.get(ch.chat_id) or ch
        await cq.answer()
        await show_filters_screen(cq.from_user.id, ch, ui, prefer)
        return

    if act == "flt_un":
        flt = dict(ch.filters)
        flt["require_username"] = not bool(flt.get("require_username", False))
        await channel_repo.set_filters(ch.chat_id, flt)
        ch = await channel_repo.get(ch.chat_id) or ch
        await cq.answer()
        await show_filters_screen(cq.from_user.id, ch, ui, prefer)
        return

    if act == "flt_sw":
        await cq.answer()
        await state.update_data(chat_id=ch.chat_id)
        await state.set_state(AdminStates.waiting_stop_words)
        await ui.show_screen(
            cq.from_user.id,
            "Отправьте стоп-слова и регулярные выражения через запятую или с новой строки.\n"
            "Для regex используйте префикс <code>re:</code> (например, <code>re:http|t\\.me</code>).\n"
            "Отправьте <code>-</code> чтобы очистить список.",
            kb_cancel("ch_flt", ch.chat_id),
            prefer,
        )
        return

    if act == "flt_scr":
        flt = dict(ch.filters)
        flt["block_foreign_scripts"] = not bool(flt.get("block_foreign_scripts", False))
        await channel_repo.set_filters(ch.chat_id, flt)
        ch = await channel_repo.get(ch.chat_id) or ch
        await cq.answer()
        await show_filters_screen(cq.from_user.id, ch, ui, prefer)
        return

    if act == "flt_cd":
        await cq.answer()
        await state.update_data(chat_id=ch.chat_id)
        await state.set_state(AdminStates.waiting_cooldown)
        await ui.show_screen(
            cq.from_user.id,
            "Отправьте лимит повторных вступлений за 24 часа (например, <code>2</code>; <code>0</code> — выключить).",
            kb_cancel("ch_flt", ch.chat_id),
            prefer,
        )
        return

    if act == "flt_act":
        flt = dict(ch.filters)
        flt["action"] = "hold" if flt.get("action") != "hold" else "decline"
        await channel_repo.set_filters(ch.chat_id, flt)
        ch = await channel_repo.get(ch.chat_id) or ch
        await cq.answer()
        await show_filters_screen(cq.from_user.id, ch, ui, prefer)


@router.message(AdminStates.waiting_captcha_timeout)
async def on_cap_timeout_input(message: Message, state: FSMContext, channel_repo: ChannelRepo, ui: UIManager) -> None:
    if message.from_user is None or not message.text:
        return
    await ui.delete_user_message(message)
    data = await state.get_data()
    chat_id = int(data["chat_id"])
    raw = message.text.strip()
    if not raw.isdigit() or not (1 <= int(raw) <= 1440):
        await ui.show_screen(message.from_user.id, "Нужно целое число от 1 до 1440.", kb_cancel("ch_cap", chat_id))
        return
    ch = await channel_repo.get(chat_id)
    if ch is not None:
        cap = dict(ch.captcha)
        cap["timeout_sec"] = int(raw) * 60
        await channel_repo.set_captcha(chat_id, cap)
        ch = await channel_repo.get(chat_id) or ch
        await state.clear()
        await show_captcha_screen(message.from_user.id, ch, ui)


@router.message(AdminStates.waiting_op_sponsor)
async def on_op_sponsor_input(
    message: Message, state: FSMContext, bot: Bot, channel_repo: ChannelRepo, ui: UIManager
) -> None:
    if message.from_user is None:
        return
    await ui.delete_user_message(message)
    data = await state.get_data()
    chat_id = int(data["chat_id"])

    target: int | str | None = None
    custom_url: str | None = None
    if message.forward_from_chat is not None:
        target = message.forward_from_chat.id
    elif message.text:
        parts = message.text.strip().split()
        target = int(parts[0]) if parts[0].lstrip("-").isdigit() else parts[0]
        if len(parts) > 1 and parts[1].startswith("http"):
            custom_url = parts[1]

    if target is None:
        await ui.show_screen(
            message.from_user.id,
            "Не удалось распознать канал. Перешлите пост из канала или отправьте ID / @username.",
            kb_cancel("ch_op", chat_id),
        )
        return

    try:
        chat = await bot.get_chat(target)
        url = custom_url or (f"https://t.me/{chat.username}" if chat.username else chat.invite_link)
        if not url:
            inv = await bot.create_chat_invite_link(chat.id)
            url = inv.invite_link
    except (TelegramBadRequest, TelegramForbiddenError):
        await ui.show_screen(
            message.from_user.id,
            "Нет доступа к каналу. Убедитесь, что бот добавлен туда администратором.",
            kb_cancel("ch_op", chat_id),
        )
        return

    ch = await channel_repo.get(chat_id)
    if ch is not None:
        sponsors = list(ch.op_channels)
        if not any(int(s["chat_id"]) == chat.id for s in sponsors):
            sponsors.append({"chat_id": chat.id, "title": chat.title or str(chat.id), "url": url})
            await channel_repo.set_op(chat_id, channels=sponsors, enabled=True)
        ch = await channel_repo.get(chat_id) or ch
        await state.clear()
        await show_op_screen(message.from_user.id, ch, ui)


@router.message(AdminStates.waiting_antiraid_threshold)
async def on_ar_thr_input(message: Message, state: FSMContext, channel_repo: ChannelRepo, ui: UIManager) -> None:
    if message.from_user is None or not message.text:
        return
    await ui.delete_user_message(message)
    data = await state.get_data()
    chat_id = int(data["chat_id"])
    m = re.fullmatch(r"(\d+)\s*/\s*(\d+)", message.text.strip())
    if not m or int(m.group(1)) < 2 or int(m.group(2)) < 5:
        await ui.show_screen(
            message.from_user.id,
            "Формат: заявок/секунд (минимум 2/5), например 50/60.",
            kb_cancel("ch_flt", chat_id),
        )
        return
    ch = await channel_repo.get(chat_id)
    if ch is not None:
        ar = dict(ch.antiraid)
        ar["threshold"] = int(m.group(1))
        ar["window_sec"] = int(m.group(2))
        await channel_repo.set_antiraid(chat_id, ar)
        ch = await channel_repo.get(chat_id) or ch
        await state.clear()
        await show_filters_screen(message.from_user.id, ch, ui)


@router.message(AdminStates.waiting_stop_words)
async def on_stopwords_input(message: Message, state: FSMContext, channel_repo: ChannelRepo, ui: UIManager) -> None:
    if message.from_user is None or not message.text:
        return
    await ui.delete_user_message(message)
    data = await state.get_data()
    chat_id = int(data["chat_id"])
    raw = message.text.strip()
    ch = await channel_repo.get(chat_id)
    if ch is None:
        await state.clear()
        return
    flt = dict(ch.filters)
    if raw == "-":
        flt["stop_words"] = []
        flt["regex_patterns"] = []
    else:
        tokens = [t.strip() for t in re.split(r"[,\n]+", raw) if t.strip()]
        flt["stop_words"] = [t for t in tokens if not t.startswith("re:")]
        flt["regex_patterns"] = [t[3:].strip() for t in tokens if t.startswith("re:") and t[3:].strip()]
    await channel_repo.set_filters(chat_id, flt)
    ch = await channel_repo.get(chat_id) or ch
    await state.clear()
    await show_filters_screen(message.from_user.id, ch, ui)


@router.message(AdminStates.waiting_cooldown)
async def on_cooldown_input(message: Message, state: FSMContext, channel_repo: ChannelRepo, ui: UIManager) -> None:
    if message.from_user is None or not message.text:
        return
    await ui.delete_user_message(message)
    data = await state.get_data()
    chat_id = int(data["chat_id"])
    if not message.text.strip().isdigit():
        await ui.show_screen(message.from_user.id, "Нужно целое число от 0.", kb_cancel("ch_flt", chat_id))
        return
    ch = await channel_repo.get(chat_id)
    if ch is not None:
        flt = dict(ch.filters)
        flt["cooldown_max"] = int(message.text.strip())
        await channel_repo.set_filters(chat_id, flt)
        ch = await channel_repo.get(chat_id) or ch
        await state.clear()
        await show_filters_screen(message.from_user.id, ch, ui)


@router.callback_query(NavCB.filter(F.screen == "lists"))
async def on_nav_lists(cq: CallbackQuery, state: FSMContext, ui: UIManager) -> None:
    await state.clear()
    await cq.answer()
    await ui.show_screen(
        cq.from_user.id,
        "<b>Чёрный и белый списки</b>\n\n"
        "• Чёрный список — мгновенный отказ без сообщений.\n"
        "• Белый список — мгновенный приём без проверок и задержек.",
        kb_lists_home(),
        cq.message if isinstance(cq.message, Message) else None,
    )


@router.callback_query(ListCB.filter())
async def on_list_action(
    cq: CallbackQuery,
    callback_data: ListCB,
    state: FSMContext,
    list_repo: ListRepo,
    ui: UIManager,
) -> None:
    kind = callback_data.kind
    act = callback_data.action
    prefer = cq.message if isinstance(cq.message, Message) else None

    if act == "view":
        await state.clear()
        await cq.answer()
        await show_list_screen(cq.from_user.id, kind, list_repo, ui, prefer)
        return

    if act == "add":
        await cq.answer()
        await state.update_data(kind=kind)
        await state.set_state(AdminStates.waiting_list_add)
        await ui.show_screen(
            cq.from_user.id,
            "Отправьте <code>user_id</code> или <code>@username</code> (можно несколько построчно).\n"
            "Для привязки к одному каналу допишите ID канала через пробел.",
            kb_cancel("lists"),
            prefer,
        )
        return

    if act == "rm":
        await cq.answer()
        await state.update_data(kind=kind)
        await state.set_state(AdminStates.waiting_list_remove)
        await ui.show_screen(
            cq.from_user.id,
            "Отправьте <code>user_id</code> или <code>@username</code> для удаления из списка.",
            kb_cancel("lists"),
            prefer,
        )
        return

    if act == "import":
        await cq.answer()
        await state.set_state(AdminStates.waiting_blacklist_import)
        await ui.show_screen(
            cq.from_user.id,
            "Отправьте <code>.txt</code> файл (по одному user_id или @username на строку).",
            kb_cancel("lists"),
            prefer,
        )


@router.message(AdminStates.waiting_list_add)
async def on_list_add_input(
    message: Message, state: FSMContext, list_repo: ListRepo, ui: UIManager
) -> None:
    if message.from_user is None or not message.text:
        return
    await ui.delete_user_message(message)
    data = await state.get_data()
    kind = str(data["kind"])
    table = "blacklist" if kind == "bl" else "whitelist"
    for line in message.text.strip().splitlines():
        parts = line.strip().split()
        if not parts:
            continue
        chat_id = int(parts[1]) if len(parts) > 1 and parts[1].lstrip("-").isdigit() else None
        await list_repo.add(table, parts[0], chat_id=chat_id)
    await state.clear()
    await show_list_screen(message.from_user.id, kind, list_repo, ui)


@router.message(AdminStates.waiting_list_remove)
async def on_list_rm_input(
    message: Message, state: FSMContext, list_repo: ListRepo, ui: UIManager
) -> None:
    if message.from_user is None or not message.text:
        return
    await ui.delete_user_message(message)
    data = await state.get_data()
    kind = str(data["kind"])
    table = "blacklist" if kind == "bl" else "whitelist"
    for line in message.text.strip().splitlines():
        await list_repo.remove_by_target(table, line.strip())
    await state.clear()
    await show_list_screen(message.from_user.id, kind, list_repo, ui)


@router.message(AdminStates.waiting_blacklist_import)
async def on_blacklist_import_file(
    message: Message, state: FSMContext, bot: Bot, list_repo: ListRepo, ui: UIManager
) -> None:
    if message.from_user is None:
        return
    await ui.delete_user_message(message)
    if message.document is None:
        await ui.show_screen(message.from_user.id, "Нужен .txt файл.", kb_cancel("lists"))
        return
    file = await bot.get_file(message.document.file_id)
    if not file.file_path:
        return
    buf = await bot.download_file(file.file_path)
    if buf is None:
        return
    raw = buf.read().decode("utf-8", errors="ignore")
    await list_repo.bulk_add_blacklist(raw.splitlines())
    await state.clear()
    await show_list_screen(message.from_user.id, "bl", list_repo, ui)

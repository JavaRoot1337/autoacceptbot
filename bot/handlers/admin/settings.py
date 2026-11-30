import re

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot.database.connection import Database
from bot.database.repositories.admin import ALL_PERMS, AdminRepo
from bot.database.repositories.channels import ChannelRepo
from bot.handlers.admin.states import AdminStates
from bot.keyboards.admin import kb_admin_card, kb_admins_list, kb_cancel, kb_settings
from bot.keyboards.callbacks import AdmCB, NavCB, SetCB
from bot.middlewares.auth import IsAdminFilter
from bot.services.scheduler import Scheduler
from bot.services.ui import UIManager
from bot.texts.ru import esc

router = Router(name="admin_settings")
router.message.filter(IsAdminFilter(True))
router.callback_query.filter(IsAdminFilter(True))


async def show_settings_screen(
    user_id: int, db: Database, admin_repo: AdminRepo, ui: UIManager, prefer: Message | None = None
) -> None:
    rep = await admin_repo.get_setting("auto_report", {"enabled": False, "period": "daily", "time": "21:00"})
    log_chat = await admin_repo.get_setting("log_chat_id")
    quiet = await admin_repo.get_setting("quiet_hours", {"enabled": False, "start": "23:00", "end": "08:00"})
    abackup = await admin_repo.get_setting("auto_backup", {"enabled": True, "time": "03:00", "keep": 7})
    tz = await admin_repo.get_setting("timezone", "UTC+3")

    db_size_mb = db.path.stat().st_size / (1024 * 1024) if db.path.exists() else 0.0
    rep_lbl = f"Вкл ({rep.get('time', '21:00')} {tz})" if rep.get("enabled") else "Выкл"
    quiet_lbl = f"{quiet.get('start', '23:00')} – {quiet.get('end', '08:00')}" if quiet.get("enabled") else "Выкл"
    ab_lbl = f"Вкл ({abackup.get('time', '03:00')}, хранить {abackup.get('keep', 7)} копий)" if abackup.get("enabled") else "Выкл"

    text = (
        "<b>Настройки бота</b>\n\n"
        f"Автоотчёт владельцу: {rep_lbl}\n"
        f"Лог-чат: <code>{log_chat if log_chat else '—'}</code>\n"
        f"Тихие уведомления: {quiet_lbl}\n"
        f"Автобэкап БД: {ab_lbl}\n"
        f"Размер БД: {db_size_mb:.2f} МБ"
    )
    await ui.show_screen(
        user_id,
        text,
        kb_settings(bool(rep.get("enabled")), bool(abackup.get("enabled", True))),
        prefer,
    )


async def show_admins_screen(user_id: int, admin_repo: AdminRepo, ui: UIManager, prefer: Message | None = None) -> None:
    admins = await admin_repo.list_admins()
    text = f"<b>Администраторы</b>\n\nДобавлено: {len(admins)}"
    await ui.show_screen(user_id, text, kb_admins_list(admins), prefer)


async def show_admin_card(
    user_id: int, target_id: int, admin_repo: AdminRepo, ui: UIManager, prefer: Message | None = None
) -> None:
    adm = await admin_repo.get_admin(target_id)
    if adm is None:
        await show_admins_screen(user_id, admin_repo, ui, prefer)
        return
    ch_lbl = "Все каналы" if not adm.allowed_channels else f"{len(adm.allowed_channels)} кан."
    text = (
        f"<b>Админ: {esc(adm.first_name or str(adm.user_id))}</b>\n"
        f"ID: <code>{adm.user_id}</code>\n"
        f"Доступ к каналам: {ch_lbl}\n\n"
        "Права:"
    )
    await ui.show_screen(user_id, text, kb_admin_card(adm), prefer)


@router.callback_query(NavCB.filter(F.screen == "settings"))
async def on_nav_settings(
    cq: CallbackQuery, state: FSMContext, is_owner: bool, db: Database, admin_repo: AdminRepo, ui: UIManager
) -> None:
    if not is_owner:
        await cq.answer("Только владелец.", show_alert=True)
        return
    await state.clear()
    await cq.answer()
    await show_settings_screen(
        cq.from_user.id, db, admin_repo, ui, cq.message if isinstance(cq.message, Message) else None
    )


@router.callback_query(SetCB.filter())
async def on_settings_action(
    cq: CallbackQuery,
    callback_data: SetCB,
    state: FSMContext,
    is_owner: bool,
    db: Database,
    admin_repo: AdminRepo,
    scheduler: Scheduler,
    ui: UIManager,
) -> None:
    if not is_owner:
        await cq.answer("Только владелец.", show_alert=True)
        return
    act = callback_data.action
    prefer = cq.message if isinstance(cq.message, Message) else None

    if act == "rep_tog":
        rep = await admin_repo.get_setting("auto_report", {"enabled": False, "period": "daily", "time": "21:00"})
        rep["enabled"] = not bool(rep.get("enabled", False))
        await admin_repo.set_setting("auto_report", rep)
        await cq.answer()
        await show_settings_screen(cq.from_user.id, db, admin_repo, ui, prefer)
        return

    if act == "abackup_tog":
        ab = await admin_repo.get_setting("auto_backup", {"enabled": True, "time": "03:00", "keep": 7})
        ab["enabled"] = not bool(ab.get("enabled", True))
        await admin_repo.set_setting("auto_backup", ab)
        await cq.answer()
        await show_settings_screen(cq.from_user.id, db, admin_repo, ui, prefer)
        return

    if act == "backup_now":
        await cq.answer("Создаю бэкап...")
        await scheduler.run_backup(send_to_owner=True)
        return

    if act == "log_chat":
        await cq.answer()
        await state.set_state(AdminStates.waiting_log_chat)
        await ui.show_screen(
            cq.from_user.id,
            "Отправьте ID лог-чата (например, <code>-1001234567890</code>) или перешлите пост из него.\n"
            "Отправьте <code>-</code> чтобы отключить.",
            kb_cancel("settings"),
            prefer,
        )
        return

    if act == "quiet":
        await cq.answer()
        await state.set_state(AdminStates.waiting_quiet_hours)
        await ui.show_screen(
            cq.from_user.id,
            "Отправьте тихие часы в формате <code>23:00-08:00</code> или <code>-</code> чтобы выключить.",
            kb_cancel("settings"),
            prefer,
        )


@router.message(AdminStates.waiting_log_chat)
async def on_log_chat_input(
    message: Message, state: FSMContext, db: Database, admin_repo: AdminRepo, ui: UIManager
) -> None:
    if message.from_user is None:
        return
    await ui.delete_user_message(message)
    if message.forward_from_chat is not None:
        await admin_repo.set_setting("log_chat_id", message.forward_from_chat.id)
    elif message.text and message.text.strip() == "-":
        await admin_repo.set_setting("log_chat_id", None)
    elif message.text and message.text.strip().lstrip("-").isdigit():
        await admin_repo.set_setting("log_chat_id", int(message.text.strip()))
    else:
        await ui.show_screen(message.from_user.id, "Нужен числовой ID чата или пересланный пост.", kb_cancel("settings"))
        return
    await state.clear()
    await show_settings_screen(message.from_user.id, db, admin_repo, ui)


@router.message(AdminStates.waiting_quiet_hours)
async def on_quiet_hours_input(
    message: Message, state: FSMContext, db: Database, admin_repo: AdminRepo, ui: UIManager
) -> None:
    if message.from_user is None or not message.text:
        return
    await ui.delete_user_message(message)
    raw = message.text.strip()
    if raw == "-":
        await admin_repo.set_setting("quiet_hours", {"enabled": False, "start": "23:00", "end": "08:00"})
    else:
        m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)\s*-\s*([01]?\d|2[0-3]):([0-5]\d)", raw)
        if not m:
            await ui.show_screen(message.from_user.id, "Формат: 23:00-08:00 или -", kb_cancel("settings"))
            return
        await admin_repo.set_setting(
            "quiet_hours",
            {
                "enabled": True,
                "start": f"{int(m.group(1)):02d}:{m.group(2)}",
                "end": f"{int(m.group(3)):02d}:{m.group(4)}",
            },
        )
    await state.clear()
    await show_settings_screen(message.from_user.id, db, admin_repo, ui)


@router.callback_query(NavCB.filter(F.screen == "admins"))
async def on_nav_admins(
    cq: CallbackQuery, state: FSMContext, is_owner: bool, admin_repo: AdminRepo, ui: UIManager
) -> None:
    if not is_owner:
        await cq.answer("Только владелец.", show_alert=True)
        return
    await state.clear()
    await cq.answer()
    await show_admins_screen(
        cq.from_user.id, admin_repo, ui, cq.message if isinstance(cq.message, Message) else None
    )


@router.callback_query(AdmCB.filter())
async def on_admin_action(
    cq: CallbackQuery,
    callback_data: AdmCB,
    state: FSMContext,
    is_owner: bool,
    admin_repo: AdminRepo,
    channel_repo: ChannelRepo,
    ui: UIManager,
) -> None:
    if not is_owner:
        await cq.answer("Только владелец.", show_alert=True)
        return
    act = callback_data.action
    target = callback_data.target
    prefer = cq.message if isinstance(cq.message, Message) else None

    if act == "add":
        await cq.answer()
        await state.set_state(AdminStates.waiting_add_admin)
        await ui.show_screen(
            cq.from_user.id,
            "Отправьте <code>user_id</code> нового админа или перешлите его сообщение.",
            kb_cancel("admins"),
            prefer,
        )
        return

    if act == "view":
        await cq.answer()
        await show_admin_card(cq.from_user.id, target, admin_repo, ui, prefer)
        return

    if act == "del":
        await admin_repo.delete_admin(target)
        await cq.answer("Админ удалён.")
        await show_admins_screen(cq.from_user.id, admin_repo, ui, prefer)
        return

    adm = await admin_repo.get_admin(target)
    if adm is None:
        await cq.answer("Админ не найден.", show_alert=True)
        return

    if act == "perm":
        perms = list(adm.permissions)
        if callback_data.val in perms:
            perms.remove(callback_data.val)
        elif callback_data.val in ALL_PERMS:
            perms.append(callback_data.val)
        await admin_repo.upsert_admin(
            adm.user_id, adm.added_by, adm.username, adm.first_name, perms, adm.allowed_channels
        )
        await cq.answer()
        await show_admin_card(cq.from_user.id, target, admin_repo, ui, prefer)
        return

    if act == "chans":
        channels = await channel_repo.list_all()
        rows: list[list[InlineKeyboardButton]] = []
        allowed = set(adm.allowed_channels)
        for ch in channels:
            mark = "●" if (not allowed or ch.chat_id in allowed) else "○"
            rows.append(
                [
                    InlineKeyboardButton(
                        text=f"{mark} {ch.title[:28]}",
                        callback_data=AdmCB(action="tog_ch", target=adm.user_id, val=str(ch.chat_id)).pack(),
                    )
                ]
            )
        rows.append(
            [
                InlineKeyboardButton(
                    text="Сбросить (все каналы)",
                    callback_data=AdmCB(action="all_ch", target=adm.user_id).pack(),
                )
            ]
        )
        rows.append([InlineKeyboardButton(text="Назад", callback_data=AdmCB(action="view", target=adm.user_id).pack())])
        await cq.answer()
        await ui.show_screen(
            cq.from_user.id,
            f"Доступ к каналам для {esc(adm.first_name or str(adm.user_id))}:",
            InlineKeyboardMarkup(inline_keyboard=rows),
            prefer,
        )
        return

    if act == "tog_ch":
        cid = int(callback_data.val)
        allowed = list(adm.allowed_channels)
        if cid in allowed:
            allowed.remove(cid)
        else:
            allowed.append(cid)
        await admin_repo.upsert_admin(
            adm.user_id, adm.added_by, adm.username, adm.first_name, adm.permissions, allowed
        )
        await cq.answer("Обновлено.")
        await show_admin_card(cq.from_user.id, target, admin_repo, ui, prefer)
        return

    if act == "all_ch":
        await admin_repo.upsert_admin(
            adm.user_id, adm.added_by, adm.username, adm.first_name, adm.permissions, []
        )
        await cq.answer("Открыты все каналы.")
        await show_admin_card(cq.from_user.id, target, admin_repo, ui, prefer)


@router.message(AdminStates.waiting_add_admin)
async def on_add_admin_input(message: Message, state: FSMContext, admin_repo: AdminRepo, ui: UIManager) -> None:
    if message.from_user is None:
        return
    await ui.delete_user_message(message)
    uid: int | None = None
    uname: str | None = None
    fname = ""
    if message.forward_from is not None:
        uid = message.forward_from.id
        uname = message.forward_from.username
        fname = message.forward_from.first_name
    elif message.text and message.text.strip().isdigit():
        uid = int(message.text.strip())

    if uid is None:
        await ui.show_screen(message.from_user.id, "Нужен числовой user_id или пересланное сообщение.", kb_cancel("admins"))
        return

    await admin_repo.upsert_admin(uid, message.from_user.id, uname, fname)
    await state.clear()
    await show_admin_card(message.from_user.id, uid, admin_repo, ui)

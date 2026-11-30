from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot.database.repositories.channels import ChannelRepo
from bot.database.repositories.links import LinkRepo
from bot.database.repositories.users import UserRepo
from bot.handlers.admin.states import AdminStates
from bot.keyboards.admin import kb_bc_step1, kb_bc_step2, kb_cancel
from bot.keyboards.callbacks import BcCB, NavCB
from bot.middlewares.auth import IsAdminFilter
from bot.services.broadcaster import Broadcaster
from bot.services.ui import UIManager
from bot.services.welcome import (
    WelcomeService,
    build_url_markup,
    extract_content_from_message,
    parse_buttons_text,
)
from bot.texts.ru import esc, fmt_num

router = Router(name="admin_broadcast")
router.message.filter(IsAdminFilter(True))
router.callback_query.filter(IsAdminFilter(True))


async def _show_step2(user_id: int, state: FSMContext, user_repo: UserRepo, ui: UIManager, prefer: Message | None = None) -> None:
    data = await state.get_data()
    segment = data.get("segment", {"kind": "all"})
    seg_label = data.get("seg_label", "Вся база")
    content = data.get("content", {})
    del_h = int(data.get("delete_hours", 0))
    silent = bool(data.get("silent", False))
    btns_cnt = sum(len(r) for r in content.get("buttons", []))
    recipients = len(await user_repo.get_segment_user_ids(segment))

    text = (
        "<b>Новая рассылка — шаг 2 из 3</b>\n\n"
        f"Сегмент: {esc(seg_label)}\n"
        f"Получателей: {fmt_num(recipients)}\n"
        f"Кнопки: {btns_cnt if btns_cnt else 'Нет'}\n"
        f"Автоудаление: {f'{del_h} ч' if del_h > 0 else 'Выкл'}\n"
        f"Без звука: {'Да' if silent else 'Нет'}"
    )
    await ui.show_screen(user_id, text, kb_bc_step2(del_h, silent), prefer)


@router.callback_query(NavCB.filter(F.screen == "bc"))
async def on_nav_bc(
    cq: CallbackQuery, state: FSMContext, user_repo: UserRepo, ui: UIManager
) -> None:
    await state.clear()
    await cq.answer()
    _, reachable = await user_repo.count_totals()
    text = (
        "<b>Новая рассылка — шаг 1 из 3</b>\n"
        "Выберите аудиторию:\n\n"
        f"Всего в базе: {fmt_num(reachable)} доступных контактов."
    )
    await ui.show_screen(
        cq.from_user.id,
        text,
        kb_bc_step1(reachable),
        cq.message if isinstance(cq.message, Message) else None,
    )


@router.callback_query(BcCB.filter())
async def on_bc_action(
    cq: CallbackQuery,
    callback_data: BcCB,
    state: FSMContext,
    channel_repo: ChannelRepo,
    link_repo: LinkRepo,
    user_repo: UserRepo,
    welcome: WelcomeService,
    broadcaster: Broadcaster,
    ui: UIManager,
) -> None:
    act = callback_data.action
    prefer = cq.message if isinstance(cq.message, Message) else None

    if act == "pause":
        await broadcaster.pause(callback_data.id)
        await cq.answer("Пауза.")
        return
    if act == "resume":
        await broadcaster.resume(callback_data.id)
        await cq.answer("Продолжаем.")
        return
    if act == "stop":
        await broadcaster.stop(callback_data.id)
        await cq.answer("Рассылка остановлена.")
        return

    if act == "pick_ch":
        channels = await channel_repo.list_all()
        rows = [
            [
                InlineKeyboardButton(
                    text=ch.title[:32],
                    callback_data=BcCB(action="seg_ch", id=ch.chat_id).pack(),
                )
            ]
            for ch in channels
        ]
        rows.append([InlineKeyboardButton(text="Назад", callback_data=NavCB(screen="bc").pack())])
        await cq.answer()
        await ui.show_screen(
            cq.from_user.id,
            "Выберите канал для рассылки:",
            InlineKeyboardMarkup(inline_keyboard=rows),
            prefer,
        )
        return

    if act == "pick_ln":
        channels = await channel_repo.list_all()
        rows: list[list[InlineKeyboardButton]] = []
        for ch in channels:
            for ln in (await link_repo.list_by_channel(ch.chat_id))[:10]:
                rows.append(
                    [
                        InlineKeyboardButton(
                            text=f"{ln.name[:22]} ({ch.title[:10]})",
                            callback_data=BcCB(action="seg_ln", id=ln.id).pack(),
                        )
                    ]
                )
        rows.append([InlineKeyboardButton(text="Назад", callback_data=NavCB(screen="bc").pack())])
        await cq.answer()
        await ui.show_screen(
            cq.from_user.id,
            "Выберите инвайт-ссылку для рассылки:",
            InlineKeyboardMarkup(inline_keyboard=rows),
            prefer,
        )
        return

    if act == "seg":
        kind = callback_data.val
        labels = {"all": "Вся база", "subscribers": "Только подписчики", "left": "Отписавшиеся"}
        await state.update_data(
            segment={"kind": kind},
            seg_label=labels.get(kind, kind),
            delete_hours=0,
            silent=False,
        )
        await state.set_state(AdminStates.waiting_bc_content)
        await cq.answer()
        await ui.show_screen(
            cq.from_user.id,
            "Отправьте или перешлите пост для рассылки (текст, фото, видео, GIF, документ или кружок).",
            kb_cancel("bc"),
            prefer,
        )
        return

    if act == "seg_ch":
        ch = await channel_repo.get(callback_data.id)
        await state.update_data(
            segment={"kind": "channel", "chat_id": callback_data.id},
            seg_label=f"Канал: {ch.title if ch else callback_data.id}",
            delete_hours=0,
            silent=False,
        )
        await state.set_state(AdminStates.waiting_bc_content)
        await cq.answer()
        await ui.show_screen(
            cq.from_user.id,
            "Отправьте или перешлите пост для рассылки.",
            kb_cancel("bc"),
            prefer,
        )
        return

    if act == "seg_ln":
        ln = await link_repo.get(callback_data.id)
        await state.update_data(
            segment={"kind": "link", "link_id": callback_data.id},
            seg_label=f"Ссылка: {ln.name if ln else callback_data.id}",
            delete_hours=0,
            silent=False,
        )
        await state.set_state(AdminStates.waiting_bc_content)
        await cq.answer()
        await ui.show_screen(
            cq.from_user.id,
            "Отправьте или перешлите пост для рассылки.",
            kb_cancel("bc"),
            prefer,
        )
        return

    if act == "btns":
        await cq.answer()
        await state.set_state(AdminStates.waiting_bc_buttons)
        await ui.show_screen(
            cq.from_user.id,
            "Отправьте URL-кнопки построчно в формате:\nНазвание | https://example.com\n"
            "Отправьте <code>-</code> чтобы очистить.",
            kb_cancel("bc"),
            prefer,
        )
        return

    if act == "test":
        data = await state.get_data()
        content = data.get("content")
        if not content:
            await cq.answer("Сначала отправьте пост.", show_alert=True)
            return
        await welcome.send_content(
            cq.from_user.id,
            str(content["content_type"]),
            str(content["text"]),
            content.get("file_id"),
            reply_markup=build_url_markup(content.get("buttons", [])),
            disable_notification=bool(data.get("silent", False)),
        )
        await cq.answer("Тест отправлен в ЛС.")
        return

    if act == "autodel":
        await cq.answer()
        await state.set_state(AdminStates.waiting_bc_autodel)
        await ui.show_screen(
            cq.from_user.id,
            "Через сколько часов удалить сообщения рассылки? Отправьте число (<code>0</code> — выкл).",
            kb_cancel("bc"),
            prefer,
        )
        return

    if act == "silent":
        data = await state.get_data()
        await state.update_data(silent=not bool(data.get("silent", False)))
        await cq.answer()
        await _show_step2(cq.from_user.id, state, user_repo, ui, prefer)
        return

    if act == "launch":
        data = await state.get_data()
        content = data.get("content")
        segment = data.get("segment")
        if not content or not segment:
            await cq.answer("Сессия устарела, начните заново.", show_alert=True)
            return
        del_sec = int(data.get("delete_hours", 0)) * 3600
        silent = bool(data.get("silent", False))
        await state.clear()
        await cq.answer("Рассылка запущена.")
        screen = await ui.show_screen(cq.from_user.id, "Запуск рассылки...", None, prefer)
        await broadcaster.start_broadcast(
            admin_id=cq.from_user.id,
            segment=segment,
            content=content,
            delete_after_sec=del_sec,
            silent=silent,
            progress_chat_id=cq.from_user.id,
            progress_message_id=screen.message_id,
        )


@router.message(AdminStates.waiting_bc_content)
async def on_bc_content_input(
    message: Message, state: FSMContext, user_repo: UserRepo, ui: UIManager
) -> None:
    if message.from_user is None:
        return
    await ui.delete_user_message(message)
    ctype, file_id, text = extract_content_from_message(message)
    await state.update_data(
        content={"content_type": ctype, "file_id": file_id, "text": text, "buttons": []}
    )
    await state.set_state(None)
    await _show_step2(message.from_user.id, state, user_repo, ui)


@router.message(AdminStates.waiting_bc_buttons)
async def on_bc_buttons_input(
    message: Message, state: FSMContext, user_repo: UserRepo, ui: UIManager
) -> None:
    if message.from_user is None or not message.text:
        return
    await ui.delete_user_message(message)
    data = await state.get_data()
    content = dict(data.get("content", {}))
    content["buttons"] = [] if message.text.strip() == "-" else parse_buttons_text(message.text)
    await state.update_data(content=content)
    await state.set_state(None)
    await _show_step2(message.from_user.id, state, user_repo, ui)


@router.message(AdminStates.waiting_bc_autodel)
async def on_bc_autodel_input(
    message: Message, state: FSMContext, user_repo: UserRepo, ui: UIManager
) -> None:
    if message.from_user is None or not message.text:
        return
    await ui.delete_user_message(message)
    if not message.text.strip().isdigit():
        await ui.show_screen(message.from_user.id, "Нужно целое число часов (0 — выкл).", kb_cancel("bc"))
        return
    await state.update_data(delete_hours=int(message.text.strip()))
    await state.set_state(None)
    await _show_step2(message.from_user.id, state, user_repo, ui)

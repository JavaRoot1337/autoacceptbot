from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.database.repositories.channels import Channel, ChannelRepo
from bot.database.repositories.templates import TemplateRepo
from bot.handlers.admin.states import AdminStates
from bot.keyboards.admin import (
    kb_bye_menu,
    kb_cancel,
    kb_channel_welcome,
    kb_funnel,
    kb_welcome_ab,
)
from bot.keyboards.callbacks import NavCB, WelCB
from bot.middlewares.auth import IsAdminFilter
from bot.services.ui import UIManager
from bot.services.welcome import (
    WelcomeService,
    build_url_markup,
    extract_content_from_message,
    parse_buttons_text,
    render_template_text,
)
from bot.texts.ru import DEFAULT_WELCOME_TEXT, esc, fmt_duration

router = Router(name="admin_welcome")
router.message.filter(IsAdminFilter(True))
router.callback_query.filter(IsAdminFilter(True))


def _describe_tpl(tpl) -> str:
    if tpl is None:
        return "По умолчанию (текст)"
    ct = {"text": "Текст", "photo": "Фото", "video": "Видео", "animation": "GIF", "video_note": "Кружок", "document": "Документ"}.get(tpl.content_type, tpl.content_type)
    btn_cnt = sum(len(r) for r in tpl.buttons)
    return f"{ct}, кнопок: {btn_cnt}"


async def show_welcome_screen(
    user_id: int,
    ch: Channel,
    template_repo: TemplateRepo,
    ui: UIManager,
    prefer: Message | None = None,
) -> None:
    tpl_a = await template_repo.get_slot(ch.chat_id, step_order=0, variant="A")
    steps = await template_repo.list_funnel_steps(ch.chat_id)
    bye_tpl = await template_repo.get_slot(ch.chat_id, step_order=-1, variant="A")

    a_on = "Вкл" if (tpl_a is None or tpl_a.is_active) else "Выкл"
    ab_on = "Вкл" if ch.ab_welcome_enabled else "Выкл"
    bye_on = "Вкл" if (bye_tpl and bye_tpl.is_active) else "Выкл"

    lines = [
        f"<b>Приветствие и воронка — {esc(ch.title)}</b>\n",
        f"Приветствие: {a_on} ({_describe_tpl(tpl_a)})",
        f"A/B тест: {ab_on}",
        f"Цепочка дожима: {len(steps)} шагов",
    ]
    for st in steps:
        lines.append(f"  {st.step_order}. Через {fmt_duration(st.delay_sec)} — {_describe_tpl(st)}")
    lines.append(f"Прощальное сообщение: {bye_on}")

    await ui.show_screen(
        user_id,
        "\n".join(lines),
        kb_channel_welcome(ch, tpl_a, len(steps), bye_tpl),
        prefer,
    )


async def show_funnel_screen(
    user_id: int, ch: Channel, template_repo: TemplateRepo, ui: UIManager, prefer: Message | None = None
) -> None:
    steps = await template_repo.list_funnel_steps(ch.chat_id)
    lines = [f"<b>Цепочка дожима — {esc(ch.title)}</b>\n"]
    if not steps:
        lines.append("Шагов пока нет (максимум 5).")
    else:
        for st in steps:
            lines.append(f"{st.step_order}. Через {fmt_duration(st.delay_sec)} — {_describe_tpl(st)}")
    await ui.show_screen(user_id, "\n".join(lines), kb_funnel(ch.chat_id, steps), prefer)


@router.callback_query(NavCB.filter(F.screen == "ch_wel"))
async def on_nav_welcome(
    cq: CallbackQuery,
    callback_data: NavCB,
    state: FSMContext,
    channel_repo: ChannelRepo,
    template_repo: TemplateRepo,
    ui: UIManager,
) -> None:
    await state.clear()
    ch = await channel_repo.get(callback_data.id)
    if ch is None:
        await cq.answer("Канал не найден.", show_alert=True)
        return
    await cq.answer()
    await show_welcome_screen(
        cq.from_user.id, ch, template_repo, ui, cq.message if isinstance(cq.message, Message) else None
    )


@router.callback_query(WelCB.filter())
async def on_welcome_action(
    cq: CallbackQuery,
    callback_data: WelCB,
    state: FSMContext,
    channel_repo: ChannelRepo,
    template_repo: TemplateRepo,
    welcome: WelcomeService,
    ui: UIManager,
) -> None:
    ch = await channel_repo.get(callback_data.chat_id)
    if ch is None:
        await cq.answer("Канал не найден.", show_alert=True)
        return
    act = callback_data.action
    prefer = cq.message if isinstance(cq.message, Message) else None

    if act == "edit":
        await cq.answer()
        await state.update_data(
            chat_id=ch.chat_id,
            step=callback_data.step,
            variant=callback_data.var,
            link_id=None,
        )
        await state.set_state(AdminStates.waiting_welcome_content)
        await ui.show_screen(
            cq.from_user.id,
            "Отправьте или перешлите готовый пост (текст, фото, видео, GIF, документ или кружок).\n\n"
            "Доступные переменные:\n"
            "{first_name} — имя\n"
            "{full_name} — полное имя\n"
            "{username} — @ник (или имя, если ника нет)\n"
            "{channel_title} — название канала",
            kb_cancel("ch_wel", ch.chat_id),
            prefer,
        )
        return

    if act == "btns":
        await cq.answer()
        await state.update_data(chat_id=ch.chat_id, step=callback_data.step, variant=callback_data.var)
        await state.set_state(AdminStates.waiting_welcome_buttons)
        await ui.show_screen(
            cq.from_user.id,
            "Отправьте кнопки построчно в формате:\n"
            "Название кнопки | https://example.com\n\n"
            "Для нескольких кнопок в одном ряду разделяйте их через « ; ».\n"
            "Отправьте <code>-</code> чтобы очистить кнопки.",
            kb_cancel("ch_wel", ch.chat_id),
            prefer,
        )
        return

    if act == "test":
        tpl = await template_repo.get_slot(ch.chat_id, step_order=0, variant="A")
        raw_text = tpl.text if tpl else DEFAULT_WELCOME_TEXT
        text = render_template_text(
            raw_text,
            ch.title,
            cq.from_user.first_name,
            cq.from_user.last_name or "",
            cq.from_user.username,
        )
        if tpl is not None:
            await welcome.send_content(
                cq.from_user.id, tpl.content_type, text, tpl.file_id, build_url_markup(tpl.buttons)
            )
        else:
            await welcome.send_content(cq.from_user.id, "text", text)
        await cq.answer("Тестовое сообщение отправлено.")
        return

    if act == "tog_a":
        tpl = await template_repo.get_slot(ch.chat_id, step_order=0, variant="A")
        if tpl is None:
            await template_repo.upsert_slot(ch.chat_id, "text", DEFAULT_WELCOME_TEXT, is_active=False)
        else:
            await template_repo.set_active(tpl.id, not tpl.is_active)
        await cq.answer("Статус приветствия изменён.")
        await show_welcome_screen(cq.from_user.id, ch, template_repo, ui, prefer)
        return

    if act == "ab_menu":
        await cq.answer()
        tpl_a = await template_repo.get_slot(ch.chat_id, step_order=0, variant="A")
        tpl_b = await template_repo.get_slot(ch.chat_id, step_order=0, variant="B")
        text = (
            f"<b>A/B тест приветствия — {esc(ch.title)}</b>\n\n"
            f"Статус: {'Вкл' if ch.ab_welcome_enabled else 'Выкл'}\n"
            f"Вариант A: {_describe_tpl(tpl_a)} (отправок: {tpl_a.ab_sent_count if tpl_a else 0})\n"
            f"Вариант B: {_describe_tpl(tpl_b)} (отправок: {tpl_b.ab_sent_count if tpl_b else 0})"
        )
        await ui.show_screen(cq.from_user.id, text, kb_welcome_ab(ch), prefer)
        return

    if act == "ab_tog":
        await channel_repo.set_ab_welcome(ch.chat_id, not ch.ab_welcome_enabled)
        ch = await channel_repo.get(ch.chat_id) or ch
        await cq.answer("A/B тест переключён.")
        tpl_a = await template_repo.get_slot(ch.chat_id, step_order=0, variant="A")
        tpl_b = await template_repo.get_slot(ch.chat_id, step_order=0, variant="B")
        text = (
            f"<b>A/B тест приветствия — {esc(ch.title)}</b>\n\n"
            f"Статус: {'Вкл' if ch.ab_welcome_enabled else 'Выкл'}\n"
            f"Вариант A: {_describe_tpl(tpl_a)} (отправок: {tpl_a.ab_sent_count if tpl_a else 0})\n"
            f"Вариант B: {_describe_tpl(tpl_b)} (отправок: {tpl_b.ab_sent_count if tpl_b else 0})"
        )
        await ui.show_screen(cq.from_user.id, text, kb_welcome_ab(ch), prefer)
        return

    if act == "funnel":
        await cq.answer()
        await show_funnel_screen(cq.from_user.id, ch, template_repo, ui, prefer)
        return

    if act == "fn_add":
        await cq.answer()
        await state.update_data(chat_id=ch.chat_id)
        await state.set_state(AdminStates.waiting_funnel_delay)
        await ui.show_screen(
            cq.from_user.id,
            "Через сколько отправить шаг воронки после одобрения?\n"
            "Примеры: <code>15m</code> (15 минут), <code>24h</code> (24 часа), <code>60</code> (секунд).",
            kb_cancel("ch_wel", ch.chat_id),
            prefer,
        )
        return

    if act == "fn_rm":
        await template_repo.delete(callback_data.step)
        await cq.answer("Шаг удалён.")
        await show_funnel_screen(cq.from_user.id, ch, template_repo, ui, prefer)
        return

    if act == "bye_menu":
        await cq.answer()
        bye_tpl = await template_repo.get_slot(ch.chat_id, step_order=-1, variant="A")
        st = "Вкл" if (bye_tpl and bye_tpl.is_active) else "Выкл"
        text = (
            f"<b>Прощальное сообщение — {esc(ch.title)}</b>\n\n"
            f"Статус: {st}\n"
            f"Контент: {_describe_tpl(bye_tpl)}"
        )
        await ui.show_screen(cq.from_user.id, text, kb_bye_menu(ch.chat_id, bye_tpl), prefer)
        return

    if act == "bye_tog":
        bye_tpl = await template_repo.get_slot(ch.chat_id, step_order=-1, variant="A")
        if bye_tpl is None:
            bye_tpl = await template_repo.upsert_slot(
                ch.chat_id, "text", "", step_order=-1, is_active=True
            )
        else:
            await template_repo.set_active(bye_tpl.id, not bye_tpl.is_active)
            bye_tpl = await template_repo.get(bye_tpl.id)
        await cq.answer("Статус прощания изменён.")
        st = "Вкл" if (bye_tpl and bye_tpl.is_active) else "Выкл"
        text = (
            f"<b>Прощальное сообщение — {esc(ch.title)}</b>\n\n"
            f"Статус: {st}\n"
            f"Контент: {_describe_tpl(bye_tpl)}"
        )
        await ui.show_screen(cq.from_user.id, text, kb_bye_menu(ch.chat_id, bye_tpl), prefer)


@router.message(AdminStates.waiting_welcome_content)
async def on_welcome_content_input(
    message: Message,
    state: FSMContext,
    channel_repo: ChannelRepo,
    template_repo: TemplateRepo,
    ui: UIManager,
) -> None:
    if message.from_user is None:
        return
    await ui.delete_user_message(message)
    data = await state.get_data()
    chat_id = int(data["chat_id"])
    step = int(data.get("step", 0))
    variant = str(data.get("variant", "A"))
    link_id = data.get("link_id")

    ctype, file_id, text = extract_content_from_message(message)
    existing = await template_repo.get_slot(chat_id, step_order=step, variant=variant, invite_link_id=link_id)
    buttons = existing.buttons if existing else []
    await template_repo.upsert_slot(
        chat_id=chat_id,
        content_type=ctype,
        text=text,
        file_id=file_id,
        buttons=buttons,
        step_order=step,
        variant=variant,
        invite_link_id=link_id,
        is_active=True,
    )
    await state.clear()
    ch = await channel_repo.get(chat_id)
    if ch is not None:
        await show_welcome_screen(message.from_user.id, ch, template_repo, ui)


@router.message(AdminStates.waiting_welcome_buttons)
async def on_welcome_buttons_input(
    message: Message,
    state: FSMContext,
    channel_repo: ChannelRepo,
    template_repo: TemplateRepo,
    ui: UIManager,
) -> None:
    if message.from_user is None or not message.text:
        return
    await ui.delete_user_message(message)
    data = await state.get_data()
    chat_id = int(data["chat_id"])
    step = int(data.get("step", 0))
    variant = str(data.get("variant", "A"))

    buttons = [] if message.text.strip() == "-" else parse_buttons_text(message.text)
    tpl = await template_repo.get_slot(chat_id, step_order=step, variant=variant)
    if tpl is None:
        await template_repo.upsert_slot(
            chat_id, "text", DEFAULT_WELCOME_TEXT, buttons=buttons, step_order=step, variant=variant
        )
    else:
        await template_repo.update_buttons(tpl.id, buttons)
    await state.clear()
    ch = await channel_repo.get(chat_id)
    if ch is not None:
        await show_welcome_screen(message.from_user.id, ch, template_repo, ui)


@router.message(AdminStates.waiting_funnel_delay)
async def on_funnel_delay_input(message: Message, state: FSMContext, ui: UIManager) -> None:
    if message.from_user is None or not message.text:
        return
    await ui.delete_user_message(message)
    data = await state.get_data()
    chat_id = int(data["chat_id"])
    raw = message.text.strip().lower()
    mult = 1
    if raw.endswith("m"):
        mult, raw = 60, raw[:-1]
    elif raw.endswith("h"):
        mult, raw = 3600, raw[:-1]
    elif raw.endswith("d"):
        mult, raw = 86400, raw[:-1]

    if not raw.isdigit() or int(raw) <= 0:
        await ui.show_screen(
            message.from_user.id,
            "Неверный формат. Например: 15m, 24h или 60.",
            kb_cancel("ch_wel", chat_id),
        )
        return
    await state.update_data(delay_sec=int(raw) * mult)
    await state.set_state(AdminStates.waiting_funnel_content)
    await ui.show_screen(
        message.from_user.id,
        "Теперь отправьте пост для этого шага воронки (текст, фото, видео, GIF или кружок).",
        kb_cancel("ch_wel", chat_id),
    )


@router.message(AdminStates.waiting_funnel_content)
async def on_funnel_content_input(
    message: Message,
    state: FSMContext,
    channel_repo: ChannelRepo,
    template_repo: TemplateRepo,
    ui: UIManager,
) -> None:
    if message.from_user is None:
        return
    await ui.delete_user_message(message)
    data = await state.get_data()
    chat_id = int(data["chat_id"])
    delay_sec = int(data["delay_sec"])
    steps = await template_repo.list_funnel_steps(chat_id)
    next_order = (max((s.step_order for s in steps), default=0)) + 1

    ctype, file_id, text = extract_content_from_message(message)
    await template_repo.upsert_slot(
        chat_id=chat_id,
        content_type=ctype,
        text=text,
        file_id=file_id,
        step_order=next_order,
        variant="A",
        delay_sec=delay_sec,
        is_active=True,
    )
    await state.clear()
    ch = await channel_repo.get(chat_id)
    if ch is not None:
        await show_funnel_screen(message.from_user.id, ch, template_repo, ui)

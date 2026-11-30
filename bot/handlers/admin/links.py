from datetime import UTC, datetime, timedelta

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from bot.database.repositories.channels import ChannelRepo
from bot.database.repositories.links import InviteLinkRecord, LinkRepo
from bot.handlers.admin.states import AdminStates
from bot.keyboards.admin import kb_cancel, kb_link_card, kb_link_rules, kb_links_list
from bot.keyboards.callbacks import LinkCB, NavCB
from bot.middlewares.auth import IsAdminFilter
from bot.services.exporter import build_links_csv
from bot.services.ui import UIManager
from bot.texts.ru import esc, fmt_num

router = Router(name="admin_links")
router.message.filter(IsAdminFilter(True))
router.callback_query.filter(IsAdminFilter(True))


async def show_links_screen(
    user_id: int,
    chat_id: int,
    channel_repo: ChannelRepo,
    link_repo: LinkRepo,
    ui: UIManager,
    prefer: Message | None = None,
) -> None:
    stats = await link_repo.get_stats(chat_id if chat_id != 0 else None)
    links = [
        ln
        for ln in (
            await link_repo.list_by_channel(chat_id)
            if chat_id != 0
            else [
                ln
                for ch in await channel_repo.list_all()
                for ln in await link_repo.list_by_channel(ch.chat_id)
            ]
        )
    ]

    ch = await channel_repo.get(chat_id) if chat_id != 0 else None
    header = f"Ссылки — {esc(ch.title)}" if ch else "Все ссылки"
    lines = [f"<b>{header}</b>\n"]
    if not stats:
        lines.append("Инвайт-ссылок пока нет.")
    for idx, st in enumerate(stats[:10], start=1):
        lines.append(
            f"{idx}. <b>{esc(st['name'])}</b>\n"
            f"   Заявок: {fmt_num(st['requests'])} | Принято: {fmt_num(st['approved'])} | "
            f"Осталось: {fmt_num(st['alive'])} ({st['retention_pct']}%)"
        )
        if st["budget"] > 0:
            lines.append(
                f"   Бюджет: {st['budget']:.0f} {st['currency']} | "
                f"Цена живого: {st['cpa_alive']:.1f} {st['currency']}"
            )
    await ui.show_screen(user_id, "\n".join(lines), kb_links_list(chat_id, links), prefer)


async def show_link_card(
    user_id: int, link: InviteLinkRecord, link_repo: LinkRepo, ui: UIManager, prefer: Message | None = None
) -> None:
    all_stats = await link_repo.get_stats(link.chat_id)
    st = next((s for s in all_stats if s["id"] == link.id), None)
    req_n = st["requests"] if st else 0
    app_n = st["approved"] if st else 0
    alive_n = st["alive"] if st else 0
    ret = st["retention_pct"] if st else 0.0
    cpa_a = st["cpa_alive"] if st else 0.0
    lim_lbl = f"{link.approvals_count}/{link.max_approvals}" if link.max_approvals > 0 else "Без лимита"

    text = (
        f"<b>Ссылка: {esc(link.name)}</b>\n"
        f"Статус: {'Отозвана' if link.is_revoked else 'Активна'}\n\n"
        f"Заявок: {req_n} | Принято: {app_n} | Живых: {alive_n} ({ret}%)\n"
        f"Бюджет: {link.budget:.0f} {link.currency} | CPA живого: {cpa_a:.1f}\n"
        f"Лимит одобрений: {lim_lbl}"
    )
    await ui.show_screen(user_id, text, kb_link_card(link), prefer)


@router.callback_query(NavCB.filter(F.screen.in_({"ch_links", "links_all"})))
async def on_nav_links(
    cq: CallbackQuery,
    callback_data: NavCB,
    state: FSMContext,
    channel_repo: ChannelRepo,
    link_repo: LinkRepo,
    ui: UIManager,
) -> None:
    await state.clear()
    await cq.answer()
    chat_id = callback_data.id if callback_data.screen == "ch_links" else 0
    await show_links_screen(
        cq.from_user.id, chat_id, channel_repo, link_repo, ui, cq.message if isinstance(cq.message, Message) else None
    )


@router.callback_query(LinkCB.filter())
async def on_link_action(
    cq: CallbackQuery,
    callback_data: LinkCB,
    state: FSMContext,
    bot: Bot,
    channel_repo: ChannelRepo,
    link_repo: LinkRepo,
    ui: UIManager,
) -> None:
    act = callback_data.action
    chat_id = callback_data.chat_id
    link_id = callback_data.link_id
    prefer = cq.message if isinstance(cq.message, Message) else None

    if act == "new":
        await cq.answer()
        await state.update_data(chat_id=chat_id)
        await state.set_state(AdminStates.waiting_link_name)
        await ui.show_screen(
            cq.from_user.id,
            "Отправьте название новой ссылки (и опционально через пробел: лимит одобрений и срок в часах, например <code>Реклама 500 48</code>).",
            kb_cancel("ch_links", chat_id),
            prefer,
        )
        return

    if act == "csv":
        stats = await link_repo.get_stats(chat_id if chat_id != 0 else None)
        payload = build_links_csv(stats)
        await cq.answer()
        await bot.send_document(
            cq.from_user.id,
            BufferedInputFile(payload, filename="links_stats.csv"),
        )
        return

    link = await link_repo.get(link_id)
    if link is None:
        await cq.answer("Ссылка не найдена.", show_alert=True)
        return

    if act == "view":
        await cq.answer()
        await show_link_card(cq.from_user.id, link, link_repo, ui, prefer)
        return

    if act == "url":
        await cq.answer()
        await bot.send_message(cq.from_user.id, f"<code>{esc(link.invite_url)}</code>")
        return

    if act == "budget":
        await cq.answer()
        await state.update_data(link_id=link.id)
        await state.set_state(AdminStates.waiting_link_budget)
        await ui.show_screen(
            cq.from_user.id,
            "Отправьте бюджет на ссылку (например, <code>5000</code> или <code>120 USD</code>).",
            kb_cancel("ch_links", link.chat_id),
            prefer,
        )
        return

    if act == "limit":
        await cq.answer()
        await state.update_data(link_id=link.id)
        await state.set_state(AdminStates.waiting_link_limit)
        await ui.show_screen(
            cq.from_user.id,
            "Отправьте лимит одобренных заявок для авто-отзыва ссылки (<code>0</code> — без лимита).",
            kb_cancel("ch_links", link.chat_id),
            prefer,
        )
        return

    if act == "wel":
        await cq.answer()
        await state.update_data(chat_id=link.chat_id, step=0, variant="A", link_id=link.id)
        await state.set_state(AdminStates.waiting_welcome_content)
        await ui.show_screen(
            cq.from_user.id,
            f"Отправьте особое приветствие для ссылки «{esc(link.name)}».",
            kb_cancel("ch_links", link.chat_id),
            prefer,
        )
        return

    if act == "rules":
        await cq.answer()
        await ui.show_screen(
            cq.from_user.id,
            f"<b>Правила ссылки: {esc(link.name)}</b>\n\nПереопределяют настройки канала для этой ссылки.",
            kb_link_rules(link),
            prefer,
        )
        return

    if act == "ov_mode":
        ov = dict(link.override_config)
        order = [None, "instant", "delay", "hold"]
        cur = ov.get("mode")
        nxt = order[(order.index(cur) + 1) % len(order)] if cur in order else "instant"
        if nxt is None:
            ov.pop("mode", None)
        else:
            ov["mode"] = nxt
        await link_repo.set_override(link.id, ov)
        link = await link_repo.get(link.id) or link
        await cq.answer()
        await ui.show_screen(cq.from_user.id, f"<b>Правила ссылки: {esc(link.name)}</b>", kb_link_rules(link), prefer)
        return

    if act == "ov_cap":
        ov = dict(link.override_config)
        cur = ov.get("captcha_enabled")
        nxt = True if cur is None else (False if cur is True else None)
        if nxt is None:
            ov.pop("captcha_enabled", None)
        else:
            ov["captcha_enabled"] = nxt
        await link_repo.set_override(link.id, ov)
        link = await link_repo.get(link.id) or link
        await cq.answer()
        await ui.show_screen(cq.from_user.id, f"<b>Правила ссылки: {esc(link.name)}</b>", kb_link_rules(link), prefer)
        return

    if act == "ov_op":
        ov = dict(link.override_config)
        cur = ov.get("op_enabled")
        nxt = True if cur is None else (False if cur is True else None)
        if nxt is None:
            ov.pop("op_enabled", None)
        else:
            ov["op_enabled"] = nxt
        await link_repo.set_override(link.id, ov)
        link = await link_repo.get(link.id) or link
        await cq.answer()
        await ui.show_screen(cq.from_user.id, f"<b>Правила ссылки: {esc(link.name)}</b>", kb_link_rules(link), prefer)
        return

    if act == "ov_rst":
        await link_repo.set_override(link.id, {})
        link = await link_repo.get(link.id) or link
        await cq.answer("Правила сброшены.")
        await ui.show_screen(cq.from_user.id, f"<b>Правила ссылки: {esc(link.name)}</b>", kb_link_rules(link), prefer)
        return

    if act == "revoke":
        try:
            await bot.revoke_chat_invite_link(link.chat_id, link.invite_url)
        except (TelegramBadRequest, TelegramForbiddenError):
            pass
        await link_repo.mark_revoked(link.id)
        link = await link_repo.get(link.id) or link
        await cq.answer("Ссылка отозвана.")
        await show_link_card(cq.from_user.id, link, link_repo, ui, prefer)


@router.message(AdminStates.waiting_link_name)
async def on_link_name_input(
    message: Message,
    state: FSMContext,
    bot: Bot,
    channel_repo: ChannelRepo,
    link_repo: LinkRepo,
    ui: UIManager,
) -> None:
    if message.from_user is None or not message.text:
        return
    await ui.delete_user_message(message)
    data = await state.get_data()
    chat_id = int(data["chat_id"])
    parts = message.text.strip().split()
    name = parts[0][:32]
    max_app = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
    exp_h = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
    exp_ts = int((datetime.now(UTC) + timedelta(hours=exp_h)).timestamp()) if exp_h > 0 else None

    try:
        inv = await bot.create_chat_invite_link(
            chat_id=chat_id,
            name=name,
            expire_date=exp_ts,
            creates_join_request=True,
        )
    except (TelegramBadRequest, TelegramForbiddenError) as e:
        await ui.show_screen(
            message.from_user.id,
            f"Не удалось создать ссылку: {esc(str(e))}",
            kb_cancel("ch_links", chat_id),
        )
        return

    link = await link_repo.upsert(chat_id, inv.invite_link, name=name, max_approvals=max_app, expire_date=exp_ts)
    await state.clear()
    await show_link_card(message.from_user.id, link, link_repo, ui)


@router.message(AdminStates.waiting_link_budget)
async def on_link_budget_input(
    message: Message, state: FSMContext, link_repo: LinkRepo, ui: UIManager
) -> None:
    if message.from_user is None or not message.text:
        return
    await ui.delete_user_message(message)
    data = await state.get_data()
    link_id = int(data["link_id"])
    parts = message.text.strip().split()
    try:
        budget = float(parts[0].replace(",", "."))
    except ValueError:
        await ui.show_screen(message.from_user.id, "Нужно число (например, 5000).", kb_cancel("links_all"))
        return
    currency = parts[1].upper()[:5] if len(parts) > 1 else "RUB"
    await link_repo.set_budget(link_id, budget, currency)
    await state.clear()
    link = await link_repo.get(link_id)
    if link is not None:
        await show_link_card(message.from_user.id, link, link_repo, ui)


@router.message(AdminStates.waiting_link_limit)
async def on_link_limit_input(
    message: Message, state: FSMContext, link_repo: LinkRepo, ui: UIManager
) -> None:
    if message.from_user is None or not message.text:
        return
    await ui.delete_user_message(message)
    data = await state.get_data()
    link_id = int(data["link_id"])
    if not message.text.strip().isdigit():
        await ui.show_screen(message.from_user.id, "Нужно целое число от 0.", kb_cancel("links_all"))
        return
    await link_repo.set_max_approvals(link_id, int(message.text.strip()))
    await state.clear()
    link = await link_repo.get(link_id)
    if link is not None:
        await show_link_card(message.from_user.id, link, link_repo, ui)

from datetime import UTC, datetime

from aiogram import Router
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import CommandStart
from aiogram.types import CallbackQuery, Message

from bot.database.repositories.channels import ChannelRepo
from bot.database.repositories.links import LinkRepo
from bot.database.repositories.requests import RequestRepo
from bot.database.repositories.users import UserRepo
from bot.keyboards.callbacks import UserByeCB, UserCapCB, UserOpCB
from bot.keyboards.user import kb_op_channels
from bot.services.approve_queue import ApproveQueue, QueueTask
from bot.services.captcha import CaptchaService, build_captcha_prompt_and_kb
from bot.services.op_checker import OPChecker
from bot.services.schedule_calc import compute_approve_at
from bot.texts.ru import (
    CAPTCHA_PASSED_INSTANT,
    CAPTCHA_PASSED_QUEUED,
    OP_NOT_SUBSCRIBED,
    OP_PROMPT,
    USER_START_STUB,
    esc,
)

router = Router(name="user_flow")


async def _finalize_after_checks(
    req_id: int,
    user_chat_id: int,
    channel_repo: ChannelRepo,
    link_repo: LinkRepo,
    request_repo: RequestRepo,
    approve_queue: ApproveQueue,
    message: Message,
) -> None:
    req = await request_repo.get(req_id)
    if req is None:
        return
    ch = await channel_repo.get(req.chat_id)
    if ch is None:
        return

    override: dict = {}
    if req.invite_link_id is not None:
        link = await link_repo.get(req.invite_link_id)
        if link is not None:
            override = link.override_config

    eff_mode = str(override.get("mode") or ch.mode)
    if eff_mode == "hold":
        await request_repo.update_status(req.id, "pending")
        await message.bot.send_message(
            user_chat_id,
            CAPTCHA_PASSED_QUEUED,
        )
        return

    now = datetime.now(UTC)
    d_override = None
    if "delay_min" in override or "delay_max" in override:
        d_override = (int(override.get("delay_min", 0)), int(override.get("delay_max", 0)))
    approve_at = compute_approve_at(ch, mode_override=eff_mode, delay_override=d_override, now_utc=now)
    await request_repo.update_status(req.id, "queued", approve_at=approve_at.isoformat())

    if approve_at <= now:
        approve_queue.enqueue(
            QueueTask(
                action="approve",
                request_id=req.id,
                chat_id=req.chat_id,
                user_id=req.user_id,
                user_chat_id=user_chat_id,
            )
        )
        await message.bot.send_message(
            user_chat_id,
            CAPTCHA_PASSED_INSTANT.format(channel_title=esc(ch.title)),
        )
    else:
        await message.bot.send_message(user_chat_id, CAPTCHA_PASSED_QUEUED)


@router.message(CommandStart())
async def on_user_start(
    message: Message,
    is_admin: bool,
    user_repo: UserRepo,
    request_repo: RequestRepo,
    channel_repo: ChannelRepo,
) -> None:
    if is_admin or message.from_user is None or message.chat.type != "private":
        return

    u = message.from_user
    await user_repo.upsert(u.id, u.username, u.first_name, u.last_name or "", reachable=True)

    pending = await request_repo.get_latest_pending_check_for_user(u.id)
    if pending is not None:
        ch = await channel_repo.get(pending.chat_id)
        if ch is not None:
            if pending.status == "captcha" and pending.captcha_data:
                text, kb = build_captcha_prompt_and_kb(
                    pending.id, ch.title, ch.captcha, pending.captcha_data
                )
                await message.answer(text, reply_markup=kb)
                return
            if pending.status == "op":
                await message.answer(
                    OP_PROMPT.format(channel_title=esc(ch.title)),
                    reply_markup=kb_op_channels(pending.id, ch.op_channels),
                )
                return

    await message.answer(USER_START_STUB)


@router.callback_query(UserCapCB.filter())
async def on_captcha_answer(
    cq: CallbackQuery,
    callback_data: UserCapCB,
    channel_repo: ChannelRepo,
    link_repo: LinkRepo,
    request_repo: RequestRepo,
    captcha_service: CaptchaService,
    op_checker: OPChecker,
    approve_queue: ApproveQueue,
) -> None:
    req = await request_repo.get(callback_data.req_id)
    if req is None or req.user_id != cq.from_user.id or req.status != "captcha" or not req.captcha_data:
        await cq.answer("Заявка уже обработана или не найдена.", show_alert=True)
        return

    expected = str(req.captcha_data.get("answer", "ok"))
    if callback_data.ans != expected:
        await cq.answer("Неверный ответ, попробуйте ещё раз.", show_alert=True)
        return

    await cq.answer("Проверка пройдена.")
    ch = await channel_repo.get(req.chat_id)
    if ch is None or cq.message is None:
        return

    auto_del = int(ch.captcha.get("auto_delete_sec", 5))
    await captcha_service.schedule_cleanup(cq.message.chat.id, cq.message.message_id, auto_del)

    override: dict = {}
    if req.invite_link_id is not None:
        link = await link_repo.get(req.invite_link_id)
        if link is not None:
            override = link.override_config

    eff_op = bool(override["op_enabled"] if "op_enabled" in override else ch.op_enabled)
    user_chat_id = int(req.captcha_data.get("user_chat_id") or cq.from_user.id)

    if eff_op and ch.op_channels:
        op_res = await op_checker.check_user(ch, req.user_id)
        if not op_res.ok:
            await request_repo.update_status(req.id, "op")
            await cq.message.bot.send_message(
                user_chat_id,
                OP_PROMPT.format(channel_title=esc(ch.title)),
                reply_markup=kb_op_channels(req.id, ch.op_channels),
            )
            return

    await _finalize_after_checks(
        req.id, user_chat_id, channel_repo, link_repo, request_repo, approve_queue, cq.message
    )


@router.callback_query(UserOpCB.filter())
async def on_op_verify(
    cq: CallbackQuery,
    callback_data: UserOpCB,
    channel_repo: ChannelRepo,
    link_repo: LinkRepo,
    request_repo: RequestRepo,
    captcha_service: CaptchaService,
    op_checker: OPChecker,
    approve_queue: ApproveQueue,
) -> None:
    req = await request_repo.get(callback_data.req_id)
    if req is None or req.user_id != cq.from_user.id or req.status != "op":
        await cq.answer("Заявка уже обработана или не найдена.", show_alert=True)
        return

    ch = await channel_repo.get(req.chat_id)
    if ch is None or cq.message is None:
        await cq.answer()
        return

    op_res = await op_checker.check_user(ch, req.user_id)
    if not op_res.ok:
        await cq.answer(OP_NOT_SUBSCRIBED, show_alert=True)
        return

    await cq.answer("Подписка подтверждена.")
    auto_del = int(ch.captcha.get("auto_delete_sec", 5))
    await captcha_service.schedule_cleanup(cq.message.chat.id, cq.message.message_id, auto_del)

    user_chat_id = int((req.captcha_data or {}).get("user_chat_id") or cq.from_user.id)
    await _finalize_after_checks(
        req.id, user_chat_id, channel_repo, link_repo, request_repo, approve_queue, cq.message
    )


@router.callback_query(UserByeCB.filter())
async def on_bye_poll(cq: CallbackQuery, callback_data: UserByeCB) -> None:
    await cq.answer("Спасибо за ответ.")
    if cq.message is not None:
        try:
            await cq.message.edit_reply_markup(reply_markup=None)
        except (TelegramBadRequest, TelegramForbiddenError):
            pass

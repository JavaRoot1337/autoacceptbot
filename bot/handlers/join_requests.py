from datetime import UTC, datetime

from aiogram import Router
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.types import ChatJoinRequest, InlineKeyboardButton, InlineKeyboardMarkup

from bot.database.repositories.channels import ChannelRepo
from bot.database.repositories.links import LinkRepo
from bot.database.repositories.requests import RequestRepo
from bot.database.repositories.users import UserRepo
from bot.keyboards.callbacks import ChanActCB
from bot.keyboards.user import kb_op_channels
from bot.services.antiraid import AntiraidService
from bot.services.approve_queue import ApproveQueue, QueueTask
from bot.services.captcha import CaptchaService, generate_captcha_challenge
from bot.services.filters import FilterService
from bot.services.notifier import Notifier
from bot.services.op_checker import OPChecker
from bot.services.schedule_calc import compute_approve_at
from bot.texts.ru import ALERT_ANTIRAID, OP_PROMPT, esc

router = Router(name="join_requests")


def _kb_antiraid_alert(chat_id: int, buf_count: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"Принять буфер ({buf_count})",
                    callback_data=ChanActCB(chat_id=chat_id, action="buf_all").pack(),
                ),
                InlineKeyboardButton(
                    text="Отклонить буфер",
                    callback_data=ChanActCB(chat_id=chat_id, action="buf_dec").pack(),
                ),
            ],
            [
                InlineKeyboardButton(
                    text="Включить капчу",
                    callback_data=ChanActCB(chat_id=chat_id, action="raid_cap").pack(),
                ),
                InlineKeyboardButton(
                    text="Снять паузу",
                    callback_data=ChanActCB(chat_id=chat_id, action="raid_off").pack(),
                ),
            ],
        ]
    )


@router.chat_join_request()
async def on_join_request(
    event: ChatJoinRequest,
    channel_repo: ChannelRepo,
    user_repo: UserRepo,
    link_repo: LinkRepo,
    request_repo: RequestRepo,
    antiraid: AntiraidService,
    filter_service: FilterService,
    captcha_service: CaptchaService,
    op_checker: OPChecker,
    approve_queue: ApproveQueue,
    notifier: Notifier,
) -> None:
    user = event.from_user
    chat = event.chat
    await user_repo.upsert(
        user_id=user.id,
        username=user.username,
        first_name=user.first_name,
        last_name=user.last_name or "",
    )

    channel, _ = await channel_repo.upsert(chat.id, chat.title or str(chat.id), chat.username)

    link_id: int | None = None
    override: dict = {}
    if event.invite_link is not None:
        link = await link_repo.upsert(
            chat_id=chat.id,
            invite_url=event.invite_link.invite_link,
            name=event.invite_link.name or "",
        )
        link_id = link.id
        override = link.override_config

    raid = antiraid.record_and_check(chat.id, channel.antiraid)
    if raid is not None:
        if raid.action == "captcha":
            cap = dict(channel.captcha)
            cap["enabled"] = True
            await channel_repo.set_captcha(chat.id, cap)
            action_label = "Капча"
        else:
            await channel_repo.set_mode(chat.id, "hold")
            action_label = "Пауза (буфер)"
        channel = await channel_repo.get(chat.id) or channel
        buf_count = await request_repo.count_hold(chat.id) + 1
        alert_text = ALERT_ANTIRAID.format(
            title=esc(channel.title),
            count=raid.count,
            window=raid.window_sec,
            threshold=raid.threshold,
            action_label=action_label,
        )
        await notifier.notify_admins(
            alert_text,
            chat_id=chat.id,
            reply_markup=_kb_antiraid_alert(chat.id, buf_count),
        )
        await notifier.log_event(alert_text)

    decision = await filter_service.evaluate(channel, user, event.bio)
    if decision.outcome == "bypass":
        req = await request_repo.create(chat.id, user.id, link_id, status="queued")
        approve_queue.enqueue(
            QueueTask(
                action="approve",
                request_id=req.id,
                chat_id=chat.id,
                user_id=user.id,
                user_chat_id=event.user_chat_id,
                user=user,
            )
        )
        return

    if decision.outcome == "decline":
        req = await request_repo.create(chat.id, user.id, link_id, status="declined")
        approve_queue.enqueue(
            QueueTask(
                action="decline",
                request_id=req.id,
                chat_id=chat.id,
                user_id=user.id,
                user_chat_id=event.user_chat_id,
                send_welcome=False,
            )
        )
        return

    if decision.outcome == "hold":
        await request_repo.create(chat.id, user.id, link_id, status="pending")
        return

    eff_mode = str(override.get("mode") or channel.mode)
    if eff_mode == "hold":
        await request_repo.create(chat.id, user.id, link_id, status="pending")
        return

    eff_captcha = bool(
        override["captcha_enabled"]
        if "captcha_enabled" in override
        else channel.captcha.get("enabled", False)
    )
    if eff_captcha:
        ctype, cdata = generate_captcha_challenge(channel.captcha)
        cdata["type"] = ctype
        cdata["user_chat_id"] = event.user_chat_id
        req = await request_repo.create(
            chat.id, user.id, link_id, status="captcha", captcha_data=cdata
        )
        await captcha_service.send_challenge(req.id, event.user_chat_id, channel, cdata)
        return

    eff_op = bool(override["op_enabled"] if "op_enabled" in override else channel.op_enabled)
    if eff_op and channel.op_channels:
        op_res = await op_checker.check_user(channel, user.id)
        if not op_res.ok:
            req = await request_repo.create(
                chat.id,
                user.id,
                link_id,
                status="op",
                captcha_data={"user_chat_id": event.user_chat_id},
            )
            try:
                await event.bot.send_message(
                    chat_id=event.user_chat_id,
                    text=OP_PROMPT.format(channel_title=esc(channel.title)),
                    reply_markup=kb_op_channels(req.id, channel.op_channels),
                )
            except (TelegramBadRequest, TelegramForbiddenError):
                pass
            return

    now = datetime.now(UTC)
    d_override = None
    if "delay_min" in override or "delay_max" in override:
        d_override = (int(override.get("delay_min", 0)), int(override.get("delay_max", 0)))
    approve_at = compute_approve_at(channel, mode_override=eff_mode, delay_override=d_override, now_utc=now)
    req = await request_repo.create(
        chat.id,
        user.id,
        link_id,
        status="queued",
        approve_at=approve_at.isoformat(),
    )
    if approve_at <= now:
        approve_queue.enqueue(
            QueueTask(
                action="approve",
                request_id=req.id,
                chat_id=chat.id,
                user_id=user.id,
                user_chat_id=event.user_chat_id,
                user=user,
            )
        )

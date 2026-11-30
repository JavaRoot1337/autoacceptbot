import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.types import User

from bot.database.repositories.channels import ChannelRepo
from bot.database.repositories.links import LinkRepo
from bot.database.repositories.members import MemberRepo
from bot.database.repositories.requests import RequestRepo
from bot.database.repositories.users import UserRepo
from bot.services.notifier import Notifier
from bot.services.welcome import WelcomeService
from bot.texts.ru import ALERT_NO_RIGHTS, CAPTCHA_TIMEOUT_MSG, esc

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class QueueTask:
    action: str  # approve | decline
    request_id: int
    chat_id: int
    user_id: int
    user_chat_id: int | None = None
    user: User | None = None
    send_welcome: bool = True
    notify_timeout: bool = False


class ApproveQueue:
    def __init__(
        self,
        bot: Bot,
        channel_repo: ChannelRepo,
        request_repo: RequestRepo,
        link_repo: LinkRepo,
        member_repo: MemberRepo,
        user_repo: UserRepo,
        welcome: WelcomeService,
        notifier: Notifier,
        rate_per_sec: int = 22,
    ) -> None:
        self.bot = bot
        self.channel_repo = channel_repo
        self.request_repo = request_repo
        self.link_repo = link_repo
        self.member_repo = member_repo
        self.user_repo = user_repo
        self.welcome = welcome
        self.notifier = notifier
        self.interval = 1.0 / max(1, min(rate_per_sec, 28))

        self._queue: asyncio.Queue[QueueTask] = asyncio.Queue()
        self._enqueued_ids: set[int] = set()
        self._worker_task: asyncio.Task[None] | None = None
        self._stopping = False

    def start(self) -> None:
        if self._worker_task is None or self._worker_task.done():
            self._stopping = False
            self._worker_task = asyncio.create_task(self._worker(), name="approve-queue")

    async def stop(self, drain_sec: float = 10.0) -> None:
        self._stopping = True
        if self._worker_task is None:
            return
        if not self._queue.empty():
            try:
                async with asyncio.timeout(drain_sec):
                    await self._queue.join()
            except TimeoutError:
                logger.warning("ApproveQueue shutdown timed out with %d pending items", self._queue.qsize())
        self._worker_task.cancel()
        try:
            await self._worker_task
        except asyncio.CancelledError:
            pass
        self._worker_task = None

    def enqueue(self, task: QueueTask) -> bool:
        if self._stopping or task.request_id in self._enqueued_ids:
            return False
        self._enqueued_ids.add(task.request_id)
        self._queue.put_nowait(task)
        return True

    async def _worker(self) -> None:
        while True:
            task = await self._queue.get()
            try:
                await self._process_with_retry(task)
                await asyncio.sleep(self.interval)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Unhandled error in ApproveQueue for req=%s", task.request_id)
            finally:
                self._enqueued_ids.discard(task.request_id)
                self._queue.task_done()

    async def _process_with_retry(self, task: QueueTask) -> None:
        for attempt in range(3):
            try:
                await self._execute(task)
                return
            except TelegramRetryAfter as e:
                wait = float(e.retry_after) + 0.5
                logger.warning("FloodWait %ss in ApproveQueue, sleeping", wait)
                await asyncio.sleep(wait)
            except TelegramForbiddenError:
                ch = await self.channel_repo.get(task.chat_id)
                title = ch.title if ch else str(task.chat_id)
                await self.notifier.notify_admins(ALERT_NO_RIGHTS.format(title=esc(title)), chat_id=task.chat_id)
                return
            except TelegramBadRequest as e:
                msg = str(e).lower()
                if any(
                    marker in msg
                    for marker in (
                        "user_already_participant",
                        "hide_requester_missing",
                        "request_not_found",
                        "user_id_invalid",
                    )
                ):
                    await self.request_repo.update_status(task.request_id, "expired", resolved=True)
                    return
                if "not enough rights" in msg or "chat_admin_required" in msg:
                    ch = await self.channel_repo.get(task.chat_id)
                    title = ch.title if ch else str(task.chat_id)
                    await self.notifier.notify_admins(ALERT_NO_RIGHTS.format(title=esc(title)), chat_id=task.chat_id)
                    return
                logger.warning("BadRequest for req=%s: %s", task.request_id, e)
                if attempt == 2:
                    await self.request_repo.update_status(task.request_id, "expired", resolved=True)
                    return

    async def _execute(self, task: QueueTask) -> None:
        req = await self.request_repo.get(task.request_id)
        if req is None or req.status in ("approved", "declined", "expired"):
            return

        if task.action == "decline":
            await self.bot.decline_chat_join_request(chat_id=task.chat_id, user_id=task.user_id)
            await self.request_repo.update_status(
                task.request_id,
                "expired" if task.notify_timeout else "declined",
                resolved=True,
            )
            if task.notify_timeout:
                ch = await self.channel_repo.get(task.chat_id)
                title = ch.title if ch else str(task.chat_id)
                target = task.user_chat_id or task.user_id
                try:
                    await self.bot.send_message(
                        target,
                        CAPTCHA_TIMEOUT_MSG.format(channel_title=esc(title)),
                    )
                except (TelegramBadRequest, TelegramForbiddenError):
                    pass
            return

        channel = await self.channel_repo.get(task.chat_id)
        if channel is None:
            return

        now = datetime.now(UTC)
        if channel.hourly_limit > 0:
            since_h = (now - timedelta(hours=1)).isoformat()
            cnt_h = await self.request_repo.count_approved_since(channel.chat_id, since_h)
            if cnt_h >= channel.hourly_limit:
                next_at = (now + timedelta(seconds=60)).isoformat()
                await self.request_repo.update_status(task.request_id, "queued", approve_at=next_at)
                return

        if channel.daily_limit > 0:
            since_d = (now - timedelta(hours=24)).isoformat()
            cnt_d = await self.request_repo.count_approved_since(channel.chat_id, since_d)
            if cnt_d >= channel.daily_limit:
                next_at = (now + timedelta(minutes=5)).isoformat()
                await self.request_repo.update_status(task.request_id, "queued", approve_at=next_at)
                return

        await self.bot.approve_chat_join_request(chat_id=task.chat_id, user_id=task.user_id)
        await self.request_repo.update_status(task.request_id, "approved", resolved=True)
        await self.member_repo.record_join(task.chat_id, task.user_id, req.invite_link_id)

        if req.invite_link_id is not None:
            link = await self.link_repo.increment_approvals(req.invite_link_id)
            if link and link.max_approvals > 0 and link.approvals_count >= link.max_approvals and not link.is_revoked:
                try:
                    await self.bot.revoke_chat_invite_link(task.chat_id, link.invite_url)
                except (TelegramBadRequest, TelegramForbiddenError):
                    pass
                await self.link_repo.mark_revoked(link.id)

        if task.send_welcome:
            tg_user = task.user
            if tg_user is None:
                u_row = await self.user_repo.get(task.user_id)
                tg_user = User(
                    id=task.user_id,
                    is_bot=False,
                    first_name=str(u_row["first_name"]) if u_row else "друг",
                    last_name=str(u_row["last_name"]) if u_row else "",
                    username=u_row["username"] if u_row else None,
                )
            target = task.user_chat_id or task.user_id
            await self.welcome.send_welcome_and_schedule_funnel(
                target_chat_id=target,
                channel=channel,
                user=tg_user,
                invite_link_id=req.invite_link_id,
            )

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.types import FSInputFile

from bot.database.connection import Database
from bot.database.repositories.admin import AdminRepo
from bot.database.repositories.broadcasts import BroadcastRepo
from bot.database.repositories.channels import ChannelRepo
from bot.database.repositories.members import MemberRepo
from bot.database.repositories.requests import RequestRepo
from bot.database.repositories.templates import TemplateRepo
from bot.database.repositories.users import UserRepo
from bot.services.approve_queue import ApproveQueue, QueueTask
from bot.services.notifier import Notifier
from bot.services.welcome import WelcomeService, build_url_markup, render_template_text
from bot.texts.ru import CAPTCHA_REMINDER_MSG, esc, fmt_num, parse_tz_offset

logger = logging.getLogger(__name__)


class Scheduler:
    def __init__(
        self,
        bot: Bot,
        db: Database,
        backup_dir: Path,
        channel_repo: ChannelRepo,
        request_repo: RequestRepo,
        template_repo: TemplateRepo,
        broadcast_repo: BroadcastRepo,
        member_repo: MemberRepo,
        user_repo: UserRepo,
        admin_repo: AdminRepo,
        approve_queue: ApproveQueue,
        welcome: WelcomeService,
        notifier: Notifier,
    ) -> None:
        self.bot = bot
        self.db = db
        self.backup_dir = backup_dir
        self.channel_repo = channel_repo
        self.request_repo = request_repo
        self.template_repo = template_repo
        self.broadcast_repo = broadcast_repo
        self.member_repo = member_repo
        self.user_repo = user_repo
        self.admin_repo = admin_repo
        self.approve_queue = approve_queue
        self.welcome = welcome
        self.notifier = notifier

        self._stop_event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._last_report_date: str | None = None
        self._last_backup_date: str | None = None

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._stop_event.clear()
            self._task = asyncio.create_task(self._loop(), name="scheduler")

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Scheduler tick error")
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=2.0)
            except TimeoutError:
                pass

    async def tick(self) -> None:
        now = datetime.now(UTC)
        now_iso = now.isoformat()
        await self._process_due_queued(now_iso)
        await self._process_captcha_timeouts(now)
        await self._process_scheduled_messages(now_iso)
        await self._process_service_messages(now_iso)
        await self._process_broadcast_deletes(now_iso)
        await self._process_periodic_jobs(now)

    async def _process_due_queued(self, now_iso: str) -> None:
        due = await self.request_repo.list_due_queued(now_iso)
        for req in due:
            self.approve_queue.enqueue(
                QueueTask(
                    action="approve",
                    request_id=req.id,
                    chat_id=req.chat_id,
                    user_id=req.user_id,
                )
            )

    async def _process_captcha_timeouts(self, now: datetime) -> None:
        active = await self.request_repo.list_active_captchas()
        if not active:
            return
        channels_cache: dict[int, object] = {}
        for req in active:
            ch = channels_cache.get(req.chat_id)
            if ch is None:
                ch = await self.channel_repo.get(req.chat_id)
                if ch is None:
                    continue
                channels_cache[req.chat_id] = ch

            timeout_sec = int(ch.captcha.get("timeout_sec", 600))
            action = str(ch.captcha.get("timeout_action", "decline"))
            created = datetime.fromisoformat(req.created_at)
            elapsed = (now - created).total_seconds()

            if action == "remind_decline" and not req.reminded and elapsed >= timeout_sec * 0.5:
                await self.request_repo.mark_reminded(req.id)
                try:
                    await self.bot.send_message(
                        req.user_id,
                        CAPTCHA_REMINDER_MSG.format(channel_title=esc(ch.title)),
                    )
                except (TelegramBadRequest, TelegramForbiddenError):
                    pass

            if elapsed >= timeout_sec:
                self.approve_queue.enqueue(
                    QueueTask(
                        action="decline",
                        request_id=req.id,
                        chat_id=req.chat_id,
                        user_id=req.user_id,
                        send_welcome=False,
                        notify_timeout=True,
                    )
                )

    async def _process_scheduled_messages(self, now_iso: str) -> None:
        due = await self.template_repo.list_due_scheduled(now_iso)
        for item in due:
            sm_id = int(item["id"])
            uid = int(item["user_id"])
            chat_id = int(item["chat_id"])
            tpl_id = int(item["template_id"])

            u = await self.user_repo.get(uid)
            if u is None or not u["is_reachable"]:
                await self.template_repo.cancel_all_for_user(uid)
                continue

            ch = await self.channel_repo.get(chat_id)
            tpl = await self.template_repo.get(tpl_id)
            if ch is None or tpl is None or not tpl.is_active:
                await self.template_repo.set_scheduled_status(sm_id, "cancelled")
                continue

            # Verify user is still subscribed before sending funnel step
            still_member = True
            try:
                member = await self.bot.get_chat_member(chat_id, uid)
                if member.status in ("left", "kicked"):
                    still_member = False
            except (TelegramBadRequest, TelegramForbiddenError):
                pass

            if not still_member:
                await self.template_repo.cancel_funnel_for_user(chat_id, uid)
                continue

            text = render_template_text(
                tpl.text,
                ch.title,
                str(u["first_name"]),
                str(u["last_name"]),
                u["username"],
            )
            markup = build_url_markup(tpl.buttons)
            msg = await self.welcome.send_content(uid, tpl.content_type, text, tpl.file_id, markup)
            await self.template_repo.set_scheduled_status(sm_id, "sent" if msg else "cancelled")

    async def _process_service_messages(self, now_iso: str) -> None:
        due = await self.template_repo.pop_due_service_messages(now_iso)
        for item in due:
            try:
                await self.bot.delete_message(int(item["chat_id"]), int(item["message_id"]))
            except (TelegramBadRequest, TelegramForbiddenError):
                pass

    async def _process_broadcast_deletes(self, now_iso: str) -> None:
        due = await self.broadcast_repo.pop_due_deletes(now_iso)
        for item in due:
            try:
                await self.bot.delete_message(int(item["user_id"]), int(item["message_id"]))
            except (TelegramBadRequest, TelegramForbiddenError):
                pass

    async def _process_periodic_jobs(self, now_utc: datetime) -> None:
        tz_name = await self.admin_repo.get_setting("timezone", "UTC+3")
        tz = parse_tz_offset(str(tz_name))
        local = now_utc.astimezone(tz)
        date_str = local.strftime("%Y-%m-%d")
        hhmm = local.strftime("%H:%M")

        report_cfg = await self.admin_repo.get_setting(
            "auto_report", {"enabled": False, "period": "daily", "time": "21:00"}
        )
        if report_cfg.get("enabled") and hhmm == str(report_cfg.get("time", "21:00")):
            if self._last_report_date != date_str:
                if report_cfg.get("period", "daily") == "daily" or local.weekday() == 0:
                    self._last_report_date = date_str
                    await self.send_auto_report(now_utc)

        backup_cfg = await self.admin_repo.get_setting(
            "auto_backup", {"enabled": True, "time": "03:00", "keep": 7}
        )
        if backup_cfg.get("enabled") and hhmm == str(backup_cfg.get("time", "03:00")):
            if self._last_backup_date != date_str:
                self._last_backup_date = date_str
                await self.run_backup(keep=int(backup_cfg.get("keep", 7)), send_to_owner=False)

    async def send_auto_report(self, now_utc: datetime) -> None:
        since = (now_utc - timedelta(days=1)).isoformat()
        stats = await self.request_repo.count_stats(since_iso=since)
        left_cnt = await self.member_repo.count_left_since(since_iso=since)
        approved = stats["approved"]
        retention = round(((approved - left_cnt) / approved) * 100, 1) if approved > 0 else 100.0
        text = (
            "<b>Сводка за 24 часа</b>\n\n"
            f"Заявок: {fmt_num(stats['total'])}\n"
            f"Одобрено: {fmt_num(approved)} | Отклонено: {fmt_num(stats['declined'])}\n"
            f"В буфере: {fmt_num(stats['buffered'])}\n"
            f"Отписок: {fmt_num(left_cnt)} | Удержание: {retention}%"
        )
        await self.notifier.notify_owner(text)

    @staticmethod
    def _rotate_backups(backup_dir: Path, keep: int) -> None:
        backups = sorted(backup_dir.glob("bot_*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in backups[keep:]:
            try:
                old.unlink()
            except OSError:
                pass

    async def run_backup(self, keep: int = 7, send_to_owner: bool = False) -> Path:
        stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
        dest = self.backup_dir / f"bot_{stamp}.db"
        await self.db.backup_to(dest)
        await asyncio.to_thread(self._rotate_backups, self.backup_dir, keep)

        if send_to_owner:
            try:
                await self.bot.send_document(
                    chat_id=self.notifier.owner_id,
                    document=FSInputFile(dest),
                    caption=f"Резервная копия БД: {dest.name}",
                )
            except (TelegramBadRequest, TelegramForbiddenError) as e:
                logger.warning("Failed to send backup to owner: %s", e)
        return dest

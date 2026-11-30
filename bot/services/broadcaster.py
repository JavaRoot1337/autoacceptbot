import asyncio
import logging
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot.database.repositories.broadcasts import BroadcastRepo
from bot.database.repositories.users import UserRepo
from bot.keyboards.callbacks import BcCB, NavCB
from bot.services.welcome import WelcomeService, build_url_markup
from bot.texts.ru import fmt_duration, fmt_num

logger = logging.getLogger(__name__)


def _kb_progress(broadcast_id: int, paused: bool) -> InlineKeyboardMarkup:
    toggle_btn = (
        InlineKeyboardButton(
            text="Продолжить",
            callback_data=BcCB(action="resume", id=broadcast_id).pack(),
        )
        if paused
        else InlineKeyboardButton(
            text="Пауза",
            callback_data=BcCB(action="pause", id=broadcast_id).pack(),
        )
    )
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                toggle_btn,
                InlineKeyboardButton(
                    text="Остановить",
                    callback_data=BcCB(action="stop", id=broadcast_id).pack(),
                ),
            ]
        ]
    )


def _kb_finished() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="В меню", callback_data=NavCB(screen="menu").pack())]
        ]
    )


def _format_progress(
    status_line: str,
    done: int,
    total: int,
    sent: int,
    failed: int,
    rate: float,
) -> str:
    pct = round((done / total) * 100) if total > 0 else 100
    remaining = max(0, total - done)
    eta = fmt_duration(round(remaining / rate)) if rate > 0.2 and remaining > 0 else "0 сек"
    return (
        f"<b>{status_line}</b>\n\n"
        f"Прогресс: {fmt_num(done)} / {fmt_num(total)} ({pct}%)\n"
        f"Успешно: {fmt_num(sent)} | Ошибок: {fmt_num(failed)}\n"
        f"Скорость: ~{rate:.0f} сообщ/сек | Осталось: ~{eta}"
    )


class Broadcaster:
    def __init__(
        self,
        bot: Bot,
        broadcast_repo: BroadcastRepo,
        user_repo: UserRepo,
        welcome: WelcomeService,
    ) -> None:
        self.bot = bot
        self.broadcast_repo = broadcast_repo
        self.user_repo = user_repo
        self.welcome = welcome

        self._tasks: dict[int, asyncio.Task[None]] = {}
        self._pause_events: dict[int, asyncio.Event] = {}
        self._stop_flags: set[int] = set()

    async def start_broadcast(
        self,
        admin_id: int,
        segment: dict[str, Any],
        content: dict[str, Any],
        delete_after_sec: int,
        silent: bool,
        progress_chat_id: int,
        progress_message_id: int,
    ) -> int:
        user_ids = await self.user_repo.get_segment_user_ids(segment)
        bid = await self.broadcast_repo.create(
            admin_id=admin_id,
            segment=segment,
            content=content,
            total=len(user_ids),
            delete_after_sec=delete_after_sec,
            silent=silent,
        )
        ev = asyncio.Event()
        ev.set()
        self._pause_events[bid] = ev
        task = asyncio.create_task(
            self._run(bid, user_ids, content, delete_after_sec, silent, progress_chat_id, progress_message_id),
            name=f"broadcast-{bid}",
        )
        self._tasks[bid] = task
        return bid

    async def pause(self, broadcast_id: int) -> None:
        ev = self._pause_events.get(broadcast_id)
        if ev is not None:
            ev.clear()
        await self.broadcast_repo.set_status(broadcast_id, "paused")

    async def resume(self, broadcast_id: int) -> None:
        ev = self._pause_events.get(broadcast_id)
        if ev is not None:
            ev.set()
        await self.broadcast_repo.set_status(broadcast_id, "running")

    async def stop(self, broadcast_id: int) -> None:
        self._stop_flags.add(broadcast_id)
        ev = self._pause_events.get(broadcast_id)
        if ev is not None:
            ev.set()
        await self.broadcast_repo.set_status(broadcast_id, "stopped", finished=True)

    async def stop_all(self) -> None:
        for bid in list(self._tasks):
            self._stop_flags.add(bid)
            ev = self._pause_events.get(bid)
            if ev is not None:
                ev.set()
        for task in list(self._tasks.values()):
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    async def _run(
        self,
        bid: int,
        user_ids: list[int],
        content: dict[str, Any],
        delete_after_sec: int,
        silent: bool,
        chat_id: int,
        message_id: int,
    ) -> None:
        total = len(user_ids)
        sent = 0
        failed = 0
        started = time.monotonic()
        last_ui = 0.0
        markup = build_url_markup(content.get("buttons", []))
        ctype = str(content.get("content_type", "text"))
        file_id = content.get("file_id")
        text = str(content.get("text", ""))

        try:
            for uid in user_ids:
                ev = self._pause_events[bid]
                if not ev.is_set():
                    await self._edit_progress(
                        chat_id, message_id,
                        _format_progress("Рассылка на паузе", sent + failed, total, sent, failed, 0.0),
                        _kb_progress(bid, paused=True),
                    )
                    await ev.wait()

                if bid in self._stop_flags:
                    break

                ok = await self._send_one(bid, uid, ctype, text, file_id, markup, silent, delete_after_sec)
                if ok:
                    sent += 1
                else:
                    failed += 1

                now = time.monotonic()
                if now - last_ui >= 3.5:
                    elapsed = max(0.5, now - started)
                    rate = (sent + failed) / elapsed
                    await self.broadcast_repo.update_progress(bid, sent, failed)
                    await self._edit_progress(
                        chat_id, message_id,
                        _format_progress("Рассылка выполняется", sent + failed, total, sent, failed, rate),
                        _kb_progress(bid, paused=False),
                    )
                    last_ui = now

                await asyncio.sleep(0.045)

            await self.broadcast_repo.update_progress(bid, sent, failed)
            stopped = bid in self._stop_flags
            await self.broadcast_repo.set_status(bid, "stopped" if stopped else "done", finished=True)
            title = "Рассылка остановлена" if stopped else "Рассылка завершена"
            elapsed = max(0.5, time.monotonic() - started)
            rate = (sent + failed) / elapsed
            await self._edit_progress(
                chat_id, message_id,
                _format_progress(title, sent + failed, total, sent, failed, rate),
                _kb_finished(),
            )
        finally:
            self._tasks.pop(bid, None)
            self._pause_events.pop(bid, None)
            self._stop_flags.discard(bid)

    async def _send_one(
        self,
        bid: int,
        uid: int,
        ctype: str,
        text: str,
        file_id: str | None,
        markup: InlineKeyboardMarkup | None,
        silent: bool,
        delete_after_sec: int,
    ) -> bool:
        for _ in range(2):
            try:
                msg = await self.welcome.send_content(
                    uid, ctype, text, file_id, reply_markup=markup, disable_notification=silent
                )
                if msg is None:
                    return False
                if delete_after_sec > 0:
                    del_at = (datetime.now(UTC) + timedelta(seconds=delete_after_sec)).isoformat()
                    await self.broadcast_repo.add_sent_message(bid, uid, msg.message_id, del_at)
                return True
            except TelegramRetryAfter as e:
                await asyncio.sleep(float(e.retry_after) + 0.5)
            except TelegramForbiddenError:
                await self.user_repo.mark_reachable(uid, False)
                return False
            except TelegramBadRequest as e:
                if "deactivated" in str(e).lower() or "chat not found" in str(e).lower():
                    await self.user_repo.mark_reachable(uid, False)
                return False
        return False

    async def _edit_progress(
        self, chat_id: int, message_id: int, text: str, reply_markup: InlineKeyboardMarkup
    ) -> None:
        try:
            await self.bot.edit_message_text(
                chat_id=chat_id,
                message_id=message_id,
                text=text,
                reply_markup=reply_markup,
                disable_web_page_preview=True,
            )
        except (TelegramBadRequest, TelegramForbiddenError):
            pass

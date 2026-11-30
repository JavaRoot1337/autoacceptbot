import time
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject


class AntifloodMiddleware(BaseMiddleware):
    def __init__(self, cooldown_sec: float = 0.35) -> None:
        self.cooldown_sec = cooldown_sec
        self._last_seen: dict[int, float] = {}

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = getattr(event, "from_user", None)
        if user is None:
            return await handler(event, data)

        now = time.monotonic()
        last = self._last_seen.get(user.id, 0.0)
        if now - last < self.cooldown_sec:
            if isinstance(event, CallbackQuery):
                await event.answer()
                return None
            if isinstance(event, Message):
                return None
        self._last_seen[user.id] = now
        return await handler(event, data)

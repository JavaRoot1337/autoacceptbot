from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.filters import BaseFilter
from aiogram.types import TelegramObject

from bot.database.repositories.admin import AdminRecord, AdminRepo


class IsAdminFilter(BaseFilter):
    def __init__(self, expected: bool = True) -> None:
        self.expected = expected

    async def __call__(self, event: TelegramObject, is_admin: bool = False) -> bool:
        return is_admin is self.expected


class AdminAuthMiddleware(BaseMiddleware):
    def __init__(self, owner_id: int, admin_repo: AdminRepo) -> None:
        self.owner_id = owner_id
        self.admin_repo = admin_repo

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = getattr(event, "from_user", None)
        is_owner = False
        admin_rec: AdminRecord | None = None

        if user is not None:
            is_owner = user.id == self.owner_id
            if not is_owner:
                admin_rec = await self.admin_repo.get_admin(user.id)

        data["is_owner"] = is_owner
        data["admin_record"] = admin_rec
        data["is_admin"] = is_owner or (admin_rec is not None)
        return await handler(event, data)


def has_perm(is_owner: bool, admin_record: AdminRecord | None, perm: str) -> bool:
    if is_owner:
        return True
    if admin_record is None:
        return False
    return perm in admin_record.permissions


def allowed_channel_ids(is_owner: bool, admin_record: AdminRecord | None) -> list[int] | None:
    if is_owner or admin_record is None:
        return None
    return admin_record.allowed_channels or None

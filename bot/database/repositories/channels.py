import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from bot.database.connection import Database
from bot.database.migrations import (
    DEFAULT_ANTIRAID,
    DEFAULT_CAPTCHA,
    DEFAULT_FILTERS,
    DEFAULT_WORK_HOURS,
)


@dataclass(slots=True)
class Channel:
    chat_id: int
    title: str
    username: str | None
    mode: str
    delay_min: int
    delay_max: int
    work_hours: dict[str, Any]
    timezone: str
    hourly_limit: int
    daily_limit: int
    captcha: dict[str, Any]
    filters: dict[str, Any]
    antiraid: dict[str, Any]
    op_channels: list[dict[str, Any]]
    op_enabled: bool
    op_bypass_on_error: bool
    ab_welcome_enabled: bool
    is_active: bool
    created_at: str


def _row_to_channel(row: Any) -> Channel:
    return Channel(
        chat_id=int(row["chat_id"]),
        title=str(row["title"]),
        username=row["username"],
        mode=str(row["mode"]),
        delay_min=int(row["delay_min"]),
        delay_max=int(row["delay_max"]),
        work_hours=json.loads(row["work_hours_json"]),
        timezone=str(row["timezone"]),
        hourly_limit=int(row["hourly_limit"]),
        daily_limit=int(row["daily_limit"]),
        captcha=json.loads(row["captcha_config_json"]),
        filters=json.loads(row["filters_config_json"]),
        antiraid=json.loads(row["antiraid_config_json"]),
        op_channels=json.loads(row["op_channels_json"]),
        op_enabled=bool(row["op_enabled"]),
        op_bypass_on_error=bool(row["op_bypass_on_error"]),
        ab_welcome_enabled=bool(row["ab_welcome_enabled"]),
        is_active=bool(row["is_active"]),
        created_at=str(row["created_at"]),
    )


class ChannelRepo:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def upsert(self, chat_id: int, title: str, username: str | None = None) -> tuple[Channel, bool]:
        existing = await self.get(chat_id)
        if existing is not None:
            await self.db.execute(
                "UPDATE channels SET title = ?, username = ?, is_active = 1 WHERE chat_id = ?;",
                (title, username, chat_id),
            )
            updated = await self.get(chat_id)
            assert updated is not None
            return updated, False

        now = datetime.now(UTC).isoformat()
        await self.db.execute(
            """
            INSERT INTO channels (
                chat_id, title, username, mode, delay_min, delay_max,
                work_hours_json, timezone, hourly_limit, daily_limit,
                captcha_config_json, filters_config_json, antiraid_config_json,
                op_channels_json, op_enabled, op_bypass_on_error,
                ab_welcome_enabled, is_active, created_at
            ) VALUES (?, ?, ?, 'hold', 0, 0, ?, 'UTC+3', 0, 0, ?, ?, ?, '[]', 0, 1, 0, 1, ?);
            """,
            (
                chat_id,
                title,
                username,
                DEFAULT_WORK_HOURS,
                DEFAULT_CAPTCHA,
                DEFAULT_FILTERS,
                DEFAULT_ANTIRAID,
                now,
            ),
        )
        created = await self.get(chat_id)
        assert created is not None
        return created, True

    async def get(self, chat_id: int) -> Channel | None:
        row = await self.db.fetchone("SELECT * FROM channels WHERE chat_id = ?;", (chat_id,))
        return _row_to_channel(row) if row is not None else None

    async def list_all(self, only_active: bool = True) -> list[Channel]:
        if only_active:
            rows = await self.db.fetchall(
                "SELECT * FROM channels WHERE is_active = 1 ORDER BY created_at ASC;"
            )
        else:
            rows = await self.db.fetchall("SELECT * FROM channels ORDER BY created_at ASC;")
        return [_row_to_channel(r) for r in rows]

    async def list_for_admin(self, allowed_ids: list[int] | None) -> list[Channel]:
        channels = await self.list_all(only_active=True)
        if allowed_ids is None or not allowed_ids:
            return channels
        allowed = set(allowed_ids)
        return [ch for ch in channels if ch.chat_id in allowed]

    async def set_active(self, chat_id: int, active: bool) -> None:
        await self.db.execute(
            "UPDATE channels SET is_active = ? WHERE chat_id = ?;",
            (1 if active else 0, chat_id),
        )

    async def set_mode(self, chat_id: int, mode: str) -> None:
        await self.db.execute("UPDATE channels SET mode = ? WHERE chat_id = ?;", (mode, chat_id))

    async def set_delay(self, chat_id: int, delay_min: int, delay_max: int) -> None:
        await self.db.execute(
            "UPDATE channels SET delay_min = ?, delay_max = ? WHERE chat_id = ?;",
            (delay_min, delay_max, chat_id),
        )

    async def set_limits(self, chat_id: int, hourly: int | None = None, daily: int | None = None) -> None:
        if hourly is not None:
            await self.db.execute(
                "UPDATE channels SET hourly_limit = ? WHERE chat_id = ?;", (hourly, chat_id)
            )
        if daily is not None:
            await self.db.execute(
                "UPDATE channels SET daily_limit = ? WHERE chat_id = ?;", (daily, chat_id)
            )

    async def set_work_hours(self, chat_id: int, work_hours: dict[str, Any], timezone: str | None = None) -> None:
        if timezone is not None:
            await self.db.execute(
                "UPDATE channels SET work_hours_json = ?, timezone = ? WHERE chat_id = ?;",
                (json.dumps(work_hours), timezone, chat_id),
            )
        else:
            await self.db.execute(
                "UPDATE channels SET work_hours_json = ? WHERE chat_id = ?;",
                (json.dumps(work_hours), chat_id),
            )

    async def set_captcha(self, chat_id: int, captcha: dict[str, Any]) -> None:
        await self.db.execute(
            "UPDATE channels SET captcha_config_json = ? WHERE chat_id = ?;",
            (json.dumps(captcha), chat_id),
        )

    async def set_filters(self, chat_id: int, filters: dict[str, Any]) -> None:
        await self.db.execute(
            "UPDATE channels SET filters_config_json = ? WHERE chat_id = ?;",
            (json.dumps(filters, ensure_ascii=False), chat_id),
        )

    async def set_antiraid(self, chat_id: int, antiraid: dict[str, Any]) -> None:
        await self.db.execute(
            "UPDATE channels SET antiraid_config_json = ? WHERE chat_id = ?;",
            (json.dumps(antiraid), chat_id),
        )

    async def set_op(
        self,
        chat_id: int,
        enabled: bool | None = None,
        channels: list[dict[str, Any]] | None = None,
        bypass_on_error: bool | None = None,
    ) -> None:
        if enabled is not None:
            await self.db.execute(
                "UPDATE channels SET op_enabled = ? WHERE chat_id = ?;",
                (1 if enabled else 0, chat_id),
            )
        if channels is not None:
            await self.db.execute(
                "UPDATE channels SET op_channels_json = ? WHERE chat_id = ?;",
                (json.dumps(channels, ensure_ascii=False), chat_id),
            )
        if bypass_on_error is not None:
            await self.db.execute(
                "UPDATE channels SET op_bypass_on_error = ? WHERE chat_id = ?;",
                (1 if bypass_on_error else 0, chat_id),
            )

    async def set_ab_welcome(self, chat_id: int, enabled: bool) -> None:
        await self.db.execute(
            "UPDATE channels SET ab_welcome_enabled = ? WHERE chat_id = ?;",
            (1 if enabled else 0, chat_id),
        )

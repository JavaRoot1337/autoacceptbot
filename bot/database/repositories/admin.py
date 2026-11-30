import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from bot.database.connection import Database

ALL_PERMS = ("stats", "broadcast", "requests", "channels")


@dataclass(slots=True)
class AdminRecord:
    user_id: int
    username: str | None
    first_name: str
    permissions: list[str]
    allowed_channels: list[int]
    added_by: int
    created_at: str


def _row_to_admin(row: Any) -> AdminRecord:
    return AdminRecord(
        user_id=int(row["user_id"]),
        username=row["username"],
        first_name=str(row["first_name"]),
        permissions=json.loads(row["permissions_json"]),
        allowed_channels=json.loads(row["allowed_channels_json"]),
        added_by=int(row["added_by"]),
        created_at=str(row["created_at"]),
    )


class AdminRepo:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def get_admin(self, user_id: int) -> AdminRecord | None:
        row = await self.db.fetchone("SELECT * FROM admins WHERE user_id = ?;", (user_id,))
        return _row_to_admin(row) if row is not None else None

    async def list_admins(self) -> list[AdminRecord]:
        rows = await self.db.fetchall("SELECT * FROM admins ORDER BY created_at ASC;")
        return [_row_to_admin(r) for r in rows]

    async def upsert_admin(
        self,
        user_id: int,
        added_by: int,
        username: str | None = None,
        first_name: str = "",
        permissions: list[str] | None = None,
        allowed_channels: list[int] | None = None,
    ) -> AdminRecord:
        now = datetime.now(UTC).isoformat()
        perms = json.dumps(permissions if permissions is not None else list(ALL_PERMS))
        chans = json.dumps(allowed_channels if allowed_channels is not None else [])
        await self.db.execute(
            """
            INSERT INTO admins (user_id, username, first_name, permissions_json, allowed_channels_json, added_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                username = COALESCE(excluded.username, admins.username),
                first_name = CASE WHEN excluded.first_name != '' THEN excluded.first_name ELSE admins.first_name END,
                permissions_json = excluded.permissions_json,
                allowed_channels_json = excluded.allowed_channels_json;
            """,
            (user_id, username, first_name, perms, chans, added_by, now),
        )
        adm = await self.get_admin(user_id)
        assert adm is not None
        return adm

    async def delete_admin(self, user_id: int) -> None:
        await self.db.execute("DELETE FROM admins WHERE user_id = ?;", (user_id,))

    async def get_setting(self, key: str, default: Any = None) -> Any:
        row = await self.db.fetchone("SELECT value_json FROM settings WHERE key = ?;", (key,))
        if row is None:
            return default
        return json.loads(row["value_json"])

    async def set_setting(self, key: str, value: Any) -> None:
        await self.db.execute(
            """
            INSERT INTO settings (key, value_json) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json;
            """,
            (key, json.dumps(value, ensure_ascii=False)),
        )

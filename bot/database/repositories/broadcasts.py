import json
from datetime import UTC, datetime
from typing import Any

from bot.database.connection import Database


class BroadcastRepo:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def create(
        self,
        admin_id: int,
        segment: dict[str, Any],
        content: dict[str, Any],
        total: int,
        delete_after_sec: int = 0,
        silent: bool = False,
    ) -> int:
        now = datetime.now(UTC).isoformat()
        cur = await self.db.execute(
            """
            INSERT INTO broadcasts (
                admin_id, segment_json, content_json, status,
                total, sent, failed, delete_after_sec, silent, started_at
            ) VALUES (?, ?, ?, 'running', ?, 0, 0, ?, ?, ?);
            """,
            (
                admin_id,
                json.dumps(segment, ensure_ascii=False),
                json.dumps(content, ensure_ascii=False),
                total,
                delete_after_sec,
                1 if silent else 0,
                now,
            ),
        )
        return int(cur.lastrowid)

    async def get(self, broadcast_id: int) -> dict[str, Any] | None:
        row = await self.db.fetchone("SELECT * FROM broadcasts WHERE id = ?;", (broadcast_id,))
        return dict(row) if row is not None else None

    async def set_status(self, broadcast_id: int, status: str, finished: bool = False) -> None:
        finished_at = datetime.now(UTC).isoformat() if finished else None
        await self.db.execute(
            "UPDATE broadcasts SET status = ?, finished_at = COALESCE(?, finished_at) WHERE id = ?;",
            (status, finished_at, broadcast_id),
        )

    async def update_progress(self, broadcast_id: int, sent: int, failed: int) -> None:
        await self.db.execute(
            "UPDATE broadcasts SET sent = ?, failed = ? WHERE id = ?;",
            (sent, failed, broadcast_id),
        )

    async def add_sent_message(
        self, broadcast_id: int, user_id: int, message_id: int, delete_at: str
    ) -> None:
        await self.db.execute(
            """
            INSERT INTO broadcast_messages (broadcast_id, user_id, message_id, delete_at)
            VALUES (?, ?, ?, ?);
            """,
            (broadcast_id, user_id, message_id, delete_at),
        )

    async def pop_due_deletes(self, now_iso: str, limit: int = 100) -> list[dict[str, Any]]:
        rows = await self.db.fetchall(
            "SELECT * FROM broadcast_messages WHERE delete_at <= ? ORDER BY id ASC LIMIT ?;",
            (now_iso, limit),
        )
        if not rows:
            return []
        ids = [int(r["id"]) for r in rows]
        placeholders = ",".join("?" for _ in ids)
        await self.db.execute(
            f"DELETE FROM broadcast_messages WHERE id IN ({placeholders});", tuple(ids)
        )
        return [dict(r) for r in rows]

from datetime import UTC, datetime
from typing import Any

from bot.database.connection import Database


class UserRepo:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def upsert(
        self,
        user_id: int,
        username: str | None,
        first_name: str,
        last_name: str = "",
        reachable: bool | None = None,
    ) -> None:
        now = datetime.now(UTC).isoformat()
        clean_uname = username.lstrip("@").lower() if username else None
        if reachable is None:
            await self.db.execute(
                """
                INSERT INTO users (user_id, username, first_name, last_name, is_reachable, first_seen_at, last_active_at)
                VALUES (?, ?, ?, ?, 1, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    username = excluded.username,
                    first_name = excluded.first_name,
                    last_name = excluded.last_name,
                    last_active_at = excluded.last_active_at;
                """,
                (user_id, clean_uname, first_name, last_name, now, now),
            )
        else:
            val = 1 if reachable else 0
            await self.db.execute(
                """
                INSERT INTO users (user_id, username, first_name, last_name, is_reachable, first_seen_at, last_active_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    username = excluded.username,
                    first_name = excluded.first_name,
                    last_name = excluded.last_name,
                    is_reachable = excluded.is_reachable,
                    last_active_at = excluded.last_active_at;
                """,
                (user_id, clean_uname, first_name, last_name, val, now, now),
            )

    async def get(self, user_id: int) -> dict[str, Any] | None:
        row = await self.db.fetchone("SELECT * FROM users WHERE user_id = ?;", (user_id,))
        return dict(row) if row is not None else None

    async def mark_reachable(self, user_id: int, reachable: bool) -> None:
        await self.db.execute(
            "UPDATE users SET is_reachable = ? WHERE user_id = ?;",
            (1 if reachable else 0, user_id),
        )

    async def count_totals(self) -> tuple[int, int]:
        row = await self.db.fetchone(
            "SELECT COUNT(*) AS total, COALESCE(SUM(CASE WHEN is_reachable = 1 THEN 1 ELSE 0 END), 0) AS reachable FROM users;"
        )
        assert row is not None
        return int(row["total"]), int(row["reachable"])

    async def count_new_since(self, since_iso: str, until_iso: str | None = None) -> int:
        if until_iso is None:
            row = await self.db.fetchone(
                "SELECT COUNT(*) AS cnt FROM users WHERE first_seen_at >= ?;",
                (since_iso,),
            )
        else:
            row = await self.db.fetchone(
                "SELECT COUNT(*) AS cnt FROM users WHERE first_seen_at >= ? AND first_seen_at < ?;",
                (since_iso, until_iso),
            )
        assert row is not None
        return int(row["cnt"])

    async def get_segment_user_ids(self, segment: dict[str, Any]) -> list[int]:
        kind = segment.get("kind", "all")
        chat_id = segment.get("chat_id")
        link_id = segment.get("link_id")

        if kind == "all":
            rows = await self.db.fetchall("SELECT user_id FROM users WHERE is_reachable = 1;")
        elif kind == "channel" and chat_id is not None:
            rows = await self.db.fetchall(
                """
                SELECT DISTINCT u.user_id
                FROM users u
                JOIN join_requests jr ON jr.user_id = u.user_id
                WHERE u.is_reachable = 1 AND jr.chat_id = ?;
                """,
                (int(chat_id),),
            )
        elif kind == "link" and link_id is not None:
            rows = await self.db.fetchall(
                """
                SELECT DISTINCT u.user_id
                FROM users u
                JOIN join_requests jr ON jr.user_id = u.user_id
                WHERE u.is_reachable = 1 AND jr.invite_link_id = ?;
                """,
                (int(link_id),),
            )
        elif kind == "subscribers":
            if chat_id is not None:
                rows = await self.db.fetchall(
                    """
                    SELECT DISTINCT u.user_id
                    FROM users u
                    JOIN channel_members cm ON cm.user_id = u.user_id
                    WHERE u.is_reachable = 1 AND cm.chat_id = ? AND cm.left_at IS NULL;
                    """,
                    (int(chat_id),),
                )
            else:
                rows = await self.db.fetchall(
                    """
                    SELECT DISTINCT u.user_id
                    FROM users u
                    JOIN channel_members cm ON cm.user_id = u.user_id
                    WHERE u.is_reachable = 1 AND cm.left_at IS NULL;
                    """
                )
        elif kind == "left":
            if chat_id is not None:
                rows = await self.db.fetchall(
                    """
                    SELECT DISTINCT u.user_id
                    FROM users u
                    JOIN channel_members cm ON cm.user_id = u.user_id
                    WHERE u.is_reachable = 1
                      AND cm.chat_id = ?
                      AND cm.left_at IS NOT NULL
                      AND NOT EXISTS (
                          SELECT 1 FROM channel_members cm2
                          WHERE cm2.chat_id = cm.chat_id
                            AND cm2.user_id = cm.user_id
                            AND cm2.left_at IS NULL
                      );
                    """,
                    (int(chat_id),),
                )
            else:
                rows = await self.db.fetchall(
                    """
                    SELECT DISTINCT u.user_id
                    FROM users u
                    JOIN channel_members cm ON cm.user_id = u.user_id
                    WHERE u.is_reachable = 1
                      AND cm.left_at IS NOT NULL
                      AND NOT EXISTS (
                          SELECT 1 FROM channel_members cm2
                          WHERE cm2.user_id = cm.user_id
                            AND cm2.left_at IS NULL
                      );
                    """
                )
        else:
            rows = []

        return [int(r["user_id"]) for r in rows]

    async def export_all(self, chat_id: int | None = None) -> list[dict[str, Any]]:
        if chat_id is None:
            rows = await self.db.fetchall(
                "SELECT user_id, username, first_name, last_name, is_reachable, first_seen_at, last_active_at "
                "FROM users ORDER BY first_seen_at DESC;"
            )
        else:
            rows = await self.db.fetchall(
                """
                SELECT DISTINCT u.user_id, u.username, u.first_name, u.last_name,
                       u.is_reachable, u.first_seen_at, u.last_active_at
                FROM users u
                JOIN join_requests jr ON jr.user_id = u.user_id
                WHERE jr.chat_id = ?
                ORDER BY u.first_seen_at DESC;
                """,
                (chat_id,),
            )
        return [dict(r) for r in rows]

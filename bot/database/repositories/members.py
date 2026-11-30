from datetime import UTC, datetime

from bot.database.connection import Database


class MemberRepo:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def record_join(self, chat_id: int, user_id: int, invite_link_id: int | None = None) -> None:
        now = datetime.now(UTC).isoformat()
        existing = await self.db.fetchone(
            "SELECT id FROM channel_members WHERE chat_id = ? AND user_id = ? AND left_at IS NULL LIMIT 1;",
            (chat_id, user_id),
        )
        if existing is not None:
            return

        # Recover invite_link_id from last approved join request if Telegram didn't pass it
        if invite_link_id is None:
            row = await self.db.fetchone(
                """
                SELECT invite_link_id FROM join_requests
                WHERE chat_id = ? AND user_id = ? AND status = 'approved'
                ORDER BY id DESC LIMIT 1;
                """,
                (chat_id, user_id),
            )
            if row is not None and row["invite_link_id"] is not None:
                invite_link_id = int(row["invite_link_id"])

        await self.db.execute(
            """
            INSERT INTO channel_members (chat_id, user_id, invite_link_id, joined_at, left_at)
            VALUES (?, ?, ?, ?, NULL);
            """,
            (chat_id, user_id, invite_link_id, now),
        )

    async def record_leave(self, chat_id: int, user_id: int) -> None:
        now = datetime.now(UTC).isoformat()
        row = await self.db.fetchone(
            """
            SELECT id FROM channel_members
            WHERE chat_id = ? AND user_id = ? AND left_at IS NULL
            ORDER BY id DESC LIMIT 1;
            """,
            (chat_id, user_id),
        )
        if row is not None:
            await self.db.execute(
                "UPDATE channel_members SET left_at = ? WHERE id = ?;",
                (now, int(row["id"])),
            )
        else:
            await self.db.execute(
                """
                INSERT INTO channel_members (chat_id, user_id, invite_link_id, joined_at, left_at)
                VALUES (?, ?, NULL, ?, ?);
                """,
                (chat_id, user_id, now, now),
            )

    async def count_joins_since(self, chat_id: int, user_id: int, since_iso: str) -> int:
        row = await self.db.fetchone(
            """
            SELECT COUNT(*) AS cnt FROM channel_members
            WHERE chat_id = ? AND user_id = ? AND joined_at >= ?;
            """,
            (chat_id, user_id, since_iso),
        )
        assert row is not None
        return int(row["cnt"])

    async def count_left_since(
        self,
        since_iso: str | None,
        until_iso: str | None = None,
        chat_id: int | None = None,
    ) -> int:
        clauses = ["left_at IS NOT NULL"]
        params: list[object] = []
        if since_iso is not None:
            clauses.append("left_at >= ?")
            params.append(since_iso)
        if until_iso is not None:
            clauses.append("left_at < ?")
            params.append(until_iso)
        if chat_id is not None:
            clauses.append("chat_id = ?")
            params.append(chat_id)
        where = " AND ".join(clauses)
        row = await self.db.fetchone(
            f"SELECT COUNT(*) AS cnt FROM channel_members WHERE {where};",
            tuple(params),
        )
        assert row is not None
        return int(row["cnt"])

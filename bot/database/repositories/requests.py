import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from bot.database.connection import Database


@dataclass(slots=True)
class JoinRequestRecord:
    id: int
    chat_id: int
    user_id: int
    invite_link_id: int | None
    status: str
    approve_at: str | None
    captcha_data: dict[str, Any] | None
    reminded: bool
    created_at: str
    resolved_at: str | None


def _row_to_jr(row: Any) -> JoinRequestRecord:
    raw_cd = row["captcha_data_json"]
    return JoinRequestRecord(
        id=int(row["id"]),
        chat_id=int(row["chat_id"]),
        user_id=int(row["user_id"]),
        invite_link_id=int(row["invite_link_id"]) if row["invite_link_id"] is not None else None,
        status=str(row["status"]),
        approve_at=row["approve_at"],
        captcha_data=json.loads(raw_cd) if raw_cd else None,
        reminded=bool(row["reminded"]),
        created_at=str(row["created_at"]),
        resolved_at=row["resolved_at"],
    )


ACTIVE_STATUSES = ("pending", "captcha", "op", "queued")


class RequestRepo:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def create(
        self,
        chat_id: int,
        user_id: int,
        invite_link_id: int | None,
        status: str,
        approve_at: str | None = None,
        captcha_data: dict[str, Any] | None = None,
    ) -> JoinRequestRecord:
        now = datetime.now(UTC).isoformat()
        # Close any superseded open requests for the same (chat_id, user_id)
        await self.db.execute(
            """
            UPDATE join_requests
            SET status = 'expired', resolved_at = ?
            WHERE chat_id = ? AND user_id = ? AND status IN ('pending', 'captcha', 'op', 'queued');
            """,
            (now, chat_id, user_id),
        )
        cur = await self.db.execute(
            """
            INSERT INTO join_requests (
                chat_id, user_id, invite_link_id, status, approve_at, captcha_data_json, reminded, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, 0, ?);
            """,
            (
                chat_id,
                user_id,
                invite_link_id,
                status,
                approve_at,
                json.dumps(captcha_data) if captcha_data is not None else None,
                now,
            ),
        )
        rec = await self.get(int(cur.lastrowid))
        assert rec is not None
        return rec

    async def get(self, request_id: int) -> JoinRequestRecord | None:
        row = await self.db.fetchone("SELECT * FROM join_requests WHERE id = ?;", (request_id,))
        return _row_to_jr(row) if row is not None else None

    async def get_active_for_user_chat(self, chat_id: int, user_id: int) -> JoinRequestRecord | None:
        row = await self.db.fetchone(
            """
            SELECT * FROM join_requests
            WHERE chat_id = ? AND user_id = ? AND status IN ('pending', 'captcha', 'op', 'queued')
            ORDER BY id DESC LIMIT 1;
            """,
            (chat_id, user_id),
        )
        return _row_to_jr(row) if row is not None else None

    async def get_latest_pending_check_for_user(self, user_id: int) -> JoinRequestRecord | None:
        row = await self.db.fetchone(
            """
            SELECT * FROM join_requests
            WHERE user_id = ? AND status IN ('captcha', 'op')
            ORDER BY id DESC LIMIT 1;
            """,
            (user_id,),
        )
        return _row_to_jr(row) if row is not None else None

    async def update_status(
        self,
        request_id: int,
        status: str,
        approve_at: str | None = None,
        captcha_data: dict[str, Any] | None = None,
        resolved: bool = False,
    ) -> None:
        resolved_at = datetime.now(UTC).isoformat() if resolved else None
        if captcha_data is not None:
            await self.db.execute(
                """
                UPDATE join_requests
                SET status = ?, approve_at = ?, captcha_data_json = ?, resolved_at = COALESCE(?, resolved_at)
                WHERE id = ?;
                """,
                (status, approve_at, json.dumps(captcha_data), resolved_at, request_id),
            )
        else:
            await self.db.execute(
                """
                UPDATE join_requests
                SET status = ?, approve_at = ?, resolved_at = COALESCE(?, resolved_at)
                WHERE id = ?;
                """,
                (status, approve_at, resolved_at, request_id),
            )

    async def mark_reminded(self, request_id: int) -> None:
        await self.db.execute("UPDATE join_requests SET reminded = 1 WHERE id = ?;", (request_id,))

    async def list_due_queued(self, now_iso: str, limit: int = 200) -> list[JoinRequestRecord]:
        rows = await self.db.fetchall(
            """
            SELECT * FROM join_requests
            WHERE status = 'queued' AND (approve_at IS NULL OR approve_at <= ?)
            ORDER BY id ASC LIMIT ?;
            """,
            (now_iso, limit),
        )
        return [_row_to_jr(r) for r in rows]

    async def list_active_captchas(self) -> list[JoinRequestRecord]:
        rows = await self.db.fetchall(
            "SELECT * FROM join_requests WHERE status = 'captcha' ORDER BY id ASC;"
        )
        return [_row_to_jr(r) for r in rows]

    async def list_hold(self, chat_id: int, limit: int | None = None) -> list[JoinRequestRecord]:
        if limit is not None:
            rows = await self.db.fetchall(
                """
                SELECT * FROM join_requests
                WHERE chat_id = ? AND status = 'pending'
                ORDER BY id ASC LIMIT ?;
                """,
                (chat_id, limit),
            )
        else:
            rows = await self.db.fetchall(
                """
                SELECT * FROM join_requests
                WHERE chat_id = ? AND status = 'pending'
                ORDER BY id ASC;
                """,
                (chat_id,),
            )
        return [_row_to_jr(r) for r in rows]

    async def count_hold(self, chat_id: int | None = None) -> int:
        if chat_id is None:
            row = await self.db.fetchone(
                "SELECT COUNT(*) AS cnt FROM join_requests WHERE status = 'pending';"
            )
        else:
            row = await self.db.fetchone(
                "SELECT COUNT(*) AS cnt FROM join_requests WHERE chat_id = ? AND status = 'pending';",
                (chat_id,),
            )
        assert row is not None
        return int(row["cnt"])

    async def oldest_hold(self, chat_id: int) -> JoinRequestRecord | None:
        row = await self.db.fetchone(
            """
            SELECT * FROM join_requests
            WHERE chat_id = ? AND status = 'pending'
            ORDER BY id ASC LIMIT 1;
            """,
            (chat_id,),
        )
        return _row_to_jr(row) if row is not None else None

    async def count_approved_since(self, chat_id: int, since_iso: str) -> int:
        row = await self.db.fetchone(
            """
            SELECT COUNT(*) AS cnt FROM join_requests
            WHERE chat_id = ? AND status = 'approved' AND resolved_at >= ?;
            """,
            (chat_id, since_iso),
        )
        assert row is not None
        return int(row["cnt"])

    async def count_stats(
        self,
        since_iso: str | None,
        until_iso: str | None = None,
        chat_id: int | None = None,
    ) -> dict[str, int]:
        clauses: list[str] = []
        params: list[Any] = []
        if since_iso is not None:
            clauses.append("created_at >= ?")
            params.append(since_iso)
        if until_iso is not None:
            clauses.append("created_at < ?")
            params.append(until_iso)
        if chat_id is not None:
            clauses.append("chat_id = ?")
            params.append(chat_id)

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        row = await self.db.fetchone(
            f"""
            SELECT
                COUNT(*) AS total,
                COALESCE(SUM(CASE WHEN status = 'approved' THEN 1 ELSE 0 END), 0) AS approved,
                COALESCE(SUM(CASE WHEN status IN ('declined', 'expired') THEN 1 ELSE 0 END), 0) AS declined,
                COALESCE(SUM(CASE WHEN status IN ('pending', 'captcha', 'op', 'queued') THEN 1 ELSE 0 END), 0) AS buffered
            FROM join_requests
            {where};
            """,
            tuple(params),
        )
        assert row is not None
        return {
            "total": int(row["total"]),
            "approved": int(row["approved"]),
            "declined": int(row["declined"]),
            "buffered": int(row["buffered"]),
        }

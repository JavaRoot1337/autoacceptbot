from datetime import UTC, datetime
from typing import Any

from bot.database.connection import Database


def _parse_entry(raw: str) -> tuple[int | None, str | None]:
    token = raw.strip()
    if not token:
        return None, None
    if token.lstrip("-").isdigit():
        return int(token), None
    return None, token.lstrip("@").lower()


class ListRepo:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def _check(self, table: str, chat_id: int, user_id: int, username: str | None) -> bool:
        clean_uname = username.lstrip("@").lower() if username else None
        if clean_uname:
            row = await self.db.fetchone(
                f"""
                SELECT 1 FROM {table}
                WHERE (chat_id IS NULL OR chat_id = ?)
                  AND (user_id = ? OR LOWER(username) = ?)
                LIMIT 1;
                """,
                (chat_id, user_id, clean_uname),
            )
        else:
            row = await self.db.fetchone(
                f"""
                SELECT 1 FROM {table}
                WHERE (chat_id IS NULL OR chat_id = ?) AND user_id = ?
                LIMIT 1;
                """,
                (chat_id, user_id),
            )
        return row is not None

    async def is_blacklisted(self, chat_id: int, user_id: int, username: str | None) -> bool:
        return await self._check("blacklist", chat_id, user_id, username)

    async def is_whitelisted(self, chat_id: int, user_id: int, username: str | None) -> bool:
        return await self._check("whitelist", chat_id, user_id, username)

    async def add(
        self,
        table: str,
        raw_target: str,
        chat_id: int | None = None,
        reason: str = "",
    ) -> bool:
        uid, uname = _parse_entry(raw_target)
        if uid is None and uname is None:
            return False
        now = datetime.now(UTC).isoformat()
        await self.db.execute(
            f"INSERT INTO {table} (chat_id, user_id, username, reason, created_at) VALUES (?, ?, ?, ?, ?);",
            (chat_id, uid, uname, reason, now),
        )
        return True

    async def bulk_add_blacklist(self, lines: list[str], chat_id: int | None = None) -> int:
        now = datetime.now(UTC).isoformat()
        rows: list[tuple[Any, ...]] = []
        for line in lines:
            uid, uname = _parse_entry(line)
            if uid is not None or uname is not None:
                rows.append((chat_id, uid, uname, "import", now))
        if not rows:
            return 0
        await self.db.executemany(
            "INSERT INTO blacklist (chat_id, user_id, username, reason, created_at) VALUES (?, ?, ?, ?, ?);",
            rows,
        )
        return len(rows)

    async def remove_by_target(self, table: str, raw_target: str, chat_id: int | None = None) -> int:
        uid, uname = _parse_entry(raw_target)
        if uid is not None:
            if chat_id is None:
                cur = await self.db.execute(f"DELETE FROM {table} WHERE user_id = ?;", (uid,))
            else:
                cur = await self.db.execute(
                    f"DELETE FROM {table} WHERE user_id = ? AND chat_id = ?;", (uid, chat_id)
                )
            return cur.rowcount
        if uname is not None:
            if chat_id is None:
                cur = await self.db.execute(
                    f"DELETE FROM {table} WHERE LOWER(username) = ?;", (uname,)
                )
            else:
                cur = await self.db.execute(
                    f"DELETE FROM {table} WHERE LOWER(username) = ? AND chat_id = ?;",
                    (uname, chat_id),
                )
            return cur.rowcount
        return 0

    async def count(self, table: str, chat_id: int | None = None) -> int:
        if chat_id is None:
            row = await self.db.fetchone(f"SELECT COUNT(*) AS cnt FROM {table};")
        else:
            row = await self.db.fetchone(
                f"SELECT COUNT(*) AS cnt FROM {table} WHERE chat_id IS NULL OR chat_id = ?;",
                (chat_id,),
            )
        assert row is not None
        return int(row["cnt"])

    async def list_recent(self, table: str, limit: int = 20) -> list[dict[str, Any]]:
        rows = await self.db.fetchall(
            f"SELECT * FROM {table} ORDER BY id DESC LIMIT ?;",
            (limit,),
        )
        return [dict(r) for r in rows]

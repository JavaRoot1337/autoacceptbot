import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from bot.database.connection import Database


@dataclass(slots=True)
class InviteLinkRecord:
    id: int
    chat_id: int
    invite_url: str
    name: str
    budget: float
    currency: str
    override_config: dict[str, Any]
    max_approvals: int
    approvals_count: int
    is_revoked: bool
    expire_date: int | None
    created_at: str


def _row_to_link(row: Any) -> InviteLinkRecord:
    return InviteLinkRecord(
        id=int(row["id"]),
        chat_id=int(row["chat_id"]),
        invite_url=str(row["invite_url"]),
        name=str(row["name"]),
        budget=float(row["budget"]),
        currency=str(row["currency"]),
        override_config=json.loads(row["override_config_json"]),
        max_approvals=int(row["max_approvals"]),
        approvals_count=int(row["approvals_count"]),
        is_revoked=bool(row["is_revoked"]),
        expire_date=int(row["expire_date"]) if row["expire_date"] is not None else None,
        created_at=str(row["created_at"]),
    )


class LinkRepo:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def upsert(
        self,
        chat_id: int,
        invite_url: str,
        name: str = "",
        max_approvals: int = 0,
        expire_date: int | None = None,
    ) -> InviteLinkRecord:
        existing = await self.get_by_url(invite_url)
        if existing is not None:
            return existing

        now = datetime.now(UTC).isoformat()
        clean_name = name.strip() or invite_url.rsplit("/", 1)[-1]
        cur = await self.db.execute(
            """
            INSERT INTO invite_links (
                chat_id, invite_url, name, budget, currency,
                override_config_json, max_approvals, approvals_count, is_revoked, expire_date, created_at
            ) VALUES (?, ?, ?, 0.0, 'RUB', '{}', ?, 0, 0, ?, ?);
            """,
            (chat_id, invite_url, clean_name, max_approvals, expire_date, now),
        )
        link = await self.get(int(cur.lastrowid))
        assert link is not None
        return link

    async def get(self, link_id: int) -> InviteLinkRecord | None:
        row = await self.db.fetchone("SELECT * FROM invite_links WHERE id = ?;", (link_id,))
        return _row_to_link(row) if row is not None else None

    async def get_by_url(self, invite_url: str) -> InviteLinkRecord | None:
        row = await self.db.fetchone("SELECT * FROM invite_links WHERE invite_url = ?;", (invite_url,))
        return _row_to_link(row) if row is not None else None

    async def list_by_channel(self, chat_id: int) -> list[InviteLinkRecord]:
        rows = await self.db.fetchall(
            "SELECT * FROM invite_links WHERE chat_id = ? ORDER BY id DESC;",
            (chat_id,),
        )
        return [_row_to_link(r) for r in rows]

    async def set_budget(self, link_id: int, budget: float, currency: str = "RUB") -> None:
        await self.db.execute(
            "UPDATE invite_links SET budget = ?, currency = ? WHERE id = ?;",
            (budget, currency, link_id),
        )

    async def set_override(self, link_id: int, override_config: dict[str, Any]) -> None:
        await self.db.execute(
            "UPDATE invite_links SET override_config_json = ? WHERE id = ?;",
            (json.dumps(override_config, ensure_ascii=False), link_id),
        )

    async def set_max_approvals(self, link_id: int, max_approvals: int) -> None:
        await self.db.execute(
            "UPDATE invite_links SET max_approvals = ? WHERE id = ?;",
            (max_approvals, link_id),
        )

    async def increment_approvals(self, link_id: int) -> InviteLinkRecord | None:
        await self.db.execute(
            "UPDATE invite_links SET approvals_count = approvals_count + 1 WHERE id = ?;",
            (link_id,),
        )
        return await self.get(link_id)

    async def mark_revoked(self, link_id: int) -> None:
        await self.db.execute("UPDATE invite_links SET is_revoked = 1 WHERE id = ?;", (link_id,))

    async def get_stats(self, chat_id: int | None = None) -> list[dict[str, Any]]:
        if chat_id is None:
            links = await self.db.fetchall("SELECT * FROM invite_links ORDER BY id DESC;")
        else:
            links = await self.db.fetchall(
                "SELECT * FROM invite_links WHERE chat_id = ? ORDER BY id DESC;",
                (chat_id,),
            )

        result: list[dict[str, Any]] = []
        for row in links:
            lid = int(row["id"])
            req_row = await self.db.fetchone(
                """
                SELECT
                    COUNT(*) AS requests,
                    COALESCE(SUM(CASE WHEN status = 'approved' THEN 1 ELSE 0 END), 0) AS approved,
                    COALESCE(SUM(CASE WHEN status IN ('declined', 'expired') THEN 1 ELSE 0 END), 0) AS declined
                FROM join_requests WHERE invite_link_id = ?;
                """,
                (lid,),
            )
            mem_row = await self.db.fetchone(
                """
                SELECT
                    COALESCE(SUM(CASE WHEN left_at IS NULL THEN 1 ELSE 0 END), 0) AS alive,
                    COALESCE(SUM(CASE WHEN left_at IS NOT NULL THEN 1 ELSE 0 END), 0) AS left_cnt
                FROM channel_members WHERE invite_link_id = ?;
                """,
                (lid,),
            )
            assert req_row is not None and mem_row is not None
            approved = int(req_row["approved"])
            alive = int(mem_row["alive"])
            requests = int(req_row["requests"])
            retention = round((alive / approved) * 100, 1) if approved > 0 else 0.0
            budget = float(row["budget"])
            cpa_request = round(budget / requests, 2) if budget > 0 and requests > 0 else 0.0
            cpa_alive = round(budget / alive, 2) if budget > 0 and alive > 0 else 0.0

            result.append(
                {
                    "id": lid,
                    "chat_id": int(row["chat_id"]),
                    "name": str(row["name"]),
                    "invite_url": str(row["invite_url"]),
                    "budget": budget,
                    "currency": str(row["currency"]),
                    "requests": requests,
                    "approved": approved,
                    "declined": int(req_row["declined"]),
                    "alive": alive,
                    "left": int(mem_row["left_cnt"]),
                    "retention_pct": retention,
                    "cpa_request": cpa_request,
                    "cpa_alive": cpa_alive,
                    "max_approvals": int(row["max_approvals"]),
                    "is_revoked": bool(row["is_revoked"]),
                    "override_config": json.loads(row["override_config_json"]),
                }
            )
        return result

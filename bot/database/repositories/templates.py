import json
from dataclasses import dataclass
from typing import Any

from bot.database.connection import Database


@dataclass(slots=True)
class TemplateRecord:
    id: int
    chat_id: int
    invite_link_id: int | None
    variant: str
    step_order: int
    delay_sec: int
    content_type: str
    file_id: str | None
    text: str
    buttons: list[list[dict[str, str]]]
    is_active: bool
    ab_sent_count: int


def _row_to_tpl(row: Any) -> TemplateRecord:
    return TemplateRecord(
        id=int(row["id"]),
        chat_id=int(row["chat_id"]),
        invite_link_id=int(row["invite_link_id"]) if row["invite_link_id"] is not None else None,
        variant=str(row["variant"]),
        step_order=int(row["step_order"]),
        delay_sec=int(row["delay_sec"]),
        content_type=str(row["content_type"]),
        file_id=row["file_id"],
        text=str(row["text"]),
        buttons=json.loads(row["buttons_json"]),
        is_active=bool(row["is_active"]),
        ab_sent_count=int(row["ab_sent_count"]),
    )


class TemplateRepo:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def get(self, template_id: int) -> TemplateRecord | None:
        row = await self.db.fetchone("SELECT * FROM welcome_templates WHERE id = ?;", (template_id,))
        return _row_to_tpl(row) if row is not None else None

    async def get_slot(
        self,
        chat_id: int,
        step_order: int = 0,
        variant: str = "A",
        invite_link_id: int | None = None,
    ) -> TemplateRecord | None:
        if invite_link_id is None:
            row = await self.db.fetchone(
                """
                SELECT * FROM welcome_templates
                WHERE chat_id = ? AND invite_link_id IS NULL AND step_order = ? AND variant = ?
                LIMIT 1;
                """,
                (chat_id, step_order, variant),
            )
        else:
            row = await self.db.fetchone(
                """
                SELECT * FROM welcome_templates
                WHERE chat_id = ? AND invite_link_id = ? AND step_order = ? AND variant = ?
                LIMIT 1;
                """,
                (chat_id, invite_link_id, step_order, variant),
            )
        return _row_to_tpl(row) if row is not None else None

    async def upsert_slot(
        self,
        chat_id: int,
        content_type: str,
        text: str,
        file_id: str | None = None,
        buttons: list[list[dict[str, str]]] | None = None,
        step_order: int = 0,
        variant: str = "A",
        delay_sec: int = 0,
        invite_link_id: int | None = None,
        is_active: bool = True,
    ) -> TemplateRecord:
        existing = await self.get_slot(chat_id, step_order, variant, invite_link_id)
        btns_json = json.dumps(buttons or [], ensure_ascii=False)
        if existing is not None:
            await self.db.execute(
                """
                UPDATE welcome_templates
                SET content_type = ?, file_id = ?, text = ?, buttons_json = ?, delay_sec = ?, is_active = ?
                WHERE id = ?;
                """,
                (content_type, file_id, text, btns_json, delay_sec, 1 if is_active else 0, existing.id),
            )
            tpl = await self.get(existing.id)
            assert tpl is not None
            return tpl

        cur = await self.db.execute(
            """
            INSERT INTO welcome_templates (
                chat_id, invite_link_id, variant, step_order, delay_sec,
                content_type, file_id, text, buttons_json, is_active, ab_sent_count
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0);
            """,
            (
                chat_id,
                invite_link_id,
                variant,
                step_order,
                delay_sec,
                content_type,
                file_id,
                text,
                btns_json,
                1 if is_active else 0,
            ),
        )
        tpl = await self.get(int(cur.lastrowid))
        assert tpl is not None
        return tpl

    async def update_buttons(self, template_id: int, buttons: list[list[dict[str, str]]]) -> None:
        await self.db.execute(
            "UPDATE welcome_templates SET buttons_json = ? WHERE id = ?;",
            (json.dumps(buttons, ensure_ascii=False), template_id),
        )

    async def set_active(self, template_id: int, active: bool) -> None:
        await self.db.execute(
            "UPDATE welcome_templates SET is_active = ? WHERE id = ?;",
            (1 if active else 0, template_id),
        )

    async def delete(self, template_id: int) -> None:
        await self.db.execute("DELETE FROM welcome_templates WHERE id = ?;", (template_id,))

    async def list_funnel_steps(self, chat_id: int) -> list[TemplateRecord]:
        rows = await self.db.fetchall(
            """
            SELECT * FROM welcome_templates
            WHERE chat_id = ? AND invite_link_id IS NULL AND step_order >= 1
            ORDER BY step_order ASC;
            """,
            (chat_id,),
        )
        return [_row_to_tpl(r) for r in rows]

    async def increment_ab_count(self, template_id: int) -> None:
        await self.db.execute(
            "UPDATE welcome_templates SET ab_sent_count = ab_sent_count + 1 WHERE id = ?;",
            (template_id,),
        )

    async def enqueue_scheduled(self, user_id: int, chat_id: int, template_id: int, send_at: str) -> None:
        await self.db.execute(
            """
            INSERT INTO scheduled_messages (user_id, chat_id, template_id, send_at, status)
            VALUES (?, ?, ?, ?, 'pending');
            """,
            (user_id, chat_id, template_id, send_at),
        )

    async def list_due_scheduled(self, now_iso: str, limit: int = 100) -> list[dict[str, Any]]:
        rows = await self.db.fetchall(
            """
            SELECT * FROM scheduled_messages
            WHERE status = 'pending' AND send_at <= ?
            ORDER BY id ASC LIMIT ?;
            """,
            (now_iso, limit),
        )
        return [dict(r) for r in rows]

    async def set_scheduled_status(self, msg_id: int, status: str) -> None:
        await self.db.execute(
            "UPDATE scheduled_messages SET status = ? WHERE id = ?;",
            (status, msg_id),
        )

    async def cancel_funnel_for_user(self, chat_id: int, user_id: int) -> None:
        await self.db.execute(
            """
            UPDATE scheduled_messages SET status = 'cancelled'
            WHERE chat_id = ? AND user_id = ? AND status = 'pending';
            """,
            (chat_id, user_id),
        )

    async def cancel_all_for_user(self, user_id: int) -> None:
        await self.db.execute(
            "UPDATE scheduled_messages SET status = 'cancelled' WHERE user_id = ? AND status = 'pending';",
            (user_id,),
        )

    async def add_service_message(self, chat_id: int, message_id: int, delete_at: str) -> None:
        await self.db.execute(
            "INSERT INTO service_messages (chat_id, message_id, delete_at) VALUES (?, ?, ?);",
            (chat_id, message_id, delete_at),
        )

    async def pop_due_service_messages(self, now_iso: str, limit: int = 100) -> list[dict[str, Any]]:
        rows = await self.db.fetchall(
            "SELECT * FROM service_messages WHERE delete_at <= ? ORDER BY id ASC LIMIT ?;",
            (now_iso, limit),
        )
        if not rows:
            return []
        ids = [int(r["id"]) for r in rows]
        placeholders = ",".join("?" for _ in ids)
        await self.db.execute(f"DELETE FROM service_messages WHERE id IN ({placeholders});", tuple(ids))
        return [dict(r) for r in rows]

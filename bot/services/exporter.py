import csv
import io
import json
from typing import Any


def build_users_csv(rows: list[dict[str, Any]]) -> bytes:
    buf = io.StringIO()
    buf.write("\ufeff")
    writer = csv.DictWriter(
        buf,
        fieldnames=[
            "user_id",
            "username",
            "first_name",
            "last_name",
            "is_reachable",
            "first_seen_at",
            "last_active_at",
        ],
    )
    writer.writeheader()
    for r in rows:
        writer.writerow(r)
    return buf.getvalue().encode("utf-8")


def build_links_csv(rows: list[dict[str, Any]]) -> bytes:
    buf = io.StringIO()
    buf.write("\ufeff")
    writer = csv.DictWriter(
        buf,
        fieldnames=[
            "id",
            "chat_id",
            "name",
            "invite_url",
            "requests",
            "approved",
            "declined",
            "alive",
            "left",
            "retention_pct",
            "budget",
            "currency",
            "cpa_request",
            "cpa_alive",
            "max_approvals",
            "is_revoked",
        ],
        extrasaction="ignore",
    )
    writer.writeheader()
    for r in rows:
        writer.writerow(r)
    return buf.getvalue().encode("utf-8")


def build_stats_json(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")

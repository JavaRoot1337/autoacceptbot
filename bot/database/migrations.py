import json
from datetime import UTC, datetime

from bot.database.connection import Database

DEFAULT_CAPTCHA = json.dumps(
    {
        "enabled": False,
        "type": "button",  # button | random | math
        "timeout_sec": 600,
        "timeout_action": "decline",  # decline | remind_decline
        "auto_delete_sec": 5,
    }
)

DEFAULT_FILTERS = json.dumps(
    {
        "require_username": False,
        "stop_words": [],
        "regex_patterns": [],
        "block_foreign_scripts": False,
        "action": "decline",  # decline | hold
        "cooldown_max": 0,  # 0 = disabled; >0 max rejoins per 24h
        "cooldown_action": "decline",  # decline | hold
    }
)

DEFAULT_ANTIRAID = json.dumps(
    {
        "enabled": True,
        "threshold": 50,
        "window_sec": 60,
        "action": "hold",  # hold | captcha
    }
)

DEFAULT_WORK_HOURS = json.dumps(
    {
        "enabled": False,
        "start": "09:00",
        "end": "23:00",
    }
)

MIGRATION_1 = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS channels (
    chat_id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    username TEXT,
    mode TEXT NOT NULL DEFAULT 'hold',
    delay_min INTEGER NOT NULL DEFAULT 0,
    delay_max INTEGER NOT NULL DEFAULT 0,
    work_hours_json TEXT NOT NULL DEFAULT '{"enabled":false,"start":"09:00","end":"23:00"}',
    timezone TEXT NOT NULL DEFAULT 'UTC+3',
    hourly_limit INTEGER NOT NULL DEFAULT 0,
    daily_limit INTEGER NOT NULL DEFAULT 0,
    captcha_config_json TEXT NOT NULL,
    filters_config_json TEXT NOT NULL,
    antiraid_config_json TEXT NOT NULL,
    op_channels_json TEXT NOT NULL DEFAULT '[]',
    op_enabled INTEGER NOT NULL DEFAULT 0,
    op_bypass_on_error INTEGER NOT NULL DEFAULT 1,
    ab_welcome_enabled INTEGER NOT NULL DEFAULT 0,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    first_name TEXT NOT NULL DEFAULT '',
    last_name TEXT NOT NULL DEFAULT '',
    is_reachable INTEGER NOT NULL DEFAULT 1,
    first_seen_at TEXT NOT NULL,
    last_active_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS invite_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL REFERENCES channels(chat_id) ON DELETE CASCADE,
    invite_url TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    budget REAL NOT NULL DEFAULT 0.0,
    currency TEXT NOT NULL DEFAULT 'RUB',
    override_config_json TEXT NOT NULL DEFAULT '{}',
    max_approvals INTEGER NOT NULL DEFAULT 0,
    approvals_count INTEGER NOT NULL DEFAULT 0,
    is_revoked INTEGER NOT NULL DEFAULT 0,
    expire_date INTEGER,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS join_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL REFERENCES channels(chat_id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL,
    invite_link_id INTEGER REFERENCES invite_links(id) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    approve_at TEXT,
    captcha_data_json TEXT,
    reminded INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    resolved_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_jr_chat_status ON join_requests(chat_id, status);
CREATE INDEX IF NOT EXISTS idx_jr_user_status ON join_requests(user_id, status);
CREATE INDEX IF NOT EXISTS idx_jr_approve_at ON join_requests(status, approve_at);
CREATE INDEX IF NOT EXISTS idx_jr_created_at ON join_requests(created_at);

CREATE TABLE IF NOT EXISTS channel_members (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL REFERENCES channels(chat_id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL,
    invite_link_id INTEGER REFERENCES invite_links(id) ON DELETE SET NULL,
    joined_at TEXT NOT NULL,
    left_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_cm_chat_user ON channel_members(chat_id, user_id, left_at);
CREATE INDEX IF NOT EXISTS idx_cm_link ON channel_members(invite_link_id, left_at);

CREATE TABLE IF NOT EXISTS welcome_templates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL REFERENCES channels(chat_id) ON DELETE CASCADE,
    invite_link_id INTEGER REFERENCES invite_links(id) ON DELETE CASCADE,
    variant TEXT NOT NULL DEFAULT 'A',
    step_order INTEGER NOT NULL DEFAULT 0,
    delay_sec INTEGER NOT NULL DEFAULT 0,
    content_type TEXT NOT NULL DEFAULT 'text',
    file_id TEXT,
    text TEXT NOT NULL DEFAULT '',
    buttons_json TEXT NOT NULL DEFAULT '[]',
    is_active INTEGER NOT NULL DEFAULT 1,
    ab_sent_count INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_wt_lookup ON welcome_templates(chat_id, invite_link_id, step_order, variant);

CREATE TABLE IF NOT EXISTS scheduled_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    chat_id INTEGER NOT NULL REFERENCES channels(chat_id) ON DELETE CASCADE,
    template_id INTEGER NOT NULL REFERENCES welcome_templates(id) ON DELETE CASCADE,
    send_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
);

CREATE INDEX IF NOT EXISTS idx_sm_pending ON scheduled_messages(status, send_at);

CREATE TABLE IF NOT EXISTS service_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    delete_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_srv_delete ON service_messages(delete_at);

CREATE TABLE IF NOT EXISTS blacklist (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER REFERENCES channels(chat_id) ON DELETE CASCADE,
    user_id INTEGER,
    username TEXT,
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_bl_user ON blacklist(user_id, chat_id);
CREATE INDEX IF NOT EXISTS idx_bl_uname ON blacklist(username, chat_id);

CREATE TABLE IF NOT EXISTS whitelist (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER REFERENCES channels(chat_id) ON DELETE CASCADE,
    user_id INTEGER,
    username TEXT,
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_wl_user ON whitelist(user_id, chat_id);
CREATE INDEX IF NOT EXISTS idx_wl_uname ON whitelist(username, chat_id);

CREATE TABLE IF NOT EXISTS broadcasts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    admin_id INTEGER NOT NULL,
    segment_json TEXT NOT NULL,
    content_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'running',
    total INTEGER NOT NULL DEFAULT 0,
    sent INTEGER NOT NULL DEFAULT 0,
    failed INTEGER NOT NULL DEFAULT 0,
    delete_after_sec INTEGER NOT NULL DEFAULT 0,
    silent INTEGER NOT NULL DEFAULT 0,
    started_at TEXT NOT NULL,
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS broadcast_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    broadcast_id INTEGER NOT NULL REFERENCES broadcasts(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    delete_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_bm_delete ON broadcast_messages(delete_at);

CREATE TABLE IF NOT EXISTS admins (
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    first_name TEXT NOT NULL DEFAULT '',
    permissions_json TEXT NOT NULL,
    allowed_channels_json TEXT NOT NULL DEFAULT '[]',
    added_by INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL
);
"""

MIGRATIONS: dict[int, str] = {
    1: MIGRATION_1,
}


async def run_migrations(db: Database) -> None:
    await db.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations "
        "(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);"
    )
    rows = await db.fetchall("SELECT version FROM schema_migrations;")
    applied = {int(r["version"]) for r in rows}

    for version in sorted(MIGRATIONS):
        if version in applied:
            continue
        sql = MIGRATIONS[version]
        async with db._write_lock:
            await db.conn.executescript(sql)
            await db.conn.execute(
                "INSERT OR IGNORE INTO schema_migrations (version, applied_at) VALUES (?, ?);",
                (version, datetime.now(UTC).isoformat()),
            )
            await db.conn.commit()

"""
Idempotent database migration for ChatGPT-style conversation history management
(`is_pinned`, `is_archived`, `is_locked`, `updated_at` on `conversations`).
"""
from sqlalchemy import text
from app.db.session import engine
from app.core.config import settings
from app.db.migrate_versions import _table_exists, _get_columns


def run_conversations_migration() -> None:
    is_sqlite = settings.DATABASE_URL.startswith("sqlite")
    with engine.begin() as conn:
        if not _table_exists(conn, "conversations", is_sqlite):
            return
        cols = _get_columns(conn, "conversations", is_sqlite)
        if "is_pinned" not in cols:
            conn.execute(text("ALTER TABLE conversations ADD COLUMN is_pinned BOOLEAN NOT NULL DEFAULT FALSE"))
        if "is_archived" not in cols:
            conn.execute(text("ALTER TABLE conversations ADD COLUMN is_archived BOOLEAN NOT NULL DEFAULT FALSE"))
        if "is_locked" not in cols:
            conn.execute(text("ALTER TABLE conversations ADD COLUMN is_locked BOOLEAN NOT NULL DEFAULT FALSE"))
        if "updated_at" not in cols:
            conn.execute(text("ALTER TABLE conversations ADD COLUMN updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_conversations_proj_pin_upd ON conversations (project_id, is_archived, is_pinned, updated_at)"))

        if _table_exists(conn, "messages", is_sqlite):
            msg_cols = _get_columns(conn, "messages", is_sqlite)
            if "figures" not in msg_cols:
                conn.execute(text("ALTER TABLE messages ADD COLUMN figures JSON"))

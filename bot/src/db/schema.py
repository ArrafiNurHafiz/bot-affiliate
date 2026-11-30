"""SQLite database initialization and schema definition."""

from pathlib import Path
import sqlite3


def init_db(db_path: str) -> sqlite3.Connection:
    """Initialize SQLite database with WAL mode, foreign keys, and required tables."""
    if db_path != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")

    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS posts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            telegram_chat_id INTEGER NOT NULL,
            doc_filename TEXT NOT NULL,
            doc_summary TEXT NOT NULL,
            media_path TEXT NOT NULL,
            media_type TEXT NOT NULL,
            media_description TEXT NOT NULL,
            caption TEXT NOT NULL DEFAULT '',
            scheduled_at_utc TEXT NOT NULL DEFAULT '',
            ai_reason TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'DRAFT',
            threads_container_id TEXT NOT NULL DEFAULT '',
            threads_post_id TEXT NOT NULL DEFAULT '',
            permalink TEXT NOT NULL DEFAULT '',
            retry_count INTEGER NOT NULL DEFAULT 0,
            error_message TEXT NOT NULL DEFAULT '',
            milestone_notified INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS insights_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            threads_post_id TEXT NOT NULL UNIQUE,
            published_at_utc TEXT NOT NULL,
            published_hour_wib INTEGER NOT NULL,
            published_day_wib TEXT NOT NULL,
            media_type TEXT NOT NULL,
            caption_snippet TEXT NOT NULL,
            views INTEGER NOT NULL DEFAULT 0,
            likes INTEGER NOT NULL DEFAULT 0,
            replies INTEGER NOT NULL DEFAULT 0,
            reposts INTEGER NOT NULL DEFAULT 0,
            quotes INTEGER NOT NULL DEFAULT 0,
            synced_at_utc TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS auth_tokens (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            provider TEXT NOT NULL UNIQUE,
            access_token TEXT NOT NULL,
            expires_at_utc TEXT NOT NULL,
            updated_at_utc TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS used_drive_files (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            file_id TEXT NOT NULL UNIQUE,
            used_at_utc TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS niche_trends (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_username TEXT NOT NULL,
            post_text TEXT NOT NULL,
            popularity INTEGER NOT NULL,
            fetched_at_utc TEXT NOT NULL,
            UNIQUE(source_username, post_text)
        );

        CREATE TABLE IF NOT EXISTS news_seen (
            link TEXT PRIMARY KEY,
            source TEXT NOT NULL DEFAULT '',
            seen_at_utc TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS affiliate_product_state (
            katalog_id TEXT PRIMARY KEY,
            state TEXT NOT NULL DEFAULT 'posted',
            updated_at_utc TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS post_learnings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            post_id INTEGER NOT NULL UNIQUE,
            views INTEGER NOT NULL DEFAULT 0,
            verdict TEXT NOT NULL DEFAULT '',
            diagnosis TEXT NOT NULL DEFAULT '',
            lesson TEXT NOT NULL DEFAULT '',
            created_at_utc TEXT NOT NULL
        );
        """
    )
    cols = {r[1] for r in conn.execute("PRAGMA table_info(posts)").fetchall()}
    migrations = {
        "milestone_notified": "ALTER TABLE posts ADD COLUMN milestone_notified INTEGER NOT NULL DEFAULT 0",
        "hook_angle": "ALTER TABLE posts ADD COLUMN hook_angle TEXT NOT NULL DEFAULT ''",
        "virality_score": "ALTER TABLE posts ADD COLUMN virality_score INTEGER",
        "perf_reported": "ALTER TABLE posts ADD COLUMN perf_reported INTEGER NOT NULL DEFAULT 0",
        "recycled_from": "ALTER TABLE posts ADD COLUMN recycled_from INTEGER",
        "ab_group": "ALTER TABLE posts ADD COLUMN ab_group TEXT NOT NULL DEFAULT ''",
        "ab_reported": "ALTER TABLE posts ADD COLUMN ab_reported INTEGER NOT NULL DEFAULT 0",
        "source_news": "ALTER TABLE posts ADD COLUMN source_news INTEGER NOT NULL DEFAULT 0",
        "fb_post_id": "ALTER TABLE posts ADD COLUMN fb_post_id TEXT",
        "auto_replied": "ALTER TABLE posts ADD COLUMN auto_replied INTEGER NOT NULL DEFAULT 0",
        "followup_post_ids": "ALTER TABLE posts ADD COLUMN followup_post_ids TEXT NOT NULL DEFAULT ''",
        "source_affiliate": "ALTER TABLE posts ADD COLUMN source_affiliate INTEGER NOT NULL DEFAULT 0",
    }
    for col, stmt in migrations.items():
        if col not in cols:
            conn.execute(stmt)
    conn.commit()
    return conn

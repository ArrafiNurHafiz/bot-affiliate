"""Tests for SQLite schema initialization and repository operations."""

from pathlib import Path
import sqlite3

import pytest

from src.db.repositories import InsightsRepository, PostRepository, TokenRepository
from src.db.schema import init_db


@pytest.fixture
def db_conn(tmp_path: Path) -> sqlite3.Connection:
    """Create a temporary SQLite database with schema initialized."""
    db_file = tmp_path / "nested" / "test_threads.db"
    conn = init_db(str(db_file))
    yield conn
    conn.close()


def test_init_db_wal_and_tables(db_conn: sqlite3.Connection) -> None:
    """Verify WAL mode, foreign keys, and expected tables exist."""
    journal_mode = db_conn.execute("PRAGMA journal_mode;").fetchone()[0]
    assert journal_mode.lower() == "wal"

    fk_enabled = db_conn.execute("PRAGMA foreign_keys;").fetchone()[0]
    assert fk_enabled == 1

    tables = {
        row["name"]
        for row in db_conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table';"
        ).fetchall()
    }
    assert {"posts", "insights_history", "auth_tokens"}.issubset(tables)


def test_post_lifecycle_draft_to_published(db_conn: sqlite3.Connection) -> None:
    """Test create_draft, update_draft_ai, mark_scheduled, list_due_posts, and mark_published."""
    repo = PostRepository(db_conn)

    post_id = repo.create_draft(
        telegram_chat_id=123456789,
        doc_filename="brief.pdf",
        doc_summary="Product launch summary",
        media_path="media/image.jpg",
        media_type="IMAGE",
        media_description="A sleek product photo",
    )
    assert isinstance(post_id, int)

    draft = repo.get_post(post_id)
    assert draft is not None
    assert draft["status"] == "DRAFT"
    assert draft["telegram_chat_id"] == 123456789
    assert draft["doc_filename"] == "brief.pdf"
    assert draft["created_at"].endswith("Z") or "+" in draft["created_at"]

    repo.update_draft_ai(
        post_id=post_id,
        caption="Launching today!",
        scheduled_at_utc="2026-11-28T10:00:00+00:00",
        ai_reason="Peak engagement window",
    )
    pending = repo.get_post(post_id)
    assert pending is not None
    assert pending["status"] == "PENDING_APPROVAL"
    assert pending["caption"] == "Launching today!"
    assert pending["ai_reason"] == "Peak engagement window"

    repo.mark_scheduled(post_id=post_id, scheduled_at_utc="2026-11-28T10:00:00+00:00")
    scheduled = repo.get_post(post_id)
    assert scheduled is not None
    assert scheduled["status"] == "SCHEDULED"

    # Not due yet
    assert repo.list_due_posts("2026-11-28T09:59:59+00:00") == []

    # Due now
    due = repo.list_due_posts("2026-11-28T10:00:00+00:00")
    assert len(due) == 1
    assert due[0]["id"] == post_id

    repo.mark_published(
        post_id=post_id,
        container_id="container_123",
        threads_post_id="post_456",
        permalink="https://www.threads.net/@user/post/456",
    )
    published = repo.get_post(post_id)
    assert published is not None
    assert published["status"] == "PUBLISHED"
    assert published["threads_container_id"] == "container_123"
    assert published["threads_post_id"] == "post_456"
    assert published["permalink"] == "https://www.threads.net/@user/post/456"
    assert repo.list_due_posts("2026-11-28T12:00:00+00:00") == []


def test_post_mark_failed_and_cancelled(db_conn: sqlite3.Connection) -> None:
    """Test mark_failed retry increment and mark_cancelled."""
    repo = PostRepository(db_conn)
    post_id = repo.create_draft(
        telegram_chat_id=987654,
        doc_filename="notes.docx",
        doc_summary="Notes summary",
        media_path="media/video.mp4",
        media_type="VIDEO",
        media_description="Demo clip",
    )

    repo.mark_failed(post_id, "Network timeout", increment_retry=True)
    failed = repo.get_post(post_id)
    assert failed is not None
    assert failed["status"] == "FAILED"
    assert failed["error_message"] == "Network timeout"
    assert failed["retry_count"] == 1

    repo.mark_failed(post_id, "Still failing", increment_retry=False)
    failed_again = repo.get_post(post_id)
    assert failed_again is not None
    assert failed_again["retry_count"] == 1
    assert failed_again["error_message"] == "Still failing"

    repo.mark_cancelled(post_id)
    cancelled = repo.get_post(post_id)
    assert cancelled is not None
    assert cancelled["status"] == "CANCELLED"
    assert repo.get_post(999999) is None


def test_insights_repository_upsert_and_top_hours(db_conn: sqlite3.Connection) -> None:
    """Test upsert_metric (insert + update) and get_top_hours_summary ordering."""
    repo = InsightsRepository(db_conn)

    repo.upsert_metric(
        threads_post_id="t1",
        published_at_utc="2026-11-28T05:00:00+00:00",
        published_hour_wib=12,
        published_day_wib="Saturday",
        media_type="IMAGE",
        caption_snippet="First post",
        views=100,
        likes=10,
        replies=2,
        reposts=1,
        quotes=0,
    )
    # Update existing metric for t1
    repo.upsert_metric(
        threads_post_id="t1",
        published_at_utc="2026-11-28T05:00:00+00:00",
        published_hour_wib=12,
        published_day_wib="Saturday",
        media_type="IMAGE",
        caption_snippet="First post",
        views=200,
        likes=20,
        replies=4,
        reposts=2,
        quotes=1,
    )
    # Add second post at same hour (12 WIB) -> avg_views = (200 + 400) / 2 = 300
    repo.upsert_metric(
        threads_post_id="t2",
        published_at_utc="2026-11-27T05:00:00+00:00",
        published_hour_wib=12,
        published_day_wib="Friday",
        media_type="TEXT",
        caption_snippet="Second post",
        views=400,
        likes=30,
        replies=5,
        reposts=3,
        quotes=2,
    )
    # Add post at hour 19 WIB -> avg_views = 500
    repo.upsert_metric(
        threads_post_id="t3",
        published_at_utc="2026-11-27T12:00:00+00:00",
        published_hour_wib=19,
        published_day_wib="Friday",
        media_type="VIDEO",
        caption_snippet="Evening post",
        views=500,
        likes=50,
        replies=10,
        reposts=5,
        quotes=3,
    )

    summary = repo.get_top_hours_summary(limit=5)
    assert len(summary) == 2
    assert summary[0] == {"hour_wib": 19, "avg_views": 500.0, "post_count": 1}
    assert summary[1] == {"hour_wib": 12, "avg_views": 300.0, "post_count": 2}


def test_token_repository_save_and_get(db_conn: sqlite3.Connection) -> None:
    """Test save_token (insert + upsert) and get_token."""
    repo = TokenRepository(db_conn)
    assert repo.get_token("threads") is None

    repo.save_token(
        provider="threads",
        access_token="token_v1",
        expires_at_utc="2026-12-28T00:00:00+00:00",
    )
    tok = repo.get_token("threads")
    assert tok is not None
    assert tok["provider"] == "threads"
    assert tok["access_token"] == "token_v1"
    assert tok["expires_at_utc"] == "2026-12-28T00:00:00+00:00"

    repo.save_token(
        provider="threads",
        access_token="token_v2",
        expires_at_utc="2027-01-28T00:00:00+00:00",
    )
    tok_updated = repo.get_token("threads")
    assert tok_updated is not None
    assert tok_updated["access_token"] == "token_v2"
    assert tok_updated["expires_at_utc"] == "2027-01-28T00:00:00+00:00"


def test_used_drive_ids_and_mark_many_scheduled(tmp_path) -> None:
    conn = init_db(str(tmp_path / "up.db"))
    posts = PostRepository(conn)
    posts.record_used_drive_ids(["fid_1", "fid_2"])
    assert posts.list_used_drive_ids() == {"fid_1", "fid_2"}

    p1 = posts.create_draft(1, "d.docx", "s", "/tmp/1.jpg", "IMAGE", "d")
    p2 = posts.create_draft(1, "d.docx", "s", "/tmp/2.jpg", "IMAGE", "d")
    posts.update_draft_ai(p1, "c1", "2026-11-28T13:00:00+00:00", "r1")
    posts.update_draft_ai(p2, "c2", "2026-11-28T15:00:00+00:00", "r2")
    assert posts.mark_many_scheduled([p1, p2]) == 2
    assert len(posts.list_scheduled_posts()) == 2


def test_insights_top_posts_media_summary_and_milestone(tmp_path) -> None:
    conn = init_db(str(tmp_path / "ms.db"))
    posts = PostRepository(conn)
    insights = InsightsRepository(conn)

    pid = posts.create_draft(1, "d.docx", "s", "", "TEXT", "d")
    posts.mark_published(pid, "c1", "th_999", "https://threads.net/p/999")
    insights.upsert_metric(
        "th_999", "2026-11-28T10:00:00+00:00", 17, "Saturday", "TEXT", "Hook viral", 1250, 30, 15, 5, 2
    )

    assert len(insights.get_top_performing_posts(limit=5)) == 1
    assert insights.get_media_type_summary()[0]["media_type"] == "TEXT"
    hits = posts.list_milestone_candidates(min_views=1000)
    assert len(hits) == 1
    assert hits[0]["views"] == 1250
    posts.mark_milestone_notified(pid)
    assert posts.list_milestone_candidates(min_views=1000) == []

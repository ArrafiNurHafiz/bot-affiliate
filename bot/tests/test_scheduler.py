"""Tests for APScheduler background jobs (publishing, insights sync, token refresh)."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
from unittest.mock import AsyncMock

import pytest

from src.config import Settings
from src.db.repositories import InsightsRepository, PostRepository, TokenRepository
from src.db.schema import init_db
from src.media_server.signing import verify_media_token
from src.scheduler.jobs import run_due_posts, run_insights_sync, run_token_refresh
from src.threads.client import ThreadsAPIError


@pytest.fixture
def db_conn(tmp_path: Path) -> sqlite3.Connection:
    """Create a temporary SQLite database with schema initialized."""
    conn = init_db(str(tmp_path / "scheduler_test.db"))
    yield conn
    conn.close()


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    """Create minimal Settings for scheduler job tests."""
    return Settings(
        TELEGRAM_BOT_TOKEN="123456:TEST_TOKEN",
        TELEGRAM_ALLOWED_USER_ID=999888,
        THREADS_APP_ID="app-id",
        THREADS_APP_SECRET="app-secret",
        THREADS_USER_ID="me",
        THREADS_REDIRECT_URI="https://example.com/oauth/threads/callback",
        PUBLIC_BASE_URL="https://example.com/",
        MEDIA_SIGNING_SECRET="test-signing-secret",
        NOUS_API_KEY="nous-key",
        DB_PATH=str(tmp_path / "scheduler_test.db"),
        MEDIA_DIR=str(tmp_path / "media"),
        NEWS_FEATURE_ENABLED=True,
        ENABLE_ENGAGEMENT_SUITE=True,
    )


@pytest.mark.asyncio
async def test_run_due_posts_success(
    db_conn: sqlite3.Connection,
    settings: Settings,
    tmp_path: Path,
) -> None:
    """run_due_posts publishes due post, marks PUBLISHED, deletes media file, and notifies."""
    post_repo = PostRepository(db_conn)
    token_repo = TokenRepository(db_conn)

    expires_at = (datetime.now(timezone.utc) + timedelta(days=50)).isoformat()
    token_repo.save_token("threads", "valid-threads-token", expires_at)

    media_file = tmp_path / "photo.jpg"
    media_file.write_bytes(b"jpeg-data")

    post_id = post_repo.create_draft(
        telegram_chat_id=999888,
        doc_filename="brief.pdf",
        doc_summary="Summary",
        media_path=str(media_file),
        media_type="IMAGE",
        media_description="A product photo",
    )
    due_time = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    post_repo.update_draft_ai(
        post_id=post_id,
        caption="Ship it today!",
        scheduled_at_utc=due_time,
        ai_reason="Peak hour",
        status="SCHEDULED",
    )

    threads_client = AsyncMock()
    threads_client.publish_media_post = AsyncMock(
        return_value={
            "container_id": "cont_123",
            "post_id": "th_post_456",
            "permalink": "https://www.threads.net/@user/post/th_post_456",
        }
    )
    notify_fn = AsyncMock()

    await run_due_posts(
        post_repo=post_repo,
        token_repo=token_repo,
        threads_client=threads_client,
        settings=settings,
        notify_fn=notify_fn,
    )

    threads_client.publish_media_post.assert_awaited_once()
    call_kwargs = threads_client.publish_media_post.await_args.kwargs
    assert call_kwargs["user_id"] == "me"
    assert call_kwargs["access_token"] == "valid-threads-token"
    assert call_kwargs["media_type"] == "IMAGE"
    assert call_kwargs["caption"] == "Ship it today!"
    assert call_kwargs["media_url"].startswith("https://example.com/media/")
    signed_token = call_kwargs["media_url"].split("/media/", 1)[1]
    assert verify_media_token(signed_token, settings.MEDIA_SIGNING_SECRET) == post_id

    updated = post_repo.get_post(post_id)
    assert updated is not None
    assert updated["status"] == "PUBLISHED"
    assert updated["threads_container_id"] == "cont_123"
    assert updated["threads_post_id"] == "th_post_456"
    assert updated["permalink"] == "https://www.threads.net/@user/post/th_post_456"
    assert not media_file.exists()

    notify_fn.assert_awaited_once()
    notify_args = notify_fn.await_args.args
    assert notify_args[0] == 999888
    assert "th_post_456" in notify_args[1] or "threads.net" in notify_args[1]


@pytest.mark.asyncio
async def test_run_due_posts_failure_increments_retry_and_marks_failed(
    db_conn: sqlite3.Connection,
    settings: Settings,
    tmp_path: Path,
) -> None:
    """run_due_posts marks FAILED, increments retry_count, and notifies after 3 attempts."""
    post_repo = PostRepository(db_conn)
    token_repo = TokenRepository(db_conn)

    expires_at = (datetime.now(timezone.utc) + timedelta(days=50)).isoformat()
    token_repo.save_token("threads", "valid-threads-token", expires_at)

    media_file = tmp_path / "video.mp4"
    media_file.write_bytes(b"mp4-data")

    post_id = post_repo.create_draft(
        telegram_chat_id=999888,
        doc_filename="brief.docx",
        doc_summary="Summary",
        media_path=str(media_file),
        media_type="VIDEO",
        media_description="A product video",
    )
    due_time = (datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat()
    post_repo.update_draft_ai(
        post_id=post_id,
        caption="Video caption",
        scheduled_at_utc=due_time,
        ai_reason="Good time",
        status="SCHEDULED",
    )
    # Simulate 2 prior failures so this attempt reaches retry_count == 3.
    db_conn.execute("UPDATE posts SET retry_count = 2 WHERE id = ?", (post_id,))
    db_conn.commit()

    threads_client = AsyncMock()
    threads_client.publish_media_post = AsyncMock(
        side_effect=ThreadsAPIError("Threads API temporary outage")
    )
    notify_fn = AsyncMock()

    await run_due_posts(
        post_repo=post_repo,
        token_repo=token_repo,
        threads_client=threads_client,
        settings=settings,
        notify_fn=notify_fn,
    )

    updated = post_repo.get_post(post_id)
    assert updated is not None
    assert updated["status"] == "FAILED"
    assert updated["retry_count"] == 3
    assert "Threads API temporary outage" in updated["error_message"]
    assert media_file.exists()

    notify_fn.assert_awaited_once()
    assert notify_fn.await_args.args[0] == 999888


@pytest.mark.asyncio
async def test_run_insights_sync_upserts_wib_metrics(
    db_conn: sqlite3.Connection,
    settings: Settings,
) -> None:
    """run_insights_sync converts published_at to Asia/Jakarta hour/day and upserts metrics."""
    insights_repo = InsightsRepository(db_conn)
    token_repo = TokenRepository(db_conn)

    expires_at = (datetime.now(timezone.utc) + timedelta(days=50)).isoformat()
    token_repo.save_token("threads", "valid-threads-token", expires_at)

    threads_client = AsyncMock()
    threads_client.fetch_user_threads_with_insights = AsyncMock(
        return_value=[
            {
                "id": "th_9001",
                "media_type": "IMAGE",
                "text": "Launching our new analytics dashboard today!",
                "timestamp": "2026-11-28T12:30:00+0000",
                "views": 2400,
                "likes": 85,
                "replies": 12,
                "reposts": 5,
                "quotes": 2,
            }
        ]
    )

    await run_insights_sync(
        insights_repo=insights_repo,
        token_repo=token_repo,
        threads_client=threads_client,
        settings=settings,
    )

    threads_client.fetch_user_threads_with_insights.assert_awaited_once_with(
        user_id="me",
        access_token="valid-threads-token",
    )

    row = db_conn.execute(
        "SELECT * FROM insights_history WHERE threads_post_id = ?",
        ("th_9001",),
    ).fetchone()
    assert row is not None
    # 2026-11-28 12:30 UTC == 2026-11-28 19:30 WIB (Saturday)
    assert row["published_hour_wib"] == 19
    assert row["published_day_wib"] == "Saturday"
    assert row["views"] == 2400
    assert row["likes"] == 85
    assert row["replies"] == 12
    assert row["reposts"] == 5
    assert row["quotes"] == 2


@pytest.mark.asyncio
async def test_run_token_refresh_updates_near_expiry_token(
    db_conn: sqlite3.Connection,
    settings: Settings,
) -> None:
    """run_token_refresh refreshes and saves a new token when within 35 days of expiry."""
    token_repo = TokenRepository(db_conn)
    near_expiry = (datetime.now(timezone.utc) + timedelta(days=10)).isoformat()
    token_repo.save_token("threads", "old-token", near_expiry)

    threads_client = AsyncMock()
    threads_client.refresh_long_lived_token = AsyncMock(
        return_value={
            "access_token": "refreshed-token",
            "expires_in": 5184000,
        }
    )
    notify_fn = AsyncMock()

    await run_token_refresh(
        token_repo=token_repo,
        threads_client=threads_client,
        settings=settings,
        notify_fn=notify_fn,
    )

    threads_client.refresh_long_lived_token.assert_awaited_once_with("old-token")
    saved = token_repo.get_token("threads")
    assert saved is not None
    assert saved["access_token"] == "refreshed-token"
    assert datetime.fromisoformat(saved["expires_at_utc"]) > datetime.now(timezone.utc) + timedelta(days=50)
    notify_fn.assert_not_awaited()


@pytest.mark.asyncio
async def test_run_token_refresh_notifies_on_failure(
    db_conn: sqlite3.Connection,
    settings: Settings,
) -> None:
    """run_token_refresh notifies allowed user if token refresh fails."""
    token_repo = TokenRepository(db_conn)
    near_expiry = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()
    token_repo.save_token("threads", "old-token", near_expiry)

    threads_client = AsyncMock()
    threads_client.refresh_long_lived_token = AsyncMock(
        side_effect=ThreadsAPIError("Token expired")
    )
    notify_fn = AsyncMock()

    await run_token_refresh(
        token_repo=token_repo,
        threads_client=threads_client,
        settings=settings,
        notify_fn=notify_fn,
    )

    notify_fn.assert_awaited_once()
    assert notify_fn.await_args.args[0] == settings.TELEGRAM_ALLOWED_USER_ID

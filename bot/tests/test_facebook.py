"""Tests for Facebook publishing and the news-draft FB cross-post integration."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock
import sqlite3

import httpx
import pytest

from src.config import Settings
from src.db.repositories import PostRepository, TokenRepository
from src.db.schema import init_db
from src.facebook.publisher import FacebookGraphError, publish_to_facebook
from src.scheduler.jobs import run_due_posts


@pytest.mark.asyncio
async def test_publish_to_facebook_success() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v21.0/12345/feed"
        body = request.content.decode()
        assert "message=Halo+Dunia" in body
        assert "access_token=tok_fb" in body
        assert "published" not in body
        return httpx.Response(200, json={"id": "12345_99988"})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        result = await publish_to_facebook(
            "Halo Dunia",
            published=True,
            page_id="12345",
            access_token="tok_fb",
            http_client=http_client,
        )

    assert result["post_id"] == "12345_99988"
    assert result["url"] == "https://www.facebook.com/12345_99988"


@pytest.mark.asyncio
async def test_publish_to_facebook_unpublished_draft() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(dict(request.url.params))
        body = request.content.decode()
        if "published=false" in body:
            seen["published"] = "false"
        return httpx.Response(200, json={"id": "draft_1"})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        result = await publish_to_facebook(
            "draft caption",
            published=False,
            page_id="12345",
            access_token="tok_fb",
            http_client=http_client,
        )

    assert result["post_id"] == "draft_1"
    assert seen.get("published") == "false"


@pytest.mark.asyncio
async def test_publish_to_facebook_graph_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={"error": {"message": "(#100) caption too long", "code": 100}},
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        with pytest.raises(FacebookGraphError) as excinfo:
            await publish_to_facebook(
                "x",
                page_id="12345",
                access_token="tok_fb",
                http_client=http_client,
            )

    assert "code 100" in str(excinfo.value)
    assert "(#100) caption too long" in str(excinfo.value)


@pytest.mark.asyncio
async def test_publish_to_facebook_missing_config() -> None:
    with pytest.raises(FacebookGraphError):
        await publish_to_facebook("x", page_id="", access_token="")


@pytest.fixture
def db_conn(tmp_path: Path) -> sqlite3.Connection:
    conn = init_db(str(tmp_path / "fb_test.db"))
    yield conn
    conn.close()


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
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
        DB_PATH=str(tmp_path / "fb_test.db"),
        MEDIA_DIR=str(tmp_path / "media"),
        FB_PAGE_ID="12345",
        FB_PAGE_TOKEN="tok_fb",
        FB_POST_ENABLED=True,
        NEWS_FEATURE_ENABLED=True,
        ENABLE_ENGAGEMENT_SUITE=True,
    )


def _make_news_post(conn: sqlite3.Connection) -> int:
    repo = PostRepository(conn)
    post_id = repo.create_draft(
        telegram_chat_id=999888,
        doc_filename="berita.txt",
        doc_summary="berita tes",
        media_path="",
        media_type="TEXT",
        media_description="",
        source_news=1,
    )
    due_time = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    repo.update_draft_ai(
        post_id=post_id,
        caption="Caption berita tes. Sumber: CNN",
        scheduled_at_utc=due_time,
        ai_reason="tes",
        status="SCHEDULED",
    )
    return post_id


@pytest.mark.asyncio
async def test_news_approve_publish_also_posts_to_facebook(db_conn, settings) -> None:
    post_id = _make_news_post(db_conn)
    post_repo = PostRepository(db_conn)

    threads_client = AsyncMock()
    threads_client.publish_media_post = AsyncMock(
        return_value={
            "container_id": "c1",
            "post_id": "t1",
            "permalink": "https://www.threads.net/@user/post/t1",
        }
    )

    fb_calls: list[dict] = []

    async def fake_publish(caption, published=True, **kwargs):
        fb_calls.append({"caption": caption, "published": published})
        return {"post_id": "fb_123", "url": "https://www.facebook.com/fb_123"}

    token_repo = TokenRepository(db_conn)
    expires_at = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    token_repo.save_token("threads", "tok_threads", expires_at)

    import src.scheduler.jobs as jobs

    original = jobs.publish_to_facebook
    jobs.publish_to_facebook = fake_publish
    try:
        await run_due_posts(
            post_repo=post_repo,
            token_repo=token_repo,
            threads_client=threads_client,
            settings=settings,
            notify_fn=AsyncMock(),
        )
    finally:
        jobs.publish_to_facebook = original

    assert len(fb_calls) == 1
    assert fb_calls[0]["caption"] == "Caption berita tes. Sumber: CNN"
    assert fb_calls[0]["published"] is True
    # News drafts must NEVER touch the Threads client.
    threads_client.publish_media_post.assert_not_called()
    post = post_repo.get_post(post_id)
    assert post["fb_post_id"] == "fb_123"
    assert post["status"] == "PUBLISHED"
    assert post["permalink"] == "https://www.facebook.com/fb_123"


@pytest.mark.asyncio
async def test_non_news_draft_skips_facebook(db_conn, settings) -> None:
    post_repo = PostRepository(db_conn)
    post_id = post_repo.create_draft(
        telegram_chat_id=999888,
        doc_filename="brief.txt",
        doc_summary="brief biasa",
        media_path="",
        media_type="TEXT",
        media_description="",
    )
    due_time = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    post_repo.update_draft_ai(
        post_id=post_id,
        caption="Caption biasa",
        scheduled_at_utc=due_time,
        ai_reason="tes",
        status="SCHEDULED",
    )

    threads_client = AsyncMock()
    threads_client.publish_media_post = AsyncMock(
        return_value={"container_id": "c1", "post_id": "t1", "permalink": "https://x"}
    )

    async def fail_publish(*args, **kwargs):
        raise AssertionError("FB publish must not be called for non-news drafts")

    token_repo = TokenRepository(db_conn)
    expires_at = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    token_repo.save_token("threads", "tok_threads", expires_at)

    import src.scheduler.jobs as jobs

    original = jobs.publish_to_facebook
    jobs.publish_to_facebook = fail_publish
    try:
        await run_due_posts(
            post_repo=post_repo,
            token_repo=token_repo,
            threads_client=threads_client,
            settings=settings,
            notify_fn=AsyncMock(),
        )
    finally:
        jobs.publish_to_facebook = original

    post = post_repo.get_post(post_id)
    assert post["status"] == "PUBLISHED"
    assert post["fb_post_id"] is None


@pytest.mark.asyncio
async def test_facebook_failure_does_not_fail_threads(db_conn, settings) -> None:
    post_id = _make_news_post(db_conn)
    post_repo = PostRepository(db_conn)

    threads_client = AsyncMock()
    threads_client.publish_media_post = AsyncMock(
        return_value={"container_id": "c1", "post_id": "t1", "permalink": "https://x"}
    )

    async def fail_publish(*args, **kwargs):
        raise FacebookGraphError("HTTP 400 boom")  # permanent marker triggers immediate notify

    token_repo = TokenRepository(db_conn)
    expires_at = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    token_repo.save_token("threads", "tok_threads", expires_at)
    notify_fn = AsyncMock()

    import src.scheduler.jobs as jobs

    original = jobs.publish_to_facebook
    jobs.publish_to_facebook = fail_publish
    try:
        await run_due_posts(
            post_repo=post_repo,
            token_repo=token_repo,
            threads_client=threads_client,
            settings=settings,
            notify_fn=notify_fn,
        )
    finally:
        jobs.publish_to_facebook = original

    post = post_repo.get_post(post_id)
    assert post["status"] == "FAILED"
    assert post["fb_post_id"] is None
    assert threads_client.publish_media_post.assert_not_called() is None
    notified = "\n".join(str(call.args[-1]) for call in notify_fn.call_args_list)
    assert "Raps News" in notified
    assert "gagal tayang di Facebook" in notified
"""Tests for the Meta Threads API async client."""

import json

import httpx
import pytest

from src.threads.client import ThreadsAPIError, ThreadsClient


@pytest.mark.asyncio
async def test_publish_media_post_image_flow() -> None:
    """Test full IMAGE publish flow: container -> poll -> publish -> permalink."""
    calls: list[tuple[str, str]] = []
    poll_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal poll_count
        calls.append((request.method, str(request.url)))

        if request.method == "POST" and request.url.path == "/v1.0/12345/threads":
            body = request.content.decode()
            assert "media_type=IMAGE" in body
            assert "image_url=https%3A%2F%2Fexample.com%2Fpic.jpg" in body
            assert "text=Hello+Threads" in body
            assert "access_token=tok_abc" in body
            return httpx.Response(200, json={"id": "container_1"})

        if request.method == "GET" and request.url.path == "/v1.0/container_1":
            poll_count += 1
            assert request.url.params["fields"] == "status,error_message"
            assert request.url.params["access_token"] == "tok_abc"
            if poll_count == 1:
                return httpx.Response(200, json={"status": "IN_PROGRESS"})
            return httpx.Response(200, json={"status": "FINISHED"})

        if request.method == "POST" and request.url.path == "/v1.0/12345/threads_publish":
            body = request.content.decode()
            assert "creation_id=container_1" in body
            assert "access_token=tok_abc" in body
            return httpx.Response(200, json={"id": "post_99"})

        if request.method == "GET" and request.url.path == "/v1.0/post_99":
            assert request.url.params["fields"] == "id,permalink"
            assert request.url.params["access_token"] == "tok_abc"
            return httpx.Response(
                200,
                json={"id": "post_99", "permalink": "https://www.threads.net/@user/post/99"},
            )

        return httpx.Response(404, json={"error": "unexpected request"})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = ThreadsClient(
            http_client=http_client,
            poll_interval_sec=0.0,
            max_poll_attempts=5,
        )
        result = await client.publish_media_post(
            user_id="12345",
            access_token="tok_abc",
            media_type="IMAGE",
            media_url="https://example.com/pic.jpg",
            caption="Hello Threads",
        )

    assert result == {
        "container_id": "container_1",
        "post_id": "post_99",
        "permalink": "https://www.threads.net/@user/post/99",
    }
    assert poll_count == 2
    assert len(calls) == 5


@pytest.mark.asyncio
async def test_publish_media_post_error_status_raises() -> None:
    """Test container status ERROR raises ThreadsAPIError."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/v1.0/12345/threads":
            return httpx.Response(200, json={"id": "container_err"})
        if request.method == "GET" and request.url.path == "/v1.0/container_err":
            return httpx.Response(
                200,
                json={"status": "ERROR", "error_message": "Invalid media format"},
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = ThreadsClient(
            http_client=http_client,
            poll_interval_sec=0.0,
            max_poll_attempts=3,
        )
        with pytest.raises(ThreadsAPIError, match="Invalid media format"):
            await client.publish_media_post(
                user_id="12345",
                access_token="tok_abc",
                media_type="VIDEO",
                media_url="https://example.com/vid.mp4",
                caption="Video post",
            )


@pytest.mark.asyncio
async def test_publish_media_post_poll_timeout_raises() -> None:
    """Test polling timeout raises ThreadsAPIError."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/v1.0/12345/threads":
            return httpx.Response(200, json={"id": "container_slow"})
        if request.method == "GET" and request.url.path == "/v1.0/container_slow":
            return httpx.Response(200, json={"status": "IN_PROGRESS"})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = ThreadsClient(
            http_client=http_client,
            poll_interval_sec=0.0,
            max_poll_attempts=2,
        )
        with pytest.raises(ThreadsAPIError, match="timed out"):
            await client.publish_media_post(
                user_id="12345",
                access_token="tok_abc",
                media_type="IMAGE",
                media_url="https://example.com/pic.jpg",
                caption="Slow post",
            )


@pytest.mark.asyncio
async def test_fetch_user_threads_with_insights() -> None:
    """Test fetching user threads and normalizing per-post insights."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path == "/v1.0/12345/threads":
            assert request.url.params["fields"] == "id,media_type,text,timestamp"
            assert request.url.params["limit"] == "10"
            assert request.url.params["access_token"] == "tok_abc"
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "post_1",
                            "media_type": "IMAGE",
                            "text": "First post",
                            "timestamp": "2026-11-28T01:00:00+0000",
                        },
                        {
                            "id": "post_2",
                            "media_type": "VIDEO",
                            "text": "Second post",
                            "timestamp": "2026-11-28T02:00:00+0000",
                        },
                    ]
                },
            )

        if request.method == "GET" and request.url.path == "/v1.0/post_1/insights":
            assert request.url.params["metric"] == "views,likes,replies,reposts,quotes"
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"name": "views", "values": [{"value": 250}]},
                        {"name": "likes", "values": [{"value": 30}]},
                        {"name": "replies", "values": [{"value": 4}]},
                        {"name": "reposts", "values": [{"value": 2}]},
                        {"name": "quotes", "values": [{"value": 1}]},
                    ]
                },
            )

        if request.method == "GET" and request.url.path == "/v1.0/post_2/insights":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"name": "views", "values": [{"value": 100}]},
                        {"name": "likes", "values": [{"value": 10}]},
                    ]
                },
            )

        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = ThreadsClient(http_client=http_client)
        items = await client.fetch_user_threads_with_insights(
            user_id="12345",
            access_token="tok_abc",
            limit=10,
        )

    assert items == [
        {
            "id": "post_1",
            "media_type": "IMAGE",
            "text": "First post",
            "timestamp": "2026-11-28T01:00:00+0000",
            "views": 250,
            "likes": 30,
            "replies": 4,
            "reposts": 2,
            "quotes": 1,
        },
        {
            "id": "post_2",
            "media_type": "VIDEO",
            "text": "Second post",
            "timestamp": "2026-11-28T02:00:00+0000",
            "views": 100,
            "likes": 10,
            "replies": 0,
            "reposts": 0,
            "quotes": 0,
        },
    ]


@pytest.mark.asyncio
async def test_refresh_long_lived_token() -> None:
    """Test refreshing a long-lived Threads access token."""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert str(request.url).startswith("https://graph.threads.net/refresh_access_token")
        assert request.url.params["grant_type"] == "th_refresh_token"
        assert request.url.params["access_token"] == "old_long_tok"
        return httpx.Response(
            200,
            content=json.dumps(
                {
                    "access_token": "new_long_tok",
                    "token_type": "bearer",
                    "expires_in": 5184000,
                }
            ),
            headers={"content-type": "application/json"},
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = ThreadsClient(http_client=http_client)
        data = await client.refresh_long_lived_token("old_long_tok")

    assert data["access_token"] == "new_long_tok"
    assert data["expires_in"] == 5184000


@pytest.mark.asyncio
async def test_exchange_code_for_long_lived_token() -> None:
    """Test exchanging an OAuth code for short-lived then long-lived token."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and str(request.url) == "https://graph.threads.net/oauth/access_token":
            body = request.content.decode()
            assert "client_id=app_1" in body
            assert "client_secret=sec_1" in body
            assert "code=code_xyz" in body
            return httpx.Response(200, json={"access_token": "short_tok", "user_id": 999})

        if request.method == "GET" and str(request.url).startswith("https://graph.threads.net/access_token"):
            assert request.url.params["grant_type"] == "th_exchange_token"
            assert request.url.params["client_secret"] == "sec_1"
            assert request.url.params["access_token"] == "short_tok"
            return httpx.Response(
                200,
                json={"access_token": "long_tok", "token_type": "bearer", "expires_in": 5184000},
            )

        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = ThreadsClient(http_client=http_client)
        data = await client.exchange_code_for_long_lived_token(
            app_id="app_1",
            app_secret="sec_1",
            redirect_uri="https://example.com/callback",
            code="code_xyz",
        )

    assert data["access_token"] == "long_tok"
    assert data["expires_in"] == 5184000

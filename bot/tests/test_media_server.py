"""Tests for media token signing and FastAPI media/OAuth server."""

from pathlib import Path
import time

from fastapi.testclient import TestClient
import pytest

from src.config import Settings
from src.db.repositories import PostRepository
from src.db.schema import init_db
from src.media_server.app import create_fastapi_app
from src.media_server.signing import (
    InvalidMediaTokenError,
    sign_media_token,
    verify_media_token,
)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    """Create test Settings without reading an external .env file."""
    return Settings(
        _env_file=None,
        TELEGRAM_BOT_TOKEN="test-bot-token",
        TELEGRAM_ALLOWED_USER_ID=123456,
        PUBLIC_BASE_URL="https://example.com",
        MEDIA_SIGNING_SECRET="super-secret-signing-key",
        NOUS_API_KEY="test-nous-key",
        DB_PATH=str(tmp_path / "threads.db"),
        MEDIA_DIR=str(tmp_path / "media"),
    )


@pytest.fixture
def post_repo(tmp_path: Path) -> PostRepository:
    """Create a temporary SQLite-backed PostRepository."""
    conn = init_db(str(tmp_path / "threads.db"))
    repo = PostRepository(conn)
    yield repo
    conn.close()


def test_sign_and_verify_media_token() -> None:
    """Valid token verifies to post_id; tampered or expired tokens raise InvalidMediaTokenError."""
    secret = "my-secret"
    now = 1_700_000_000
    token = sign_media_token(post_id=42, secret=secret, expires_ts=now + 60)

    assert verify_media_token(token, secret, now_ts=now) == 42

    with pytest.raises(InvalidMediaTokenError):
        verify_media_token(token, "wrong-secret", now_ts=now)

    tampered = token[:-4] + ("AAAA" if token[-4:] != "AAAA" else "BBBB")
    with pytest.raises(InvalidMediaTokenError):
        verify_media_token(tampered, secret, now_ts=now)

    with pytest.raises(InvalidMediaTokenError):
        verify_media_token(token, secret, now_ts=now + 61)

    with pytest.raises(InvalidMediaTokenError):
        verify_media_token("not-a-valid-token", secret, now_ts=now)


def test_health_endpoint(settings: Settings, post_repo: PostRepository) -> None:
    """GET /health returns 200 and status ok."""
    app = create_fastapi_app(settings=settings, post_repo=post_repo)
    client = TestClient(app)

    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_media_endpoint_valid_tampered_expired_and_missing(
    tmp_path: Path,
    settings: Settings,
    post_repo: PostRepository,
) -> None:
    """GET /media/{token} serves valid file bytes and rejects tampered/expired/missing."""
    media_file = tmp_path / "sample.jpg"
    expected_bytes = b"\xff\xd8\xff\xe0fake-jpeg-data"
    media_file.write_bytes(expected_bytes)

    post_id = post_repo.create_draft(
        telegram_chat_id=123456,
        doc_filename="brief.pdf",
        doc_summary="Summary",
        media_path=str(media_file),
        media_type="IMAGE",
        media_description="Sample image",
    )

    app = create_fastapi_app(settings=settings, post_repo=post_repo)
    client = TestClient(app)

    now = int(time.time())
    valid_token = sign_media_token(
        post_id=post_id,
        secret=settings.MEDIA_SIGNING_SECRET,
        expires_ts=now + 300,
    )
    ok_resp = client.get(f"/media/{valid_token}")
    assert ok_resp.status_code == 200
    assert ok_resp.content == expected_bytes

    tampered_token = valid_token[:-2] + ("xx" if valid_token[-2:] != "xx" else "yy")
    tampered_resp = client.get(f"/media/{tampered_token}")
    assert tampered_resp.status_code == 403

    expired_token = sign_media_token(
        post_id=post_id,
        secret=settings.MEDIA_SIGNING_SECRET,
        expires_ts=now - 10,
    )
    expired_resp = client.get(f"/media/{expired_token}")
    assert expired_resp.status_code == 403

    missing_post_token = sign_media_token(
        post_id=99999,
        secret=settings.MEDIA_SIGNING_SECRET,
        expires_ts=now + 300,
    )
    missing_resp = client.get(f"/media/{missing_post_token}")
    assert missing_resp.status_code == 404


def test_oauth_callback_invokes_handler(
    settings: Settings,
    post_repo: PostRepository,
) -> None:
    """GET /oauth/threads/callback awaits on_oauth_code when code is provided."""
    received_codes: list[str] = []

    async def handle_code(code: str) -> str:
        received_codes.append(code)
        return "Token saved"

    app = create_fastapi_app(
        settings=settings,
        post_repo=post_repo,
        on_oauth_code=handle_code,
    )
    client = TestClient(app)

    response = client.get("/oauth/threads/callback", params={"code": "auth-code-123"})
    assert response.status_code == 200
    assert received_codes == ["auth-code-123"]

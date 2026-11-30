"""FastAPI application for signed media delivery and Threads OAuth callbacks."""

from collections.abc import Awaitable, Callable
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

from src.config import Settings
from src.db.repositories import PostRepository
from src.media_server.signing import InvalidMediaTokenError, verify_media_token


def create_fastapi_app(
    settings: Settings,
    post_repo: PostRepository,
    on_oauth_code: Callable[[str], Awaitable[str]] | None = None,
) -> FastAPI:
    """Create and configure the FastAPI media and OAuth callback server."""
    app = FastAPI(title="Threads Auto-Poster Media Server")

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/media/catalog/{filename}")
    async def get_catalog_media(filename: str) -> FileResponse:
        safe_name = Path(filename).name
        if safe_name != filename or ".." in filename:
            raise HTTPException(status_code=400, detail="Invalid filename")
        catalog_file = Path(settings.MEDIA_DIR) / "catalog" / safe_name
        if not catalog_file.is_file():
            raise HTTPException(status_code=404, detail="Catalog media not found")
        return FileResponse(catalog_file)

    @app.get("/media/{token}")
    async def get_media(token: str) -> FileResponse:
        try:
            post_id = verify_media_token(token, settings.MEDIA_SIGNING_SECRET)
        except InvalidMediaTokenError as exc:
            raise HTTPException(
                status_code=403,
                detail="Invalid or expired media token",
            ) from exc

        post = post_repo.get_post(post_id)
        if post is None or not post.get("media_path"):
            raise HTTPException(status_code=404, detail="Media post not found")

        media_path = Path(post["media_path"])
        if not media_path.is_file():
            raise HTTPException(status_code=404, detail="Media file not found")

        return FileResponse(media_path)

    @app.get("/oauth/threads/callback")
    async def threads_oauth_callback(code: str | None = None) -> dict[str, str]:
        if code is not None and on_oauth_code is not None:
            result = await on_oauth_code(code)
            return {"status": "ok", "message": result}
        if code is None:
            return {"status": "ok", "message": "No authorization code provided"}
        return {"status": "ok", "message": "Authorization code received"}

    return app

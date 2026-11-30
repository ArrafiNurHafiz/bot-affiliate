"""Facebook Page publishing via the Meta Graph API."""

import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)

GRAPH_API_URL = "https://graph.facebook.com/v21.0"


class FacebookGraphError(Exception):
    """Raised when a Graph API request to Facebook fails."""


async def publish_to_facebook(
    caption: str,
    published: bool = True,
    page_id: str | None = None,
    access_token: str | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Post ``caption`` to the Facebook Page feed and return post_id + url.

    Args:
        caption: Message text to post.
        published: False posts as unpublished (draft) via ``published=false``.
        page_id: Page ID; falls back to ``settings.FB_PAGE_ID`` when omitted.
        access_token: Page access token; falls back to ``settings.FB_PAGE_TOKEN``.
        http_client: Optional pre-configured httpx client (for tests).

    Returns:
        dict with keys ``post_id`` and ``url``.

    Raises:
        FacebookGraphError: on HTTP failure, Graph error payload, or missing config.
    """
    if page_id is None or access_token is None:
        # Lazy import so tests can inject credentials without loading Settings.
        from src.config import Settings

        settings = Settings()
        page_id = page_id or settings.FB_PAGE_ID
        access_token = access_token or settings.FB_PAGE_TOKEN

    if not page_id or not access_token:
        raise FacebookGraphError("FB_PAGE_ID / FB_PAGE_TOKEN belum dikonfigurasi")

    url = f"{GRAPH_API_URL}/{page_id}/feed"
    data: dict[str, Any] = {
        "message": caption,
        "access_token": access_token,
    }
    if not published:
        data["published"] = "false"

    if http_client is not None:
        response = await http_client.post(url, data=data)
    else:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(url, data=data)

    try:
        payload: dict[str, Any] = response.json()
    except ValueError as exc:
        raise FacebookGraphError(
            f"Invalid JSON response from Facebook Graph API (HTTP {response.status_code})"
        ) from exc

    if response.status_code >= 400 or "error" in payload:
        error_info = payload.get("error", payload)
        if isinstance(error_info, dict):
            message = error_info.get("message") or str(error_info)
            code = error_info.get("code", "?")
        else:
            message = str(error_info)
            code = "?"
        raise FacebookGraphError(
            f"Facebook Graph API error (HTTP {response.status_code}, code {code}): {message}"
        )

    post_id = str(payload.get("id", ""))
    if not post_id:
        raise FacebookGraphError(
            f"Facebook Graph API response missing post id: {payload!r}"
        )

    logger.info("Posted to Facebook page %s: post_id=%s", page_id, post_id)
    return {"post_id": post_id, "url": f"https://www.facebook.com/{post_id}"}

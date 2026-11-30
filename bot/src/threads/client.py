"""Async client for the Meta Threads Graph API."""

import asyncio
from typing import Any

import httpx


class ThreadsAPIError(Exception):
    """Raised when a Meta Threads API request or media container fails."""


class ThreadsClient:
    """Async client for publishing, insights, and OAuth token management on Threads."""

    BASE_URL = "https://graph.threads.net/v1.0"
    OAUTH_TOKEN_URL = "https://graph.threads.net/oauth/access_token"
    EXCHANGE_TOKEN_URL = "https://graph.threads.net/access_token"
    REFRESH_TOKEN_URL = "https://graph.threads.net/refresh_access_token"

    def __init__(
        self,
        http_client: httpx.AsyncClient | None = None,
        poll_interval_sec: float = 2.0,
        max_poll_attempts: int = 30,
    ) -> None:
        self._http_client = http_client
        self.poll_interval_sec = poll_interval_sec
        self.max_poll_attempts = max_poll_attempts

    async def _request(self, method: str, url: str, **kwargs: Any) -> dict[str, Any]:
        """Execute an HTTP request and return parsed JSON, raising ThreadsAPIError on failure."""
        if self._http_client is not None:
            response = await self._http_client.request(method, url, **kwargs)
        else:
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.request(method, url, **kwargs)

        try:
            payload = response.json()
        except ValueError as exc:
            raise ThreadsAPIError(
                f"Invalid JSON response from Threads API (HTTP {response.status_code})"
            ) from exc

        if response.status_code >= 400 or "error" in payload:
            error_info = payload.get("error", payload)
            if isinstance(error_info, dict):
                message = error_info.get("message") or str(error_info)
            else:
                message = str(error_info)
            raise ThreadsAPIError(f"Threads API error (HTTP {response.status_code}): {message}")

        return payload

    async def publish_media_post(
        self,
        user_id: str,
        access_token: str,
        media_type: str,
        media_url: str,
        caption: str,
        in_reply_to_post_id: str | None = None,
    ) -> dict[str, str]:
        """Create a media container, poll until finished, publish it, and fetch its permalink."""
        normalized_type = media_type.upper()
        url_field_map = {"IMAGE": "image_url", "VIDEO": "video_url"}
        if normalized_type != "TEXT" and normalized_type not in url_field_map:
            raise ThreadsAPIError(f"Unsupported media_type: {media_type}")

        form_data: dict[str, str] = {
            "media_type": normalized_type,
            "text": caption,
            "access_token": access_token,
        }
        if normalized_type in url_field_map:
            form_data[url_field_map[normalized_type]] = media_url
        if in_reply_to_post_id:
            # Reply/continuation thread: allowed for TEXT (and self-replies).
            form_data["in_reply_to_post_id"] = in_reply_to_post_id

        container_payload = await self._request(
            "POST",
            f"{self.BASE_URL}/{user_id}/threads",
            data=form_data,
        )
        container_id = str(container_payload["id"])

        for attempt in range(self.max_poll_attempts):
            status_payload = await self._request(
                "GET",
                f"{self.BASE_URL}/{container_id}",
                params={
                    "fields": "status,error_message",
                    "access_token": access_token,
                },
            )
            status = status_payload.get("status")
            if status == "FINISHED":
                break
            if status == "ERROR":
                err_msg = status_payload.get("error_message") or "Container processing failed"
                raise ThreadsAPIError(f"Threads container {container_id} error: {err_msg}")
            if attempt < self.max_poll_attempts - 1 and self.poll_interval_sec > 0:
                await asyncio.sleep(self.poll_interval_sec)
        else:
            raise ThreadsAPIError(
                f"Threads container {container_id} polling timed out after {self.max_poll_attempts} attempts"
            )

        publish_payload = await self._request(
            "POST",
            f"{self.BASE_URL}/{user_id}/threads_publish",
            data={
                "creation_id": container_id,
                "access_token": access_token,
            },
        )
        post_id = str(publish_payload["id"])

        permalink_payload = await self._request(
            "GET",
            f"{self.BASE_URL}/{post_id}",
            params={
                "fields": "id,permalink",
                "access_token": access_token,
            },
        )
        permalink = str(permalink_payload.get("permalink", ""))

        return {
            "container_id": container_id,
            "post_id": post_id,
            "permalink": permalink,
        }

    async def fetch_user_threads_with_insights(
        self,
        user_id: str,
        access_token: str,
        limit: int = 25,
    ) -> list[dict[str, Any]]:
        """Fetch recent user Threads posts and attach normalized engagement metrics."""
        threads_payload = await self._request(
            "GET",
            f"{self.BASE_URL}/{user_id}/threads",
            params={
                "fields": "id,media_type,text,timestamp",
                "limit": limit,
                "access_token": access_token,
            },
        )
        items = threads_payload.get("data", [])
        results: list[dict[str, Any]] = []

        for item in items:
            item_id = str(item["id"])
            insights_payload = await self._request(
                "GET",
                f"{self.BASE_URL}/{item_id}/insights",
                params={
                    "metric": "views,likes,replies,reposts,quotes",
                    "access_token": access_token,
                },
            )
            metrics = {
                "views": 0,
                "likes": 0,
                "replies": 0,
                "reposts": 0,
                "quotes": 0,
            }
            for metric_entry in insights_payload.get("data", []):
                name = metric_entry.get("name")
                values = metric_entry.get("values") or []
                if name in metrics and values:
                    metrics[name] = int(values[0].get("value", 0))

            results.append(
                {
                    "id": item_id,
                    "media_type": item.get("media_type", ""),
                    "text": item.get("text", ""),
                    "timestamp": item.get("timestamp", ""),
                    **metrics,
                }
            )

        return results

    async def fetch_own_username(self, access_token: str) -> str:
        """Return the account's own username (empty string on failure)."""
        try:
            payload = await self._request(
                "GET",
                f"{self.BASE_URL}/me",
                params={"fields": "username", "access_token": access_token},
            )
            return str(payload.get("username", ""))
        except ThreadsAPIError:
            return ""

    async def fetch_post_replies(
        self,
        post_id: str,
        access_token: str,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """Fetch replies to one of the account's own posts."""
        payload = await self._request(
            "GET",
            f"{self.BASE_URL}/{post_id}/replies",
            params={
                "fields": "id,text,timestamp,username",
                "limit": limit,
                "reverse": "false",
                "access_token": access_token,
            },
        )
        replies: list[dict[str, Any]] = []
        for item in payload.get("data", []):
            replies.append(
                {
                    "id": str(item.get("id", "")),
                    "text": str(item.get("text", "")),
                    "username": str(item.get("username", "")),
                    "timestamp": str(item.get("timestamp", "")),
                }
            )
        return replies

    async def exchange_code_for_long_lived_token(
        self,
        app_id: str,
        app_secret: str,
        redirect_uri: str,
        code: str,
    ) -> dict[str, Any]:
        """Exchange an OAuth authorization code for a short-lived and then long-lived token."""
        short_lived = await self._request(
            "POST",
            self.OAUTH_TOKEN_URL,
            data={
                "client_id": app_id,
                "client_secret": app_secret,
                "grant_type": "authorization_code",
                "redirect_uri": redirect_uri,
                "code": code,
            },
        )
        short_token = short_lived.get("access_token")
        if not short_token:
            raise ThreadsAPIError("Missing access_token in short-lived token response")

        return await self._request(
            "GET",
            self.EXCHANGE_TOKEN_URL,
            params={
                "grant_type": "th_exchange_token",
                "client_secret": app_secret,
                "access_token": short_token,
            },
        )

    async def refresh_long_lived_token(self, access_token: str) -> dict[str, Any]:
        """Refresh an existing long-lived Threads access token."""
        return await self._request(
            "GET",
            self.REFRESH_TOKEN_URL,
            params={
                "grant_type": "th_refresh_token",
                "access_token": access_token,
            },
        )

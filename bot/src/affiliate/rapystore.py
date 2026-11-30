"""RapyShop katalog affiliate API client (Shopee products).

Talks to the RapyShop Next.js deployment REST API (`/api/v1/*`) protected by
a Bearer BOT_API_KEY. See https://github.com/ArrafiNurHafiz/bot-affiliate.
"""

import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)

_SHOPEE_HOSTS = (
    "shopee.co.id",
    "s.shopee.co.id",
    "shope.ee",
    "shopee.com",
    "s.shopee.com",
)



def format_numbered_title(number: int, name: str | None = None) -> str:
    """Format product title as '#1' or '#1 - Product Name'."""
    clean = (name or "").strip()
    if clean and clean != "Produk Pilihan Shopee":
        if clean.startswith(f"#{number}"):
            return clean[:200]
        return f"#{number} - {clean}"[:200]
    return f"#{number}"


def extract_product_number(title: str) -> str:
    """Extract the catalog number from a title like '#1 - Kipas Mini' -> '1'."""
    import re
    m = re.search(r"#(\d+)", title or "")
    return m.group(1) if m else ""


class RapystoreError(Exception):
    """Raised when the RapyShop API request fails."""


def extract_shopee_url(text: str) -> str | None:
    """Return the first Shopee product link found in a Telegram message."""
    import re

    match = re.search(r"https?://[^\s<>\"']+", text or "")
    if not match:
        return None
    url = match.group(0).rstrip(").,;")
    try:
        from urllib.parse import urlparse

        host = urlparse(url).hostname or ""
    except ValueError:
        return None
    host = host.lower().removeprefix("www.")
    if any(host == h or host.endswith("." + h) for h in _SHOPEE_HOSTS):
        return url
    return None


class RapystoreClient:
    """Minimal async client for the RapyShop bot-ingestion REST API."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._http_client = http_client

    def is_configured(self) -> bool:
        return bool(self._base_url and self._api_key)

    async def _request(self, method: str, path: str, json_body: dict | None = None) -> dict[str, Any]:
        if not self.is_configured():
            raise RapystoreError("RapyShop API is not configured (RAPYSHOP_BASE_URL / RAPYSHOP_API_KEY)")
        url = f"{self._base_url}{path}"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        try:
            if self._http_client is not None:
                response = await self._http_client.request(method, url, json=json_body, headers=headers)
            else:
                async with httpx.AsyncClient(timeout=20.0) as client:
                    response = await client.request(method, url, json=json_body, headers=headers)
        except httpx.HTTPError as exc:
            raise RapystoreError(f"RapyShop request failed: {exc}") from exc
        try:
            payload = response.json()
        except ValueError as exc:
            raise RapystoreError(f"RapyShop invalid JSON (HTTP {response.status_code})") from exc
        if response.status_code >= 400 or payload.get("ok") is False:
            msg = payload.get("error") or f"HTTP {response.status_code}"
            raise RapystoreError(f"RapyShop API error: {msg}")
        return payload

    async def create_product(
        self,
        affiliate_url: str,
        category: str = "Umum",
        price_text: str | None = None,
        title: str | None = None,
        image_url: str | None = None,
        badge: str | None = None,
    ) -> dict[str, Any]:
        """Add a product to the katalog; RapyShop auto-resolves title/image."""
        body: dict[str, Any] = {"affiliateUrl": affiliate_url, "category": category}
        for key, value in (
            ("priceText", price_text),
            ("title", title),
            ("imageUrl", image_url),
            ("badge", badge),
        ):
            if value:
                body[key] = value
        payload = await self._request("POST", "/api/v1/products", body)
        data = payload.get("data") or {}
        if not data.get("id"):
            raise RapystoreError("RapyShop response missing product id")
        return data

    async def update_product(
        self,
        product_id: str,
        *,
        title: str | None = None,
        price_text: str | None = None,
        image_url: str | None = None,
        affiliate_url: str | None = None,
        category: str | None = None,
        badge: str | None = None,
    ) -> dict[str, Any]:
        """Update product metadata (title, priceText, imageUrl, affiliateUrl) on RapyShop."""
        body: dict[str, Any] = {}
        for key, value in (
            ("title", title),
            ("priceText", price_text),
            ("imageUrl", image_url),
            ("affiliateUrl", affiliate_url),
            ("category", category),
            ("badge", badge),
        ):
            if value:
                body[key] = value
        if not body:
            return {"id": product_id}
        payload = await self._request("PATCH", f"/api/v1/products/{product_id}", body)
        return payload.get("data") or {"id": product_id}

    async def upload_product_image(self, product_id: str, image_path: str) -> dict[str, Any]:
        """Upload a local image file to RapyShop PostgreSQL storage (/api/v1/products/{id}/image)."""
        import base64
        from pathlib import Path

        p = Path(image_path)
        raw = p.read_bytes()
        suffix = p.suffix.lower()
        mime = "image/png" if suffix == ".png" else ("image/webp" if suffix == ".webp" else "image/jpeg")
        payload = await self._request(
            "POST",
            f"/api/v1/products/{product_id}/image",
            {"dataBase64": base64.b64encode(raw).decode("ascii"), "mimeType": mime},
        )
        return payload.get("data") or {"id": product_id}

    async def preview(self, url: str) -> dict[str, Any]:
        """Resolve a Shopee link (title/image) without storing it."""
        payload = await self._request("POST", "/api/v1/preview", {"url": url})
        return payload.get("data") or {}

    async def next_product_number(self) -> int:
        """Return the next sequential product number (#1, #2, ...) in RapyShop."""
        import re
        items = await self.list_products(limit=100, offset=0)
        max_num = 0
        for item in items:
            m = re.search(r"#(\d+)", str(item.get("title") or ""))
            if m:
                max_num = max(max_num, int(m.group(1)))
        return max(max_num, len(items)) + 1

    async def list_products(self, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        """List products currently in the katalog (newest first)."""
        payload = await self._request(
            "GET", f"/api/v1/products?limit={limit}&offset={offset}"
        )
        data = payload.get("data") or {}
        items = data.get("items") if isinstance(data, dict) else data
        return items if isinstance(items, list) else []

    async def stats(self) -> dict[str, Any]:
        payload = await self._request("GET", "/api/v1/stats")
        return payload.get("data") or {}

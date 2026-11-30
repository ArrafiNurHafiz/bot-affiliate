"""Vision media analyzer using OpenAI-compatible multimodal chat completions."""

import asyncio
import base64
import json
from pathlib import Path

import httpx

_RETRY_STATUS_CODES = {403, 429, 502, 503, 504}

_VISION_PROMPT = (
    "Describe the visual content concisely for a social media copywriter. "
    "Include key objects, mood/style, any visible text, and relevant context."
)


class VisionAnalysisError(Exception):
    """Raised when vision analysis fails due to invalid input, HTTP, or parse errors."""


class VisionAnalyzer:
    """Analyzes images via an OpenAI-compatible /chat/completions endpoint."""

    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._api_key = api_key.strip()
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._http_client = http_client

    async def describe_media(self, image_paths: list[str]) -> str:
        """Return a concise visual description for one or more local image files."""
        if not self._api_key:
            raise VisionAnalysisError("Vision API key is missing.")
        if not image_paths:
            raise VisionAnalysisError("At least one image path is required.")

        content: list[dict] = [{"type": "text", "text": _VISION_PROMPT}]
        for raw_path in image_paths:
            path = Path(raw_path)
            try:
                raw_bytes = path.read_bytes()
            except OSError as exc:
                raise VisionAnalysisError(f"Failed to read image '{raw_path}': {exc}") from exc

            mime_type = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
            encoded = base64.b64encode(raw_bytes).decode("ascii")
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{mime_type};base64,{encoded}"},
                }
            )

        payload = {
            "model": self._model,
            "messages": [{"role": "user", "content": content}],
            "max_tokens": 1500,
        }
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        url = f"{self._base_url}/chat/completions"

        try:
            for attempt in range(4):
                req_payload = {**payload, "model": "stepfun/step-3.7-flash:free"} if (attempt >= 1 and payload.get("model") == "tencent/hy4-flash:free") else payload
                if self._http_client is not None:
                    response = await self._http_client.post(url, json=req_payload, headers=headers)
                else:
                    async with httpx.AsyncClient(timeout=60.0) as client:
                        response = await client.post(url, json=req_payload, headers=headers)
                if response.status_code in _RETRY_STATUS_CODES and attempt < 3:
                    await asyncio.sleep(1.5 * (2**attempt))
                    continue
                response.raise_for_status()
                data = response.json()
                break
        except (httpx.HTTPError, ValueError) as exc:
            raise VisionAnalysisError(f"Vision API request failed: {exc}") from exc

        try:
            msg = data["choices"][0]["message"]
            description = msg.get("content") or msg.get("reasoning_content") or ""
        except (KeyError, IndexError, TypeError) as exc:
            raise VisionAnalysisError("Unexpected response format from Vision API.") from exc

        if not isinstance(description, str) or not description.strip():
            raise VisionAnalysisError("Vision API returned an empty description.")

        return description.strip()

    async def describe_product(self, image_path: str) -> dict[str, str]:
        """Analyze a product photo/screenshot and extract title, price_text, and visual description."""
        if not self._api_key:
            raise VisionAnalysisError("Vision API key is missing.")
        path = Path(image_path)
        try:
            raw_bytes = path.read_bytes()
        except OSError as exc:
            raise VisionAnalysisError(f"Failed to read image '{image_path}': {exc}") from exc

        mime_type = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
        encoded = base64.b64encode(raw_bytes).decode("ascii")
        prompt = (
            "Analyze this product image (or Shopee screenshot) for an Indonesian Threads creator. "
            "Return ONLY a JSON object with keys: "
            "\"title\" (short natural Indonesian product name, 2-8 words, e.g. 'Kipas Angin Mini Portable'), "
            "\"price_text\" (visible price like 'Rp 49.000' or empty string if not visible), "
            "\"description\" (vivid 2-3 sentence description of the item's appearance, colors, "
            "features, and fun/relatable details visible in the photo)."
        )
        payload = {
            "model": self._model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{encoded}"}},
                    ],
                }
            ],
            "max_tokens": 1500,
        }
        headers = {"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"}
        url = f"{self._base_url}/chat/completions"
        try:
            for attempt in range(3):
                req_payload = {**payload, "model": "stepfun/step-3.7-flash:free"} if (attempt >= 1 and payload.get("model") == "tencent/hy4-flash:free") else payload
                if self._http_client is not None:
                    response = await self._http_client.post(url, json=req_payload, headers=headers)
                else:
                    async with httpx.AsyncClient(timeout=60.0) as client:
                        response = await client.post(url, json=req_payload, headers=headers)
                if response.status_code in _RETRY_STATUS_CODES and attempt < 2:
                    await asyncio.sleep(1.5 * (2**attempt))
                    continue
                response.raise_for_status()
                data = response.json()
                break
        except (httpx.HTTPError, ValueError) as exc:
            raise VisionAnalysisError(f"Vision API request failed: {exc}") from exc

        msg = data["choices"][0]["message"]
        raw = (msg.get("content") or msg.get("reasoning_content") or "").strip()
        if raw.startswith("```"):
            raw = raw.strip("`").lstrip("json").strip()
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return {
                    "title": str(parsed.get("title") or "").strip()[:200],
                    "price_text": str(parsed.get("price_text") or "").strip()[:40],
                    "description": str(parsed.get("description") or "").strip(),
                }
        except ValueError:
            pass
        return {"title": "", "price_text": "", "description": raw}

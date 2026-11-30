"""Tests for AI vision analysis and Nous Hermes copywriting modules."""

from datetime import datetime, timezone, timedelta
import json
from pathlib import Path

import httpx
import pytest

from src.ai.copywriter import CopywriterDraft, CopywriterError, NousCopywriter
from src.ai.vision import VisionAnalysisError, VisionAnalyzer

WIB = timezone(timedelta(hours=7))


@pytest.mark.asyncio
async def test_vision_analyzer_describe_media_success(tmp_path: Path) -> None:
    """Verify VisionAnalyzer base64-encodes images and parses chat completion response."""
    jpg_file = tmp_path / "photo.jpg"
    jpg_file.write_bytes(b"\xff\xd8\xff\xe0fake-jpeg")
    png_file = tmp_path / "diagram.png"
    png_file.write_bytes(b"\x89PNG\r\n\x1a\nfake-png")

    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("Authorization")
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": "A modern workspace with a laptop and architecture diagram."
                        }
                    }
                ]
            },
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        analyzer = VisionAnalyzer(
            api_key="test-vision-key",
            base_url="https://vision.example.com/v1/",
            model="gemini-2.0-flash",
            http_client=client,
        )
        result = await analyzer.describe_media([str(jpg_file), str(png_file)])

    assert result == "A modern workspace with a laptop and architecture diagram."
    assert captured["url"] == "https://vision.example.com/v1/chat/completions"
    assert captured["auth"] == "Bearer test-vision-key"
    assert captured["body"]["model"] == "gemini-2.0-flash"

    content = captured["body"]["messages"][0]["content"]
    image_urls = [item["image_url"]["url"] for item in content if item["type"] == "image_url"]
    assert len(image_urls) == 2
    assert image_urls[0].startswith("data:image/jpeg;base64,")
    assert image_urls[1].startswith("data:image/png;base64,")


@pytest.mark.asyncio
async def test_vision_analyzer_error_cases(tmp_path: Path) -> None:
    """Verify VisionAnalyzer raises VisionAnalysisError on invalid inputs and HTTP/parse errors."""
    img = tmp_path / "pic.jpg"
    img.write_bytes(b"abc")

    analyzer_no_key = VisionAnalyzer(
        api_key="",
        base_url="https://vision.example.com/v1",
        model="gemini-2.0-flash",
    )
    with pytest.raises(VisionAnalysisError):
        await analyzer_no_key.describe_media([str(img)])

    analyzer_ok_key = VisionAnalyzer(
        api_key="key",
        base_url="https://vision.example.com/v1",
        model="gemini-2.0-flash",
    )
    with pytest.raises(VisionAnalysisError):
        await analyzer_ok_key.describe_media([])

    def error_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "upstream failure"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(error_handler)) as client:
        analyzer_http_err = VisionAnalyzer(
            api_key="key",
            base_url="https://vision.example.com/v1",
            model="gemini-2.0-flash",
            http_client=client,
        )
        with pytest.raises(VisionAnalysisError):
            await analyzer_http_err.describe_media([str(img)])

    def bad_json_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"unexpected": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(bad_json_handler)) as client:
        analyzer_parse_err = VisionAnalyzer(
            api_key="key",
            base_url="https://vision.example.com/v1",
            model="gemini-2.0-flash",
            http_client=client,
        )
        with pytest.raises(VisionAnalysisError):
            await analyzer_parse_err.describe_media([str(img)])


@pytest.mark.asyncio
async def test_copywriter_generate_draft_success_and_fenced_json() -> None:
    """Verify NousCopywriter parses markdown-fenced JSON and returns CopywriterDraft."""
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("Authorization")
        captured["body"] = json.loads(request.content.decode("utf-8"))
        payload = {
            "caption": "Most teams ship slower because they skip observability. Here is our 3-step fix.",
            "recommended_time_wib": "2026-11-28 19:30",
            "reason": "Evening WIB commute window maximizes Threads views.",
            "hook_angle": "Contrarian engineering insight",
        }
        fenced = f"```json\n{json.dumps(payload)}\n```"
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": fenced}}]},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        writer = NousCopywriter(
            api_key="nous-key",
            base_url="https://openrouter.ai/api/v1",
            model="nousresearch/hermes-3-llama-3.1-405b:free",
            http_client=client,
        )
        draft = await writer.generate_draft(
            doc_text="Observability reduces MTTR by 40%.",
            visual_desc="A clean architecture diagram showing metrics flow.",
            insights_summary=[{"views": 1200, "likes": 45, "hour_wib": 19}],
            now_wib=datetime(2026, 11, 28, 16, 0, tzinfo=WIB),
        )

    assert isinstance(draft, CopywriterDraft)
    assert draft.caption == (
        "Most teams ship slower because they skip observability. Here is our 3-step fix."
    )
    assert draft.recommended_time_wib == "2026-11-28 19:30"
    assert draft.reason == "Evening WIB commute window maximizes Threads views."
    assert draft.hook_angle == "Contrarian engineering insight"
    assert captured["url"] == "https://openrouter.ai/api/v1/chat/completions"
    assert captured["auth"] == "Bearer nous-key"


@pytest.mark.asyncio
async def test_copywriter_truncates_caption_over_500_chars() -> None:
    """Verify captions longer than 500 characters are truncated cleanly with '...'."""
    long_caption = "A" * 540

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "caption": long_caption,
                                    "recommended_time_wib": "2026-11-28 20:00",
                                    "reason": "Peak engagement.",
                                    "hook_angle": "Direct story",
                                }
                            )
                        }
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        writer = NousCopywriter(
            api_key="nous-key",
            base_url="https://openrouter.ai/api/v1",
            model="nousresearch/hermes-3-llama-3.1-405b:free",
            http_client=client,
        )
        draft = await writer.generate_draft(
            doc_text="Brief text",
            visual_desc="Photo",
            insights_summary=[],
            now_wib=datetime(2026, 11, 28, 16, 0, tzinfo=WIB),
        )

    assert len(draft.caption) == 500
    assert draft.caption.endswith("...")
    assert draft.caption == ("A" * 497) + "..."


@pytest.mark.asyncio
async def test_copywriter_error_cases() -> None:
    """Verify NousCopywriter raises CopywriterError on HTTP or JSON parse failures."""

    def http_error_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(502, text="Bad Gateway")

    async with httpx.AsyncClient(transport=httpx.MockTransport(http_error_handler)) as client:
        writer = NousCopywriter(
            api_key="nous-key",
            base_url="https://openrouter.ai/api/v1",
            model="nousresearch/hermes-3-llama-3.1-405b:free",
            http_client=client,
        )
        with pytest.raises(CopywriterError):
            await writer.generate_draft(
                doc_text="Brief",
                visual_desc="Visual",
                insights_summary=[],
                now_wib=datetime(2026, 11, 28, 16, 0, tzinfo=WIB),
            )

    def bad_json_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "not valid json at all"}}]},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(bad_json_handler)) as client:
        writer = NousCopywriter(
            api_key="nous-key",
            base_url="https://openrouter.ai/api/v1",
            model="nousresearch/hermes-3-llama-3.1-405b:free",
            http_client=client,
        )
        with pytest.raises(CopywriterError):
            await writer.generate_draft(
                doc_text="Brief",
                visual_desc="Visual",
                insights_summary=[],
                now_wib=datetime(2026, 11, 28, 16, 0, tzinfo=WIB),
            )

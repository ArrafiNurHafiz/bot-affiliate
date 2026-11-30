"""Tests for Telegram bot middleware, time parsing, keyboards, and message formatting."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from aiogram.types import InlineKeyboardMarkup

from src.bot.handlers import (
    NewPostState,
    build_preview_keyboard,
    create_router,
    format_preview_message,
    parse_wib_time_input,
)
from src.bot.middleware import WhitelistMiddleware, is_authorized_user


WIB = ZoneInfo("Asia/Jakarta")


def test_is_authorized_user() -> None:
    """Verify user ID whitelist check handles matching, mismatching, and None IDs."""
    assert is_authorized_user(123456, 123456) is True
    assert is_authorized_user(999999, 123456) is False
    assert is_authorized_user(None, 123456) is False


@pytest.mark.asyncio
async def test_whitelist_middleware_allows_authorized_user() -> None:
    """Verify WhitelistMiddleware forwards events from the allowed user."""
    middleware = WhitelistMiddleware(allowed_user_id=42)
    called = False

    async def handler(event, data):
        nonlocal called
        called = True
        return "ok"

    event = SimpleNamespace(from_user=SimpleNamespace(id=42))
    result = await middleware(handler, event, {})

    assert called is True
    assert result == "ok"


@pytest.mark.asyncio
async def test_whitelist_middleware_blocks_unauthorized_user() -> None:
    """Verify WhitelistMiddleware drops events from unauthorized or missing users."""
    middleware = WhitelistMiddleware(allowed_user_id=42)
    called = False

    async def handler(event, data):
        nonlocal called
        called = True
        return "ok"

    unauthorized_event = SimpleNamespace(from_user=SimpleNamespace(id=99))
    result_unauth = await middleware(handler, unauthorized_event, {})
    assert called is False
    assert result_unauth is None

    no_user_event = SimpleNamespace(from_user=None)
    result_none = await middleware(handler, no_user_event, {})
    assert called is False
    assert result_none is None


def test_build_preview_keyboard() -> None:
    """Verify preview inline keyboard contains all 4 expected callback actions."""
    keyboard = build_preview_keyboard(post_id=17)
    assert isinstance(keyboard, InlineKeyboardMarkup)

    callbacks = [
        button.callback_data
        for row in keyboard.inline_keyboard
        for button in row
    ]
    assert callbacks == [
        "approve:17",
        "regen:17",
        "edittime:17",
        "editcap:17",
        "cancel:17",
    ]


def test_parse_wib_time_input_full_datetime() -> None:
    """Verify YYYY-MM-DD HH:MM in WIB converts accurately to UTC ISO-8601."""
    utc_iso = parse_wib_time_input("2026-11-28 19:30")
    parsed = datetime.fromisoformat(utc_iso)
    assert parsed.tzinfo == timezone.utc
    assert parsed == datetime(2026, 11, 28, 12, 30, tzinfo=timezone.utc)


def test_parse_wib_time_input_hh_mm_today_and_tomorrow() -> None:
    """Verify HH:MM resolves to today or tomorrow in Asia/Jakarta relative to now."""
    now_wib = datetime.now(WIB)

    future_wib = (now_wib + timedelta(hours=2)).replace(second=0, microsecond=0)
    if future_wib.date() == now_wib.date():
        future_iso = parse_wib_time_input(future_wib.strftime("%H:%M"))
        assert datetime.fromisoformat(future_iso) == future_wib.astimezone(timezone.utc)

    past_wib = (now_wib - timedelta(minutes=10)).replace(second=0, microsecond=0)
    if past_wib.date() == now_wib.date():
        past_iso = parse_wib_time_input(past_wib.strftime("%H:%M"))
        expected_tomorrow = (past_wib + timedelta(days=1)).astimezone(timezone.utc)
        assert datetime.fromisoformat(past_iso) == expected_tomorrow


@pytest.mark.parametrize(
    "bad_input",
    [
        "",
        "   ",
        "not-a-time",
        "2026-13-01 10:00",
        "2026-11-28 25:00",
        "24:00",
        "12:60",
        "9:30",
        "2026/11/28 19:30",
    ],
)
def test_parse_wib_time_input_invalid(bad_input: str) -> None:
    """Verify invalid WIB time strings raise ValueError."""
    with pytest.raises(ValueError):
        parse_wib_time_input(bad_input)


def test_format_preview_message() -> None:
    """Verify preview message includes caption, WIB time, hook angle, and reason."""
    draft = {
        "post_id": 5,
        "caption": "Shipped the new async pipeline today.",
        "recommended_time_wib": "2026-11-28 19:30 WIB",
        "scheduled_at_utc": "2026-11-28T12:30:00+00:00",
        "hook_angle": "behind-the-scenes",
        "reason": "Peak evening engagement for engineering stories.",
    }
    text = format_preview_message(draft)

    assert "Shipped the new async pipeline today." in text
    assert "2026-11-28 19:30 WIB" in text
    assert "behind-the-scenes" in text
    assert "Peak evening engagement for engineering stories." in text


def test_new_post_state_and_create_router() -> None:
    """Verify NewPostState fields and create_router returns an aiogram Router."""
    assert NewPostState.waiting_doc is not None
    assert NewPostState.waiting_media is not None
    assert NewPostState.waiting_custom_time is not None

    router = create_router(pipeline=object(), post_repo=object(), media_dir="media")
    assert router.name == "bot_handlers"


class _DummyMessage:
    def __init__(self, text: str = "") -> None:
        self.text = text
        self.replies: list[tuple[str, dict]] = []

    async def answer(self, text: str, **kwargs) -> None:
        self.replies.append((text, kwargs))


class _DummyState:
    async def clear(self) -> None:
        return None


class _DummyPostRepo:
    def list_published_between(self, start_utc: str, end_utc: str) -> list[dict]:
        return [{"id": 1}]

    def count_scheduled_in_range(self, start_utc: str, end_utc: str) -> int:
        return 1

    def list_scheduled_posts(self) -> list[dict]:
        return [
            {
                "id": 42,
                "media_type": "TEXT",
                "source_affiliate": 1,
                "scheduled_at_utc": "2026-11-30T13:00:00+00:00",
                "caption": "Promo headset wireless murah meriah buat WFH",
            }
        ]

    def get_hook_angle_performance(self, limit: int = 3) -> list[dict]:
        return [{"hook_angle": "problem-solution", "avg_views": 1250.0}]


class _DummyInsightsRepo:
    def get_top_hours_summary(self, limit: int = 5) -> list[dict]:
        return [{"hour_wib": 20, "avg_views": 1500.0, "post_count": 4}]


def _get_message_handler(router, command_name: str):
    for handler in router.message.handlers:
        for filt in handler.filters:
            commands = getattr(filt.callback, "commands", None)
            if commands and command_name in commands:
                return handler.callback
    raise AssertionError(f"Handler for /{command_name} not found")


@pytest.mark.asyncio
async def test_affiliate_mode_commands_ui() -> None:
    """Verify /start, /help, /quota, /queue, /stats render cleanly in affiliate mode."""
    router = create_router(
        pipeline=object(),
        post_repo=_DummyPostRepo(),
        media_dir="media",
        insights_repo=_DummyInsightsRepo(),
        daily_target=3,
        news_enabled=False,
        affiliate_enabled=True,
        buzzer_enabled=False,
    )
    state = _DummyState()

    start_msg = _DummyMessage("/start")
    await _get_message_handler(router, "start")(start_msg, state)
    start_text, start_kw = start_msg.replies[0]
    assert "Lyra — Threads Affiliate Bot" in start_text
    assert start_kw["parse_mode"] == "HTML"
    btn_texts = [b.text for row in start_kw["reply_markup"].inline_keyboard for b in row]
    assert "🛒 Tambah Produk Shopee" in btn_texts
    assert "🎯 Kuota" in btn_texts

    help_msg = _DummyMessage("/help")
    await _get_message_handler(router, "help")(help_msg)
    help_text, _ = help_msg.replies[0]
    assert "/produk" in help_text
    assert "/newpost" not in help_text
    assert "/abtest" not in help_text
    assert "/berita" not in help_text

    quota_msg = _DummyMessage("/quota")
    await _get_message_handler(router, "quota")(quota_msg)
    quota_text, _ = quota_msg.replies[0]
    assert "2/3" in quota_text
    assert "🟩" in quota_text
    assert "/produk" in quota_text

    queue_msg = _DummyMessage("/queue")
    await _get_message_handler(router, "queue")(queue_msg)
    queue_text, _ = queue_msg.replies[0]
    assert "#42" in queue_text
    assert "AFFILIATE" in queue_text

    stats_msg = _DummyMessage("/stats")
    await _get_message_handler(router, "stats")(stats_msg)
    stats_text, _ = stats_msg.replies[0]
    assert "🥇" in stats_text
    assert "20:00 WIB" in stats_text
    assert "problem-solution" in stats_text


def test_parse_produk_args() -> None:
    from src.bot.handlers import _parse_produk_args

    title, price = _parse_produk_args(
        "/produk https://s.shopee.co.id/abc | Headset TWS Pro | Rp 89.000",
        "https://s.shopee.co.id/abc",
    )
    assert title == "Headset TWS Pro"
    assert price == "Rp 89.000"

    title2, price2 = _parse_produk_args(
        "/produk https://s.shopee.co.id/abc",
        "https://s.shopee.co.id/abc",
    )
    assert title2 is None
    assert price2 is None


@pytest.mark.asyncio
async def test_pilih_lists_catalog_products() -> None:
    class _FakeRapyClient:
        async def list_products(self, limit: int = 60):
            return [
                {"id": "p1", "title": "#1 - Tumbler Lucu", "priceText": "Rp 40.000", "affiliateUrl": "https://s.shopee.co.id/1"},
                {"id": "p2", "title": "#2 - Kipas Mini", "priceText": "Rp 55.000", "affiliateUrl": "https://s.shopee.co.id/2"},
            ]

    class _FakePipeline:
        _rapystore_client = _FakeRapyClient()

    router = create_router(
        pipeline=_FakePipeline(),
        post_repo=_DummyPostRepo(),
        media_dir="media",
        affiliate_enabled=True,
        buzzer_enabled=False,
    )
    msg = _DummyMessage("/pilih")
    await _get_message_handler(router, "pilih")(msg, _DummyState())
    text, kw = msg.replies[0]
    assert "Pilih Produk dari Katalog (2 produk)" in text
    btns = [b for row in kw["reply_markup"].inline_keyboard for b in row]
    assert [b.callback_data for b in btns] == ["pick:p1", "pick:p2"]

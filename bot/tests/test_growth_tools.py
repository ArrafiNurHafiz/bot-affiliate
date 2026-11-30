"""Tests for growth tools v3: auto-reply boost, auto-followup threads,
hashtag optimizer, and posting velocity."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from src.db.repositories import InsightsRepository, PostRepository, TokenRepository
from src.db.schema import init_db
from src.scheduler.jobs import (
    run_posting_velocity,
    run_reply_boost,
)

_WIB = ZoneInfo("Asia/Jakarta")


class FakeSettings:
    AUTO_REPLY_ENABLED = True
    AUTO_REPLY_MAX = 3
    AUTO_FOLLOWUP_ENABLED = True
    AUTO_FOLLOWUP_COUNT = 2
    VELOCITY_ENABLED = True
    DAILY_POST_TARGET = 3
    TELEGRAM_ALLOWED_USER_ID = 999
    THREADS_USER_ID = "me"
    PUBLIC_BASE_URL = "https://example.com"
    MEDIA_SIGNING_SECRET = "secret"


class FakeClient:
    def __init__(self, replies=None, fail_publish=False):
        self.replies = replies or []
        self.published = []
        self.fail_publish = fail_publish

    async def fetch_own_username(self, token):
        return "me_account"

    async def fetch_post_replies(self, post_id, token, limit=20):
        return list(self.replies)

    async def publish_media_post(self, user_id, access_token, media_type, media_url,
                                 caption, in_reply_to_post_id=None):
        if self.fail_publish:
            raise RuntimeError("publish down")
        self.published.append(
            {
                "caption": caption,
                "in_reply_to_post_id": in_reply_to_post_id,
            }
        )
        return {
            "container_id": "c",
            "post_id": f"pub{len(self.published)}",
            "permalink": f"https://threads.net/p/{len(self.published)}",
        }


class FakeCopywriter:
    def __init__(self, fail_reply=False):
        self.fail_reply = fail_reply
        self.reply_calls = []
        self.followup_calls = []

    async def generate_auto_reply(self, post_caption, reply_text, reply_username, attempt_seed=0):
        self.reply_calls.append((post_caption, reply_text, reply_username, attempt_seed))
        if self.fail_reply:
            raise RuntimeError("ai down")
        return f"keren nih @{reply_username}, gimana pendapatmu?"

    async def generate_followup_threads(self, post_caption, doc_text="", count=1):
        self.followup_calls.append((post_caption, doc_text, count))
        return [f"lanjutan {i}" for i in range(count)]

    def fallback_reply(self, seed):
        return f"fallback {seed}"


class FakeTokenRepo:
    def __init__(self, has_token=True):
        self.has_token = has_token

    def get_token(self, provider):
        if not self.has_token:
            return None
        return {"access_token": "tok", "expires_at_utc": "2099-01-01T00:00:00+00:00"}


@pytest.fixture()
def db():
    conn = init_db(":memory:")
    yield conn
    conn.close()


def _published_post(post_repo, minutes_ago=38, threads_post_id="tp1", replies_hint=None):
    """Insert a PUBLISHED post sitting in the 30-45 min golden window."""
    post_id = post_repo.create_draft(
        telegram_chat_id=999,
        doc_filename="brief.txt",
        doc_summary="konten tes",
        media_path="",
        media_type="TEXT",
        media_description="",
    )
    past = (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat()
    post_repo.mark_scheduled(post_id, past)
    post_repo.mark_published(
        post_id=post_id,
        container_id="c1",
        threads_post_id=threads_post_id,
        permalink="https://threads.net/p/1",
    )
    return post_id


def _add_insight(insights_repo, threads_post_id, replies=1, views=100, caption="caption #tes"):
    insights_repo.upsert_metric(
        threads_post_id=threads_post_id,
        published_at_utc=(datetime.now(timezone.utc) - timedelta(minutes=38)).isoformat(),
        published_hour_wib=19,
        published_day_wib="Friday",
        media_type="TEXT",
        caption_snippet=caption,
        views=views,
        likes=0,
        replies=replies,
        reposts=0,
        quotes=0,
    )


class TestAutoReplyBoost:
    @pytest.mark.asyncio
    async def test_replies_to_external_replies_with_ai_text(self, db):
        post_repo = PostRepository(db)
        insights_repo = InsightsRepository(db)
        _published_post(post_repo, threads_post_id="tp1")
        _add_insight(insights_repo, "tp1", replies=1)

        client = FakeClient(
            replies=[
                {"id": "r1", "text": "keren bgt", "username": "other_user", "timestamp": ""},
                {"id": "r2", "text": "sendiri", "username": "me_account", "timestamp": ""},
            ]
        )
        cw = FakeCopywriter()
        notified = []

        await run_reply_boost(
            post_repo,
            lambda chat_id, text: _collect(notified, chat_id, text),
            token_repo=FakeTokenRepo(),
            threads_client=client,
            copywriter=cw,
            settings=FakeSettings(),
        )

        assert len(client.published) == 1
        pub = client.published[0]
        assert pub["in_reply_to_post_id"] == "r1"
        assert "pendapatmu" in pub["caption"]
        # Own reply skipped from AI generation
        assert cw.reply_calls[0][2] == "other_user"
        assert post_repo.get_post(1)["auto_replied"] == 1
        assert any("Auto-Reply Boost" in t for t in notified)

    @pytest.mark.asyncio
    async def test_falls_back_to_canned_reply_when_ai_fails(self, db):
        post_repo = PostRepository(db)
        insights_repo = InsightsRepository(db)
        _published_post(post_repo)
        _add_insight(insights_repo, "tp1", replies=1)

        client = FakeClient(replies=[{"id": "r1", "text": "wah", "username": "u", "timestamp": ""}])
        cw = FakeCopywriter(fail_reply=True)
        notified = []

        await run_reply_boost(
            post_repo,
            lambda chat_id, text: _collect(notified, chat_id, text),
            token_repo=FakeTokenRepo(),
            threads_client=client,
            copywriter=cw,
            settings=FakeSettings(),
        )

        assert client.published[0]["caption"] == "fallback 0"
        assert post_repo.get_post(1)["auto_replied"] == 1

    @pytest.mark.asyncio
    async def test_sends_reminder_when_no_replies(self, db):
        post_repo = PostRepository(db)
        insights_repo = InsightsRepository(db)
        _published_post(post_repo)
        _add_insight(insights_repo, "tp1", replies=0)

        client = FakeClient(replies=[])
        notified = []

        await run_reply_boost(
            post_repo,
            lambda chat_id, text: _collect(notified, chat_id, text),
            token_repo=FakeTokenRepo(),
            threads_client=client,
            copywriter=FakeCopywriter(),
            settings=FakeSettings(),
        )

        assert client.published == []
        assert any("Reply-Boost" in t and "belum ada reply" in t for t in notified)

    @pytest.mark.asyncio
    async def test_legacy_signature_still_reminds(self, db):
        post_repo = PostRepository(db)
        insights_repo = InsightsRepository(db)
        _published_post(post_repo)
        _add_insight(insights_repo, "tp1", replies=1)
        notified = []

        await run_reply_boost(post_repo, lambda c, t: _collect(notified, c, t))
        assert any("Reply-Boost" in t for t in notified)


class TestAutoFollowup:
    @pytest.mark.asyncio
    async def test_run_due_posts_publishes_chained_followups(self, db, tmp_path):
        """End-to-end: due post publishes, then followup threads chain as replies."""
        from src.scheduler.jobs import run_due_posts

        post_repo = PostRepository(db)
        token_repo = TokenRepository(db)
        token_repo.save_token("threads", "tok", "2099-01-01T00:00:00+00:00")
        post_id = post_repo.create_draft(
            telegram_chat_id=999,
            doc_filename="b.txt",
            doc_summary="doc",
            media_path="",
            media_type="TEXT",
            media_description="",
        )
        post_repo.mark_scheduled(
            post_id,
            (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat(),
        )

        client = FakeClient()
        cw = FakeCopywriter()
        notified = []

        await run_due_posts(
            post_repo=post_repo,
            token_repo=token_repo,
            threads_client=client,
            settings=FakeSettings(),
            notify_fn=lambda c, t: _collect(notified, c, t),
            copywriter=cw,
        )

        assert len(client.published) == 3  # 1 main + 2 followups
        main = client.published[0]
        assert main["in_reply_to_post_id"] is None
        assert client.published[1]["in_reply_to_post_id"] == "pub1"
        assert client.published[2]["in_reply_to_post_id"] == "pub2"
        assert cw.followup_calls[0][2] == 2
        assert post_repo.get_post(post_id)["followup_post_ids"] == "pub2,pub3"
        assert any("Auto-Followup" in t for t in notified)

    @pytest.mark.asyncio
    async def test_followup_failure_does_not_break_publish(self, db):
        from src.scheduler.jobs import run_due_posts

        post_repo = PostRepository(db)
        token_repo = TokenRepository(db)
        token_repo.save_token("threads", "tok", "2099-01-01T00:00:00+00:00")
        post_id = post_repo.create_draft(
            telegram_chat_id=999,
            doc_filename="b.txt",
            doc_summary="doc",
            media_path="",
            media_type="TEXT",
            media_description="",
        )
        post_repo.mark_scheduled(
            post_id,
            (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat(),
        )

        class BrokenCopywriter(FakeCopywriter):
            async def generate_followup_threads(self, *a, **kw):
                raise RuntimeError("ai down")

        notified = []
        await run_due_posts(
            post_repo=post_repo,
            token_repo=token_repo,
            threads_client=FakeClient(),
            settings=FakeSettings(),
            notify_fn=lambda c, t: _collect(notified, c, t),
            copywriter=BrokenCopywriter(),
        )
        assert post_repo.get_post(post_id)["status"] == "PUBLISHED"


class TestHashtagOptimizer:
    def test_get_hashtag_performance_groups_by_tag(self, db):
        insights = InsightsRepository(db)
        _add_insight(insights, "a", views=100, caption="post #kopi #pagi")
        _add_insight(insights, "b", views=300, caption="lagi #kopi")
        _add_insight(insights, "c", views=50, caption="soal #susu")

        perf = insights.get_hashtag_performance(limit=5)
        by_tag = {p["hashtag"]: p for p in perf}
        assert "#kopi" in by_tag
        assert by_tag["#kopi"]["avg_views"] == 200
        assert by_tag["#kopi"]["post_count"] == 2
        # Single-post hashtags are noise → excluded
        assert "#susu" not in by_tag and "#pagi" not in by_tag


class TestPostingVelocity:
    @pytest.mark.asyncio
    async def test_reschedules_offpeak_post_into_peak_slot(self, db):
        post_repo = PostRepository(db)
        insights = InsightsRepository(db)
        post_id = post_repo.create_draft(
            telegram_chat_id=999,
            doc_filename="b.txt",
            doc_summary="doc",
            media_path="",
            media_type="TEXT",
            media_description="",
        )
        now_utc = datetime.now(timezone.utc)
        post_repo.mark_scheduled(
            post_id, (now_utc + timedelta(hours=3)).isoformat()
        )
        # Heatmap: hour 20 WIB is the proven peak.
        insights.upsert_metric(
            threads_post_id="h1",
            published_at_utc="2026-11-20T13:00:00+00:00",
            published_hour_wib=20,
            published_day_wib="Friday",
            media_type="TEXT",
            caption_snippet="x",
            views=900,
            likes=0,
            replies=0,
            reposts=0,
            quotes=0,
        )
        notified = []

        await run_posting_velocity(
            post_repo,
            insights,
            FakeSettings(),
            lambda c, t: _collect(notified, c, t),
        )

        row = post_repo.get_post(post_id)
        resched_hour = datetime.fromisoformat(row["scheduled_at_utc"]).astimezone(_WIB).hour
        assert resched_hour == 20
        assert any("Posting Velocity" in t for t in notified)

    @pytest.mark.asyncio
    async def test_no_deficit_no_report(self, db):
        post_repo = PostRepository(db)
        insights = InsightsRepository(db)
        now_utc = datetime.now(timezone.utc)
        for i in range(3):
            pid = post_repo.create_draft(
                telegram_chat_id=999,
                doc_filename="b.txt",
                doc_summary="doc",
                media_path="",
                media_type="TEXT",
                media_description="",
            )
            post_repo.mark_scheduled(pid, (now_utc + timedelta(hours=2 + i)).isoformat())
        notified = []

        await run_posting_velocity(
            post_repo, insights, FakeSettings(), lambda c, t: _collect(notified, c, t)
        )
        assert notified == []


async def _collect(bucket, chat_id, text):
    bucket.append(text)

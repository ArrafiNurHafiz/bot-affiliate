"""Tests for the views-optimizer features: best-time engine, learning loop, auto-recycle."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from src.db.repositories import InsightsRepository, PostRepository
from src.db.schema import init_db
from src.scheduler.best_time import compute_best_slot_wib
from src.scheduler.jobs import run_insights_sync

_WIB = ZoneInfo("Asia/Jakarta")


@pytest.fixture()
def db():
    conn = init_db(":memory:")
    yield conn
    conn.close()


def _add_insight(insights_repo, threads_post_id, hour, views, replies=0):
    insights_repo.upsert_metric(
        threads_post_id=threads_post_id,
        published_at_utc="2026-11-20T10:00:00+00:00",
        published_hour_wib=hour,
        published_day_wib="Friday",
        media_type="IMAGE",
        caption_snippet="snippet",
        views=views,
        likes=1,
        replies=replies,
        reposts=0,
        quotes=0,
    )


class TestBestTimeEngine:
    def test_picks_hour_with_highest_avg_views(self):
        heatmap = [
            {"hour_wib": 21, "avg_views": 900.0, "post_count": 3},
            {"hour_wib": 8, "avg_views": 100.0, "post_count": 1},
        ]
        now = datetime(2026, 11, 28, 10, 0, tzinfo=_WIB)
        slot, note = compute_best_slot_wib(heatmap, now)
        assert slot.hour == 21
        assert "900" in note or "900" in f"{float(note.split()[-4])}" or "views" in note

    def test_returns_none_without_data(self):
        now = datetime(2026, 11, 28, 10, 0, tzinfo=_WIB)
        assert compute_best_slot_wib([], now) is None

    def test_respects_min_gap_and_avoid_slots(self):
        heatmap = [{"hour_wib": 21, "avg_views": 900.0, "post_count": 3}]
        now = datetime(2026, 11, 28, 10, 0, tzinfo=_WIB)
        taken = datetime(2026, 11, 28, 21, 0, tzinfo=_WIB)
        slot, _ = compute_best_slot_wib(heatmap, now, [taken])
        assert slot.date() != taken.date() or abs(slot - taken) >= timedelta(hours=2)

    def test_slot_is_in_future(self):
        heatmap = [{"hour_wib": 9, "avg_views": 50.0, "post_count": 1}]
        now = datetime(2026, 11, 28, 10, 0, tzinfo=_WIB)  # 09:00 already passed
        slot, _ = compute_best_slot_wib(heatmap, now)
        assert slot > now


class TestLearningLoopRepos:
    def test_hook_angle_performance_roundtrip(self, db):
        posts = PostRepository(db)
        insights = InsightsRepository(db)
        post_id = posts.create_draft(
            telegram_chat_id=1, doc_filename="f", doc_summary="s",
            media_path="", media_type="TEXT", media_description="",
        )
        posts.update_draft_ai(
            post_id=post_id, caption="c", scheduled_at_utc="2026-11-25T03:00:00+00:00",
            ai_reason="r", hook_angle="curiosity gap", virality_score=8,
        )
        posts.mark_published(post_id, "cid", "tpid-1", "http://x")
        _add_insight(insights, "tpid-1", hour=10, views=1200, replies=30)

        perf = posts.get_hook_angle_performance()
        assert len(perf) == 1
        assert perf[0]["hook_angle"] == "curiosity gap"
        assert perf[0]["avg_views"] == 1200.0

        candidates = posts.list_performance_report_candidates(min_age_hours=24)
        assert len(candidates) == 1
        assert candidates[0]["id"] == post_id
        assert candidates[0]["views"] == 1200

        posts.mark_perf_reported(post_id)
        assert posts.list_performance_report_candidates(min_age_hours=24) == []

    def test_recycle_candidates_and_dedupe(self, db):
        posts = PostRepository(db)
        insights = InsightsRepository(db)
        post_id = posts.create_draft(
            telegram_chat_id=1, doc_filename="f", doc_summary="body",
            media_path="", media_type="TEXT", media_description="",
        )
        posts.update_draft_ai(
            post_id=post_id, caption="c", scheduled_at_utc="2026-11-20T03:00:00+00:00",
            ai_reason="r", hook_angle="hot take", virality_score=9,
        )
        posts.mark_published(post_id, "cid", "tpid-9", "http://x")
        _add_insight(insights, "tpid-9", hour=19, views=800)

        cand = posts.list_recycle_candidates(min_views=500, min_age_days=3)
        assert len(cand) == 1 and cand[0]["id"] == post_id

        child_id = posts.create_draft(
            telegram_chat_id=1, doc_filename="f", doc_summary="body",
            media_path="", media_type="TEXT", media_description="",
            recycled_from=post_id,
        )
        assert posts.list_recycle_candidates(min_views=500, min_age_days=3) == []

    def test_new_schema_columns_exist(self, db):
        cols = {r[1] for r in db.execute("PRAGMA table_info(posts)").fetchall()}
        assert {"hook_angle", "virality_score", "perf_reported", "recycled_from"} <= cols


class TestNicheScouter:
    def test_parse_posts_from_markdown(self):
        from src.ai.niche_scouter import parse_posts_from_markdown
        md = open("/tmp/t3.md", encoding="utf-8").read()
        posts = parse_posts_from_markdown("nasa", md)
        assert len(posts) >= 3
        assert all(p.popularity > 0 and len(p.text) > 30 for p in posts)
        assert all("Image" not in p.text[:20] for p in posts)

    def test_upsert_and_keyword_ranking(self, db):
        from src.db.repositories import NicheTrendsRepository
        repo = NicheTrendsRepository(db)
        repo.upsert_trend("a", "tips foto HP malam hari", 900)
        repo.upsert_trend("b", "reseptronik kopi susu enak", 90000)
        repo.upsert_trend("c", "cara foto HP dengan cahaya jendela", 100)
        top = repo.get_trending_hooks(limit=3, niche_keywords=["foto HP"])
        assert top[0]["source_username"] in ("a", "c")

    @pytest.mark.asyncio
    async def test_scout_all_accounts_recovers_from_error(self):
        from src.ai.niche_scouter import scout_all_accounts
        posts = await scout_all_accounts(["nonexistent-xyz-12345"], min_popularity=1, limit_per_account=1)
        assert isinstance(posts, list)

    def test_slugify_tag(self):
        from src.ai.niche_scouter import slugify_tag
        assert slugify_tag("Foto HP") == "fotohp"
        assert slugify_tag("Mobile-Photography!") == "mobilephotography"

    def test_derive_keywords_from_brief(self):
        from src.ai.niche_scouter import derive_keywords_from_brief
        brief = "Brief promo kelas #FotografiHP. Belajar komposisi dan lighting untuk fotografi smartphone. fotografi itu seru."
        keywords = derive_keywords_from_brief(brief)
        assert keywords and any("fotografi" in k for k in keywords)

    @pytest.mark.asyncio
    async def test_fetch_tag_posts_live(self):
        from src.ai.niche_scouter import fetch_tag_posts
        posts = await fetch_tag_posts("fotografi", min_popularity=1, limit=3)
        assert isinstance(posts, list)
        if posts:
            assert posts[0].popularity >= 1 and len(posts[0].text) > 30


class TestDailyConsistency:
    def test_published_between_and_quota_count(self, db):
        from src.scheduler.jobs import _wib_day_bounds
        posts = PostRepository(db)
        start_utc, end_utc, label = _wib_day_bounds(datetime.now(timezone.utc) + timedelta(days=1))
        assert label
        pid = posts.create_draft(
            telegram_chat_id=1, doc_filename="f", doc_summary="s",
            media_path="", media_type="TEXT", media_description="",
        )
        tomorrow = (datetime.now(timezone.utc) + timedelta(days=1, hours=2)).isoformat()
        posts.update_draft_ai(post_id=pid, caption="c", scheduled_at_utc=tomorrow, ai_reason="r")
        posts.mark_published(pid, "cid", "tpid-x", "http://x")
        found = posts.list_published_between(start_utc, end_utc)
        assert len(found) == 1 and found[0]["id"] == pid
        assert posts.count_scheduled_in_range(start_utc, end_utc) == 0

    @pytest.mark.asyncio
    async def test_daily_evaluation_report(self, db):
        from src.scheduler.jobs import run_daily_evaluation

        posts = PostRepository(db)
        insights = InsightsRepository(db)
        pid = posts.create_draft(
            telegram_chat_id=99, doc_filename="f", doc_summary="s",
            media_path="", media_type="TEXT", media_description="",
        )
        now_utc = datetime.now(timezone.utc).isoformat()
        posts.update_draft_ai(post_id=pid, caption="c", scheduled_at_utc=now_utc, ai_reason="r", hook_angle="curiosity")
        posts.mark_published(pid, "cid", "tpid-d", "http://x")
        _add_insight(insights, "tpid-d", hour=20, views=850, replies=11)

        class FakeSettings:
            THREADS_USER_ID = "u"
            TELEGRAM_ALLOWED_USER_ID = 99
            DAILY_POST_TARGET = 3
            DAILY_REPORT_HOUR_WIB = 21

        sent = []

        async def notify(chat_id, text):
            sent.append((chat_id, text))

        await run_daily_evaluation(posts, insights, FakeSettings(), notify)
        assert len(sent) == 1
        text = sent[0][1]
        assert "Evaluasi Harian" in text and "1/3" in text and "850" in text


class TestEngagementSuite:
    def test_ab_group_roundtrip(self, db):
        posts = PostRepository(db)
        insights = InsightsRepository(db)
        ids = []
        for i in range(2):
            pid = posts.create_draft(
                telegram_chat_id=5, doc_filename="f", doc_summary="s",
                media_path="", media_type="TEXT", media_description="",
            )
            posts.update_draft_ai(post_id=pid, caption=f"c{i}", scheduled_at_utc="2026-01-01T00:00:00+00:00", ai_reason="r", hook_angle=f"hook-{i}")
            posts.mark_published(pid, "cid", f"tpid-ab{i}", "http://x")
            _add_insight(insights, f"tpid-ab{i}", hour=20, views=100 + i * 500)
            ids.append(pid)
        posts.set_ab_group(ids, "AB-test1")
        groups = posts.list_ab_pair_candidates(min_age_hours=24)
        assert len(groups) == 1 and groups[0]["group"] == "AB-test1"
        assert groups[0]["posts"][0]["id"] == ids[1]  # higher views first
        posts.mark_ab_reported(ids)
        assert posts.list_ab_pair_candidates(min_age_hours=24) == []

    def test_update_caption_guard(self, db):
        posts = PostRepository(db)
        pid = posts.create_draft(
            telegram_chat_id=1, doc_filename="f", doc_summary="s",
            media_path="", media_type="TEXT", media_description="",
        )
        posts.update_draft_ai(post_id=pid, caption="old", scheduled_at_utc="2026-01-01T00:00:00+00:00", ai_reason="r")
        assert posts.update_caption(pid, "new caption") is True
        assert posts.get_post(pid)["caption"] == "new caption"
        posts.mark_published(pid, "cid", "tp", "http://x")
        assert posts.update_caption(pid, "nope") is False

    def test_reply_boost_candidates_window(self, db):
        posts = PostRepository(db)
        insights = InsightsRepository(db)
        now = datetime.now(timezone.utc)
        pid = posts.create_draft(
            telegram_chat_id=1, doc_filename="f", doc_summary="s",
            media_path="", media_type="TEXT", media_description="",
        )
        posts.update_draft_ai(post_id=pid, caption="c", scheduled_at_utc=(now - timedelta(minutes=35)).isoformat(), ai_reason="r")
        posts.mark_published(pid, "cid", "tpid-rb", "http://x")
        _add_insight(insights, "tpid-rb", hour=20, views=50, replies=1)
        candidates = posts.list_reply_boost_candidates()
        assert len(candidates) == 1 and candidates[0]["id"] == pid

    @pytest.mark.asyncio
    async def test_ab_evaluation_reports_winner(self, db):
        from src.scheduler.jobs import run_ab_evaluation
        posts = PostRepository(db)
        insights = InsightsRepository(db)
        ids = []
        for i in range(2):
            pid = posts.create_draft(
                telegram_chat_id=7, doc_filename="f", doc_summary="s",
                media_path="", media_type="TEXT", media_description="",
            )
            posts.update_draft_ai(post_id=pid, caption=f"c{i}", scheduled_at_utc="2026-01-01T00:00:00+00:00", ai_reason="r", hook_angle=f"hook-{i}")
            posts.mark_published(pid, "cid", f"tpid-abe{i}", "http://x")
            _add_insight(insights, f"tpid-abe{i}", hour=20, views=200 * (2 - i))
            ids.append(pid)
        posts.set_ab_group(ids, "AB-eval")

        sent = []

        async def notify(chat_id, text):
            sent.append(text)

        await run_ab_evaluation(posts, notify)
        assert len(sent) == 1
        assert "Hasil A/B Test" in sent[0] and "hook-1" in sent[0]
        assert posts.list_ab_pair_candidates(min_age_hours=24) == []

    @pytest.mark.asyncio
    async def test_weekly_dashboard_compares_weeks(self, db):
        from src.scheduler.jobs import run_weekly_dashboard
        posts = PostRepository(db)
        insights = InsightsRepository(db)
        now = datetime.now(timezone.utc)
        for days_ago, views, tpid in ((1, 900, "w1a"), (3, 400, "w1b"), (9, 500, "w0a")):
            pid = posts.create_draft(
                telegram_chat_id=1, doc_filename="f", doc_summary="s",
                media_path="", media_type="TEXT", media_description="",
            )
            posts.update_draft_ai(post_id=pid, caption="c", scheduled_at_utc=(now - timedelta(days=days_ago)).isoformat(), ai_reason="r")
            posts.mark_published(pid, "cid", tpid, "http://x")
            _add_insight(insights, tpid, hour=20, views=views)

        class FakeSettings:
            THREADS_USER_ID = "u"
            TELEGRAM_ALLOWED_USER_ID = 1
            DAILY_POST_TARGET = 3

        sent = []

        async def notify(chat_id, text):
            sent.append(text)

        await run_weekly_dashboard(posts, notify, FakeSettings)
        assert len(sent) == 1
        assert "Dashboard Mingguan" in sent[0] and "+800" in sent[0]

    def test_new_schema_ab_columns(self, db):
        cols = {r[1] for r in db.execute("PRAGMA table_info(posts)").fetchall()}
        assert {"ab_group", "ab_reported"} <= cols


class TestBriefCompliance:
    def test_extract_required_tokens(self):
        from src.ai.copywriter import extract_required_tokens
        doc = (
            "KAMPANYE TRYBUZZER\n"
            "Objective: Promosi produk X.\n"
            "Hashtag: #TryBuzzer #KelasX\n"
            "Tag: tag @partner_official di caption\n"
            "WAJIB kata: 'foto HP'\n"
            "Contoh Postingan (TIDAK UNTUK DIPAKAI):\n"
            "seru bgt #ContohSalah @contohsalah\n"
        )
        tokens = extract_required_tokens(doc)
        assert "#TryBuzzer" in tokens and "#KelasX" in tokens
        assert "@partner_official" in tokens
        assert "#ContohSalah" not in tokens and "@contohsalah" not in tokens

    def test_extract_no_tokens_when_brief_has_none(self):
        from src.ai.copywriter import extract_required_tokens
        assert extract_required_tokens("Hashtag: -\nTag: tidak perlu\nTulis santai.") == []

    def test_force_append_tokens_respects_limit(self):
        from src.ai.copywriter import CopywriterDraft, _force_append_tokens
        draft = CopywriterDraft(
            caption="x" * 490, recommended_time_wib="t", reason="r", hook_angle="h",
        )
        fixed = _force_append_tokens(draft, ["#TryBuzzer"])
        assert fixed.caption.endswith("#TryBuzzer")
        assert len(fixed.caption) <= 500


class TestPerfReportNotification:
    @pytest.mark.asyncio
    async def test_insights_sync_sends_perf_report(self, db, monkeypatch):
        posts = PostRepository(db)
        insights = InsightsRepository(db)
        post_id = posts.create_draft(
            telegram_chat_id=77, doc_filename="f", doc_summary="s",
            media_path="", media_type="TEXT", media_description="",
        )
        posts.update_draft_ai(
            post_id=post_id, caption="c", scheduled_at_utc="2026-01-01T00:00:00+00:00",
            ai_reason="r", hook_angle="curiosity", virality_score=7,
        )
        posts.mark_published(post_id, "cid", "tpid-77", "http://permalink")
        _add_insight(insights, "tpid-77", hour=20, views=1500, replies=12)

        sent = []

        async def notify(chat_id, text):
            sent.append((chat_id, text))

        class FakeClient:
            async def fetch_user_threads_with_insights(self, user_id, access_token):
                return []

        class FakeSettings:
            THREADS_USER_ID = "u"
            TELEGRAM_ALLOWED_USER_ID = 77

        class FakeTokenRepo:
            def get_token(self, provider):
                return {"access_token": "tok", "expires_at_utc": "", "updated_at_utc": ""}

        await run_insights_sync(
            insights, FakeTokenRepo(), FakeClient(), FakeSettings(),
            post_repo=posts, notify_fn=notify, milestone_views=10000,
        )
        assert any("Laporan Performa Post" in text for _, text in sent)
        assert posts.list_performance_report_candidates(min_age_hours=24) == []

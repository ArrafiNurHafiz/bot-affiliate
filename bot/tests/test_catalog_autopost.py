"""Tests for the catalog autopilot: periodic auto-posting of katalog products."""

from datetime import datetime, timedelta, timezone

import httpx
from zoneinfo import ZoneInfo

import pytest

from src.affiliate.rapystore import RapystoreClient
from src.db.repositories import (
    AffiliateProductRepository,
    InsightsRepository,
    PostRepository,
)
from src.db.schema import init_db
from src.scheduler.jobs import run_catalog_autopost


class FakeSettings:
    AUTO_CATALOG_POST_ENABLED = True
    AUTO_CATALOG_POST_MAX_PER_DAY = 4
    AUTO_CATALOG_POST_MIN_GAP_MINUTES = 120
    AUTO_CATALOG_POST_REPEAT_DAYS = 7
    TELEGRAM_ALLOWED_USER_ID = 999
    DAILY_POST_TARGET = 3


class FakeRapystore:
    def __init__(self, products, previews=None):
        self.products = products
        self.previews = previews or {}
        self.created = []

    def is_configured(self):
        return True

    async def list_products(self, limit=100):
        return self.products

    async def preview(self, url):
        data = self.previews.get(url)
        if data is None:
            raise RuntimeError("preview down")
        return data

    async def create_product(self, url, **kw):
        self.created.append(url)
        return {"id": "p1", "title": "T"}


class FakePipeline:
    def __init__(self, post_repo):
        self.post_repo = post_repo
        self.calls = []

    async def create_affiliate_draft(self, chat_id, affiliate_url, product):
        self.calls.append((chat_id, affiliate_url, product))
        post_id = self.post_repo.create_draft(
            telegram_chat_id=chat_id,
            doc_filename="affiliate_test.txt",
            doc_summary=f"PRODUCT_TITLE: {product.get('title')}",
            media_path="",
            media_type="TEXT",
            media_description="",
            source_affiliate=1,
        )
        return {
            "post_id": post_id,
            "caption": "caption produk",
            "recommended_time_wib": "2026-12-01 11:00",
            "scheduled_at_utc": datetime(2026, 12, 1, 4, 0, tzinfo=timezone.utc).isoformat(),
            "hook_angle": "affiliate product pitch",
            "reason": "Affiliate",
        }


async def _collect(bucket, chat_id, text):
    bucket.append(text)


@pytest.fixture()
def db():
    conn = init_db(":memory:")
    yield conn
    conn.close()


PRODUCT = {
    "id": "prod1",
    "title": "Sepatu Keren",
    "affiliateUrl": "https://s.shopee.co.id/abc",
    "priceText": "Rp 99.000",
}
ALIVE_PREVIEW = {"resolvedUrl": "https://shopee.co.id/a/b-i.1.2", "title": "Sepatu", "imageUrl": None}
DEAD_PREVIEW = {"resolvedUrl": "https://shope.ee/error_page", "title": "", "imageUrl": None}


async def _noop_notify(chat_id, text):
    pass


class TestCatalogAutopost:
    @pytest.mark.asyncio
    async def test_posts_verified_product_autopilot(self, db):
        post_repo = PostRepository(db)
        pipeline = FakePipeline(post_repo)
        rs = FakeRapystore([PRODUCT], {PRODUCT["affiliateUrl"]: ALIVE_PREVIEW})
        notified = []

        await run_catalog_autopost(
            post_repo, InsightsRepository(db), AffiliateProductRepository(db),
            rs, pipeline, FakeSettings(),
            lambda c, t: _collect(notified, c, t),
        )

        assert len(pipeline.calls) == 1
        scheduled = post_repo.list_scheduled_posts()
        assert len(scheduled) == 1
        post = post_repo.get_post(scheduled[0]["id"])
        assert post["status"] == "SCHEDULED"  # autopilot: no manual approval
        assert post["source_affiliate"] == 1
        state = AffiliateProductRepository(db).get("prod1")
        assert state["state"] == "posted"
        assert any("Auto-Post Katalog" in t for t in notified)

    @pytest.mark.asyncio
    async def test_skips_dead_product_and_marks_dead(self, db):
        post_repo = PostRepository(db)
        pipeline = FakePipeline(post_repo)
        rs = FakeRapystore([PRODUCT], {PRODUCT["affiliateUrl"]: DEAD_PREVIEW})
        notified = []

        await run_catalog_autopost(
            post_repo, InsightsRepository(db), AffiliateProductRepository(db),
            rs, pipeline, FakeSettings(),
            lambda c, t: _collect(notified, c, t),
        )

        assert pipeline.calls == []
        assert AffiliateProductRepository(db).get("prod1")["state"] == "dead"
        assert any("linknya sudah mati" in t for t in notified)

    @pytest.mark.asyncio
    async def test_respects_repeat_window(self, db):
        post_repo = PostRepository(db)
        affiliate_repo = AffiliateProductRepository(db)
        affiliate_repo.set_state("prod1", "posted")  # just posted
        pipeline = FakePipeline(post_repo)
        rs = FakeRapystore([PRODUCT], {PRODUCT["affiliateUrl"]: ALIVE_PREVIEW})
        notified = []

        await run_catalog_autopost(
            post_repo, InsightsRepository(db), affiliate_repo,
            rs, pipeline, FakeSettings(),
            lambda c, t: _collect(notified, c, t),
        )
        assert pipeline.calls == []

    @pytest.mark.asyncio
    async def test_dead_state_skips_preview(self, db):
        post_repo = PostRepository(db)
        affiliate_repo = AffiliateProductRepository(db)
        affiliate_repo.set_state("prod1", "dead")
        pipeline = FakePipeline(post_repo)

        class BoomRapystore(FakeRapystore):
            async def preview(self, url):
                raise AssertionError("dead products must not be re-checked")

        await run_catalog_autopost(
            post_repo, InsightsRepository(db), affiliate_repo,
            BoomRapystore([PRODUCT]), pipeline, FakeSettings(), _noop_notify,
        )
        assert pipeline.calls == []

    @pytest.mark.asyncio
    async def test_daily_cap_blocks(self, db):
        post_repo = PostRepository(db)
        now = datetime.now(timezone.utc)
        for i in range(4):
            pid = post_repo.create_draft(
                telegram_chat_id=999, doc_filename="b", doc_summary="d",
                media_path="", media_type="TEXT", media_description="",
                source_affiliate=1,
            )
            post_repo.mark_scheduled(pid, (now + timedelta(hours=i + 1)).isoformat())
        pipeline = FakePipeline(post_repo)
        rs = FakeRapystore([PRODUCT], {PRODUCT["affiliateUrl"]: ALIVE_PREVIEW})
        notified = []

        await run_catalog_autopost(
            post_repo, InsightsRepository(db), AffiliateProductRepository(db),
            rs, pipeline, FakeSettings(),
            lambda c, t: _collect(notified, c, t),
        )
        assert pipeline.calls == []

    @pytest.mark.asyncio
    async def test_rapystore_error_marks_dead_and_continues(self, db):
        post_repo = PostRepository(db)
        p2 = {**PRODUCT, "id": "prod2", "title": "Produk Dua",
              "affiliateUrl": "https://s.shopee.co.id/def"}
        rs = FakeRapystore(
            [PRODUCT, p2],
            {p2["affiliateUrl"]: ALIVE_PREVIEW},  # prod1 preview raises
        )
        pipeline = FakePipeline(post_repo)
        notified = []

        await run_catalog_autopost(
            post_repo, InsightsRepository(db), AffiliateProductRepository(db),
            rs, pipeline, FakeSettings(),
            lambda c, t: _collect(notified, c, t),
        )

        assert len(pipeline.calls) == 1
        assert pipeline.calls[0][2]["id"] == "prod2"
        repo = AffiliateProductRepository(db)
        assert repo.get("prod1")["state"] == "dead"
        assert repo.get("prod2")["state"] == "posted"


def test_rapystore_list_products_shape():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"ok": True, "data": {"items": [{"id": "x"}], "total": 1}}
        )

    client = RapystoreClient(
        "https://shop.example.com", "k",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    import asyncio

    items = asyncio.run(client.list_products())
    assert items == [{"id": "x"}]

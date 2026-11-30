"""Tests for the affiliate mode: RapyShop client, /produk pipeline, URL extraction."""

import httpx
import pytest

from src.affiliate.rapystore import RapystoreClient, RapystoreError, extract_shopee_url
from src.ai.copywriter import NousCopywriter
from src.db.repositories import PostRepository
from src.db.schema import init_db
from src.pipeline.service import ContentPipeline


class TestExtractShopeeUrl:
    def test_extracts_shortlink(self):
        assert (
            extract_shopee_url("cek ini https://s.shopee.co.id/abc123 bagus")
            == "https://s.shopee.co.id/abc123"
        )

    def test_accepts_shopee_domains(self):
        assert extract_shopee_url("https://shopee.co.id/a/b-i.1.2") is not None
        assert extract_shopee_url("https://shope.ee/XXXX") is not None

    def test_rejects_non_shopee(self):
        assert extract_shopee_url("https://tokopedia.com/abc") is None
        assert extract_shopee_url("no link here") is None


class TestRapystoreClient:
    @pytest.mark.asyncio
    async def test_create_product_success(self):
        def handler(request: httpx.Request) -> httpx.Response:
            assert request.headers["Authorization"] == "Bearer key123"
            assert b"s.shopee.co.id" in request.content
            return httpx.Response(
                200,
                json={"ok": True, "data": {"id": "prod1", "title": "Sepatu Keren"}},
            )

        client = RapystoreClient(
            "https://shop.example.com/", "key123", http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
        )
        data = await client.create_product("https://s.shopee.co.id/abc123")
        assert data["id"] == "prod1"

    @pytest.mark.asyncio
    async def test_auth_error_raises(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(401, json={"ok": False, "error": "Unauthorized API key."})

        client = RapystoreClient(
            "https://shop.example.com", "wrong", http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
        )
        with pytest.raises(RapystoreError):
            await client.create_product("https://s.shopee.co.id/abc123")

    @pytest.mark.asyncio
    async def test_unconfigured_raises(self):
        client = RapystoreClient("", "")
        with pytest.raises(RapystoreError):
            await client.create_product("https://s.shopee.co.id/abc123")


class FakeCopywriter:
    def __init__(self):
        self.calls = []

    async def generate_affiliate_caption(self, product_title, price_text="", catalog_url="", **kwargs):
        self.calls.append((product_title, price_text, catalog_url, kwargs))
        caption = f"Hook {product_title}!"
        if catalog_url:
            caption += f"\n{catalog_url}"
        return caption, "affiliate product pitch"


class FakeVision:
    async def describe_media(self, paths):
        return "(no media)"


@pytest.fixture()
def db():
    conn = init_db(":memory:")
    yield conn
    conn.close()


def _pipeline(db, catalog_base="https://shop.example.com"):
    return ContentPipeline(
        post_repo=PostRepository(db),
        insights_repo=__import__("src.db.repositories", fromlist=["InsightsRepository"]).InsightsRepository(db),
        vision_analyzer=FakeVision(),
        copywriter=FakeCopywriter(),
        frames_temp_dir="/tmp/frames",
        rapystore_base_url=catalog_base,
    )


class TestAffiliatePipeline:
    @pytest.mark.asyncio
    async def test_create_affiliate_draft(self, db):
        pipeline = _pipeline(db)
        post_repo = PostRepository(db)

        draft = await pipeline.create_affiliate_draft(
            chat_id=999,
            affiliate_url="https://s.shopee.co.id/abc123",
            product={"id": "prod1", "title": "Sepatu Keren", "priceText": "Rp 99.000"},
        )

        post = post_repo.get_post(draft["post_id"])
        assert post["source_affiliate"] == 1
        assert post["status"] == "PENDING_APPROVAL"
        assert post["scheduled_at_utc"]
        assert "Sepatu Keren" in post["doc_summary"]
        assert "https://shop.example.com/go/prod1" in post["doc_summary"]
        assert "https://shop.example.com/go/prod1" in post["caption"]
        assert post["hook_angle"] == "affiliate product pitch"

    @pytest.mark.asyncio
    async def test_regenerate_keeps_affiliate_prompt(self, db):
        pipeline = _pipeline(db)
        post_repo = PostRepository(db)
        draft = await pipeline.create_affiliate_draft(
            chat_id=999,
            affiliate_url="https://s.shopee.co.id/abc123",
            product={"id": "prod1", "title": "Sepatu Keren"},
        )
        cw = pipeline._copywriter
        cw.calls.clear()

        regenerated = await pipeline.regenerate_draft(draft["post_id"])
        assert regenerated["post_id"] == draft["post_id"]
        assert len(cw.calls) == 1  # affiliate caption path, not the buzzer prompt
        assert "Sepatu Keren" in cw.calls[0][0]

    @pytest.mark.asyncio
    async def test_regenerate_buzzer_draft_untouched(self, db):
        pipeline = _pipeline(db)
        post_repo = PostRepository(db)
        post_id = post_repo.create_draft(
            telegram_chat_id=999,
            doc_filename="b.txt",
            doc_summary="brief",
            media_path="",
            media_type="TEXT",
            media_description="",
        )

        class Boom:
            async def generate_affiliate_caption(self, *a, **kw):
                raise AssertionError("affiliate path must not run for buzzer drafts")

            async def generate_draft(self, **kwargs):
                class D:
                    caption = "caption"
                    recommended_time_wib = "2026-12-01 11:00"
                    reason = "r"
                    hook_angle = "h"
                    virality_score = 7
                    rejected_angles = []

                return D()

        pipeline._copywriter = Boom()
        result = await pipeline.regenerate_draft(post_id)
        assert result["caption"] == "caption"


class TestAffiliateCopyVariationAndWebsiteLink:
    @pytest.mark.asyncio
    async def test_appends_website_url_when_missing(self):
        from src.ai.copywriter import NousCopywriter

        async def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": '{"caption": "Parfum ini tahan seharian buat kerja.", "hook_angle": "problem-solution"}'
                            }
                        }
                    ]
                },
            )

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        cw = NousCopywriter(api_key="k", base_url="https://llm.test/v1", model="m", http_client=client)
        caption, hook = await cw.generate_affiliate_caption(
            product_title="Parfum Wangi",
            price_text="Rp 45.000",
        )
        assert "https://shop.rapydev.my.id/" in caption
        assert len(caption) <= 500
        assert hook == "problem-solution"

    @pytest.mark.asyncio
    async def test_retries_when_caption_duplicates_previous(self):
        from src.ai.copywriter import NousCopywriter

        responses = [
            '{"caption": "Sama persis kayak kemarin. Cek https://shop.rapydev.my.id/", "hook_angle": "curiosity gap"}',
            '{"caption": "Beda banget angle-nya kali ini! Langsung cek https://shop.rapydev.my.id/", "hook_angle": "storytelling"}',
        ]
        idx = 0

        async def handler(request: httpx.Request) -> httpx.Response:
            nonlocal idx
            content = responses[min(idx, len(responses) - 1)]
            idx += 1
            return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        cw = NousCopywriter(api_key="k", base_url="https://llm.test/v1", model="m", http_client=client)
        caption, hook = await cw.generate_affiliate_caption(
            product_title="Parfum Wangi",
            previous_captions=["Sama persis kayak kemarin. Cek https://shop.rapydev.my.id/"],
            previous_hooks=["curiosity gap"],
        )
        assert idx == 2
        assert "Beda banget angle-nya kali ini!" in caption
        assert "https://shop.rapydev.my.id/" in caption
        assert hook == "storytelling"

    @pytest.mark.asyncio
    async def test_pipeline_passes_previous_captions_for_same_product(self, db):
        pipeline = _pipeline(db)
        cw = pipeline._copywriter
        product = {"id": "prod1", "title": "Sepatu Keren", "priceText": "Rp 120.000"}
        await pipeline.create_affiliate_draft(12345, "https://s.shopee.co.id/abc", product)
        await pipeline.create_affiliate_draft(12345, "https://s.shopee.co.id/abc", product)

        assert len(cw.calls) == 2
        second_kwargs = cw.calls[1][3]
        assert second_kwargs["website_url"] == "https://shop.rapydev.my.id/"
        assert len(second_kwargs["previous_captions"]) == 1
        assert "Sepatu Keren" in second_kwargs["previous_captions"][0]


    @pytest.mark.asyncio
    async def test_create_affiliate_draft_with_local_image(self, db, tmp_path):
        img = tmp_path / "product.jpg"
        img.write_bytes(b"fake-jpeg-bytes" * 50)
        pipeline = _pipeline(db)
        draft = await pipeline.create_affiliate_draft(
            chat_id=12345,
            affiliate_url="https://s.shopee.co.id/abc",
            product={"id": "prod_img", "title": "Mouse Wireless", "priceText": "Rp 75.000"},
            local_media_path=str(img),
            visual_description="Mouse wireless putih minimalis",
        )
        assert draft["media_type"] == "IMAGE"
        assert draft["media_path"] == str(img)
        post = PostRepository(db).get_post(draft["post_id"])
        assert post["media_type"] == "IMAGE"
        assert post["media_path"] == str(img)


    @pytest.mark.asyncio
    async def test_hermes_learning_repo_and_analysis(self, db):
        from src.ai.copywriter import NousCopywriter
        from src.db.repositories import LearningRepository

        repo = LearningRepository(db)
        assert repo.has_learning(99) is False

        async def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": '{"verdict": "LOW", "diagnosis": "Hook terlalu kaku seperti iklan.", "lesson": "Pakai pembukaan cerita sehari-hari yang lucu."}'
                            }
                        }
                    ]
                },
            )

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        cw = NousCopywriter(api_key="k", base_url="https://llm.test/v1", model="m", http_client=client)
        analysis = await cw.analyze_post_performance(
            caption="Beli kipas ini sekarang",
            hook_angle="direct pitch",
            hour_wib=19,
            views=12,
            avg_views=250.0,
        )
        repo.save_learning(99, 12, analysis["verdict"], analysis["diagnosis"], analysis["lesson"])
        assert repo.has_learning(99) is True
        recent = repo.list_recent_learnings(limit=5)
        assert len(recent) == 1
        assert "lucu" in recent[0]["lesson"]

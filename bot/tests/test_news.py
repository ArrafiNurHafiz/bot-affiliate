"""Tests for the News Autoposter (news_fetcher + news draft insertion)."""

from pathlib import Path
import sqlite3
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.ai import news_fetcher
from src.ai.copywriter import CopywriterDraft
from src.ai.news_fetcher import (
    fetch_article_body,
    fetch_news_candidates,
    is_sensitive_title,
    parse_feed,
)
from src.db.repositories import NewsRepository, PostRepository
from src.db.schema import init_db
from src.pipeline.service import ContentPipeline

FIXTURE_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Test Feed</title>
<item><title><![CDATA[Harga kopi naik di pasar domes]]></title>
<link>https://contoh.com/berita/kopi-naik</link></item>
<item><title>DPR bahas ruu pemilu 2026</title>
<link>https://contoh.com/berita/pemilu</link></item>
<item><title>Ekspor batu bara naik dua digit</title>
<link>https://contoh.com/berita/batu-bara</link></item>
<item><title>Link sudah lama diproses</title>
<link>https://contoh.com/berita/old</link></item>
</channel></rss>
"""

FIXTURE_ATOM = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
<entry><title>Uji atom feed</title>
<link rel="alternate" href="https://contoh.com/atom/1"/>
<link rel="self" href="https://contoh.com/atom/1/self"/></entry>
</feed>
"""

FIXTURE_ARTICLE_HTML = """<html><body>
<script>var tracking = 1;</script>
<article>
<p>Para petani di dataran tinggi melaporkan panen meningkat tahun ini.</p>
<p>Harga jual di tingkat pengumpul juga naik signifikan pekan ini.</p>
</article>
</body></html>
"""


def test_parse_feed_rss_items() -> None:
    """Parse RSS fixture into ordered {title, link} items, CDATA included."""
    items = parse_feed(FIXTURE_RSS)
    assert len(items) == 4
    assert items[0]["link"] == "https://contoh.com/berita/kopi-naik"
    assert items[0]["title"] == "Harga kopi naik di pasar domes"
    assert items[1]["title"] == "DPR bahas ruu pemilu 2026"


def test_parse_feed_atom_entries() -> None:
    """Parse Atom fixture using <link href> attributes."""
    items = parse_feed(FIXTURE_ATOM)
    assert len(items) == 1
    assert items[0]["link"] == "https://contoh.com/atom/1"
    assert items[0]["title"] == "Uji atom feed"


def test_parse_feed_invalid_xml_returns_empty() -> None:
    assert parse_feed("bukan xml sama sekali <<<") == []


def test_fetch_article_body_extracts_paragraphs() -> None:
    """Extract <article> <p> paragraphs, strip scripts/tags, truncate to limit."""
    with patch.object(news_fetcher, "fetch_url", return_value=FIXTURE_ARTICLE_HTML):
        body = fetch_article_body("https://contoh.com/berita/kopi-naik")
    assert "panen meningkat" in body
    assert "Harga jual" in body
    assert "tracking" not in body
    assert "<p>" not in body


def test_fetch_article_body_truncates_long_text() -> None:
    long_html = "<article>" + "".join(
        f"<p>Kalimat panjang nomor {i} berisi banyak kata berulang ulang.</p>"
        for i in range(400)
    ) + "</article>"
    with patch.object(news_fetcher, "fetch_url", return_value=long_html):
        body = fetch_article_body("https://contoh.com/x", max_chars=6000)
    assert len(body) <= 6000


def test_fetch_article_body_network_failure_returns_empty() -> None:
    def _boom(url: str) -> str:
        raise OSError("network down")

    with patch.object(news_fetcher, "fetch_url", _boom):
        assert fetch_article_body("https://contoh.com/x") == ""


def test_is_sensitive_title_skips_politics_and_sara() -> None:
    assert is_sensitive_title("DPR sahkan ruu pemilu")
    assert is_sensitive_title("Ketua Partai X bicara politik")
    assert is_sensitive_title("Konflik antarwarga pecah")
    assert not is_sensitive_title("Harga kopi dunia naik")
    assert not is_sensitive_title("Ekspor batu bara melesat")


@pytest.fixture
def db_conn(tmp_path: Path) -> sqlite3.Connection:
    conn = init_db(str(tmp_path / "news_test.db"))
    yield conn
    conn.close()


def test_news_repository_dedupe_state(db_conn: sqlite3.Connection) -> None:
    """is_seen / mark_seen dedupe state persists in the news_seen table."""
    repo = NewsRepository(db_conn)
    url = "https://contoh.com/berita/kopi-naik"
    assert not repo.is_seen(url)
    repo.mark_seen(url, "CNN Indonesia")
    assert repo.is_seen(url)
    # Idempotent re-mark does not raise.
    repo.mark_seen(url, "CNN Indonesia")
    row = db_conn.execute("SELECT source FROM news_seen WHERE link = ?", (url,)).fetchone()
    assert row["source"] == "CNN Indonesia"


def test_fetch_news_candidates_skips_and_dedupes(
    db_conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fixture feed: sensitive titles skipped, seen links skipped, body attached."""
    monkeypatch.setattr(news_fetcher, "fetch_url", lambda url: FIXTURE_RSS)
    repo = NewsRepository(db_conn)
    repo.mark_seen("https://contoh.com/berita/old", "Test")

    fake_body_fetcher = lambda url: f"Isi artikel dari {url}."
    candidates = fetch_news_candidates(
        max_items=5,
        sources=["https://feeds.contoh.com/rss"],
        skip_keywords=["pemilu", "dpr"],
        state_repo=repo,
        body_fetcher=fake_body_fetcher,
    )
    urls = [c["url"] for c in candidates]
    assert urls == [
        "https://contoh.com/berita/kopi-naik",
        "https://contoh.com/berita/batu-bara",
    ]
    assert candidates[0]["source"] == "Test Feed" or candidates[0]["source"]
    assert candidates[0]["title"] == "Harga kopi naik di pasar domes"
    assert "Isi artikel" in candidates[0]["body"]


def test_fetch_news_candidates_respects_max_items(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(news_fetcher, "fetch_url", lambda url: FIXTURE_RSS)
    fake_body_fetcher = lambda url: "body"
    candidates = fetch_news_candidates(
        max_items=1,
        sources=["https://feeds.contoh.com/rss"],
        skip_keywords=["pemilu", "dpr"],
        state_repo=None,
        body_fetcher=fake_body_fetcher,
    )
    assert len(candidates) == 1


def _make_pipeline(db_conn: sqlite3.Connection, copywriter: AsyncMock) -> ContentPipeline:
    insights = MagicMock()
    return ContentPipeline(
        post_repo=PostRepository(db_conn),
        insights_repo=insights,
        vision_analyzer=AsyncMock(),
        copywriter=copywriter,
        frames_temp_dir="/tmp/unused-frames",
    )


def _copywriter() -> AsyncMock:
    copywriter = AsyncMock()
    copywriter.generate_draft = AsyncMock(
        return_value=CopywriterDraft(
            caption="Harga kopi lagi naik nih, gue baru aja lihat di pasar.",
            recommended_time_wib="2026-11-29 10:00",
            reason="Morning peak.",
            hook_angle="Price hook",
        )
    )
    return copywriter


@pytest.mark.asyncio
async def test_create_news_drafts_inserts_pending_text_only(db_conn: sqlite3.Connection) -> None:
    """News drafts: TEXT-only, source_news=1, PENDING_APPROVAL, Sumber line present."""
    copywriter = _copywriter()
    pipeline = _make_pipeline(db_conn, copywriter)
    candidates = [
        {
            "source": "CNN Indonesia",
            "url": "https://contoh.com/berita/kopi-naik",
            "title": "Harga kopi naik",
            "body": "Isi berita kopi.",
        }
    ]

    drafts = await pipeline.create_news_drafts(
        chat_id=101,
        max_drafts=2,
        candidate_fetcher=lambda **kwargs: candidates,
    )

    assert len(drafts) == 1
    assert drafts[0]["news_source"] == "CNN Indonesia"
    saved = pipeline._post_repo.get_post(drafts[0]["post_id"])
    assert saved["status"] == "PENDING_APPROVAL"
    assert saved["media_type"] == "TEXT"
    assert saved["media_path"] == ""
    assert saved["source_news"] == 1
    assert "Sumber: CNN Indonesia" in saved["caption"]
    assert copywriter.generate_draft.await_count == 1
    # Dedupe state marked after success.
    assert pipeline._news_repo.is_seen("https://contoh.com/berita/kopi-naik")


@pytest.mark.asyncio
async def test_create_news_drafts_keeps_existing_sumber_line(db_conn: sqlite3.Connection) -> None:
    """When the AI already ends with a Sumber line, it is not appended twice."""
    copywriter = _copywriter()
    copywriter.generate_draft = AsyncMock(
        return_value=CopywriterDraft(
            caption="Berita kopi versi gue.\n\nSumber: CNN Indonesia",
            recommended_time_wib="2026-11-29 10:00",
            reason="r",
            hook_angle="h",
        )
    )
    pipeline = _make_pipeline(db_conn, copywriter)
    candidates = [
        {
            "source": "CNN Indonesia",
            "url": "https://contoh.com/berita/kopi-naik",
            "title": "Harga kopi naik",
            "body": "Isi berita kopi.",
        }
    ]
    drafts = await pipeline.create_news_drafts(
        chat_id=101,
        max_drafts=1,
        candidate_fetcher=lambda **kwargs: candidates,
    )
    saved = pipeline._post_repo.get_post(drafts[0]["post_id"])
    assert saved["caption"].count("Sumber:") == 1


@pytest.mark.asyncio
async def test_create_news_drafts_skips_failed_generation(db_conn: sqlite3.Connection) -> None:
    """A failing AI generation cancels that draft and continues with the next."""
    call_count = {"n": 0}

    async def _flaky(**kwargs):
        call_count["n"] += 1
        if call_count["n"] == 1:
            raise RuntimeError("Nous API unavailable")
        return CopywriterDraft(
            caption="Draft kedua sukses.",
            recommended_time_wib="2026-11-29 11:00",
            reason="r",
            hook_angle="h",
        )

    copywriter = _copywriter()
    copywriter.generate_draft = AsyncMock(side_effect=_flaky)
    pipeline = _make_pipeline(db_conn, copywriter)
    candidates = [
        {
            "source": "CNBC Indonesia",
            "url": f"https://contoh.com/berita/item-{i}",
            "title": f"Berita ekonomi {i}",
            "body": "Isi.",
        }
        for i in range(2)
    ]
    drafts = await pipeline.create_news_drafts(
        chat_id=101,
        max_drafts=2,
        candidate_fetcher=lambda **kwargs: candidates,
    )
    assert len(drafts) == 1
    assert drafts[0]["caption"] == "Draft kedua sukses.\n\nSumber: CNBC Indonesia"
    # The failed draft was cancelled, not left pending.
    cancelled = db_conn.execute(
        "SELECT COUNT(*) AS n FROM posts WHERE status = 'CANCELLED'"
    ).fetchone()
    assert cancelled["n"] == 1
    # The failed candidate was NOT marked seen; the successful one was.
    assert not pipeline._news_repo.is_seen("https://contoh.com/berita/item-0")
    assert pipeline._news_repo.is_seen("https://contoh.com/berita/item-1")

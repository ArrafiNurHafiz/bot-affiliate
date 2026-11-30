"""News Autoposter: fetch Indonesian RSS feeds and extract article bodies.

Fetches RSS feeds with urllib (Mozilla UA), parses them with xml.etree, and
extracts the full article text (paragraphs inside <article>, falling back to
<body>) with HTML stripped. Deduplication of already-processed links is handled
by an optional NewsRepository (SQLite `news_seen` table).
"""

import html as html_module
import logging
import re
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any

from src.db.repositories import NewsRepository

logger = logging.getLogger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0 Safari/537.36"
)
FETCH_TIMEOUT_S = 20
MAX_BODY_CHARS = 6000

# Sensitive political/SARA keywords: skip any news whose title mentions these.
DEFAULT_SKIP_KEYWORDS = [
    "pemilu", "pilpres", "presiden", "capres", "cawapres", "wapres", "parlemen",
    "dpr", "dprd", "mpr", "partai", "politik", "politisi", "caleg", "kampanye",
    "menteri", "gubernur", "wagub", "prabowo", "fpi", "tragedi", "sara", "etnis",
    "ras", "agama", "palestina", "israel", "perang", "hamas", "konflik",
    "terorisme", "bom",
]

DEFAULT_SOURCES = [
    "https://www.cnnindonesia.com/nasional/rss",
    "https://www.cnnindonesia.com/internasional/rss",
    "https://www.cnbcindonesia.com/market/rss",
    "https://www.antaranews.com/rss/terkini",
]

_TAG_RE = re.compile(r"<[^>]+>")
_P_RE = re.compile(r"<p\b[^>]*>(.*?)</p>", re.IGNORECASE | re.DOTALL)
_ARTICLE_RE = re.compile(r"<article\b[^>]*>(.*?)</article>", re.IGNORECASE | re.DOTALL)
_BODY_RE = re.compile(r"<body\b[^>]*>(.*?)</body>", re.IGNORECASE | re.DOTALL)


def _clean_html_fragment(fragment: str) -> str:
    """Strip tags, scripts/styles, and unescape entities from an HTML fragment."""
    fragment = re.sub(r"<(script|style)\b.*?</\1>", " ", fragment, flags=re.IGNORECASE | re.DOTALL)
    text = _TAG_RE.sub(" ", fragment)
    text = html_module.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def fetch_url(url: str, timeout_s: int = FETCH_TIMEOUT_S) -> str:
    """Download a URL's body as text using a Mozilla user agent."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout_s) as response:
        return response.read().decode("utf-8", errors="replace")


def parse_feed(feed_xml: str) -> list[dict[str, str]]:
    """Parse an RSS (or Atom) feed into [{title, link}, ...] preserving order."""
    try:
        root = ET.fromstring(feed_xml)
    except ET.ParseError:
        logger.warning("Failed to parse feed XML")
        return []

    items: list[dict[str, str]] = []

    # Namespace-agnostic element lookup (RSS has no default ns, Atom does).

    def _find(el: ET.Element, name: str) -> ET.Element | None:
        for child in el.iter():
            if child.tag.split("}")[-1] == name:
                return child
        return None

    # RSS 2.0: <rss><channel><item><title/><link/>
    for item in root.iter():
        if item.tag.split("}")[-1] != "item":
            continue
        title_el = _find(item, "title")
        link_el = _find(item, "link")
        if link_el is None or not (link_el.text or "").strip():
            guid_el = _find(item, "guid")
            link = (guid_el.text or "").strip() if guid_el is not None else ""
        else:
            link = (link_el.text or "").strip()
        title = _clean_html_fragment(title_el.text or "") if title_el is not None else ""
        if link:
            items.append({"title": title, "link": link})

    if items:
        return items

    # Atom: <feed><entry><title/><link href="..."/>
    for entry in root.iter():
        if entry.tag.split("}")[-1] != "entry":
            continue
        title_el = _find(entry, "title")
        link = ""
        for link_el in entry.iter():
            if link_el.tag.split("}")[-1] != "link":
                continue
            href = (link_el.get("href") or "").strip()
            rel = (link_el.get("rel") or "alternate").strip()
            if href and rel == "alternate":
                link = href
                break
            if href and not link:
                link = href
        title = _clean_html_fragment(title_el.text or "") if title_el is not None else ""
        if link:
            items.append({"title": title, "link": link})
    return items


def fetch_article_body(url: str, max_chars: int = MAX_BODY_CHARS) -> str:
    """Download an article page and extract its body paragraphs (HTML stripped).

    Prefers <p> paragraphs inside <article>; falls back to paragraphs in <body>.
    Returns at most ~max_chars characters, truncated at a word boundary.
    """
    try:
        page_html = fetch_url(url)
    except Exception:
        logger.warning("Article fetch failed: %s", url, exc_info=True)
        return ""

    article_match = _ARTICLE_RE.search(page_html)
    scope = article_match.group(1) if article_match else None
    if scope is None or not _P_RE.search(scope):
        body_match = _BODY_RE.search(page_html)
        if not body_match:
            return ""
        scope = body_match.group(1)

    paragraphs = [
        _clean_html_fragment(match)
        for match in _P_RE.findall(scope)
    ]
    paragraphs = [p for p in paragraphs if p]
    body = "\n".join(paragraphs)
    if len(body) > max_chars:
        body = body[:max_chars].rsplit(" ", 1)[0]
    return body


def is_sensitive_title(title: str, skip_keywords: list[str] | None = None) -> bool:
    """Return True when the title contains a political/SARA sensitive keyword."""
    lowered = title.lower()
    keywords = skip_keywords if skip_keywords is not None else DEFAULT_SKIP_KEYWORDS
    return any(k.strip().lower() in lowered for k in keywords if k.strip())


def fetch_news_candidates(
    max_items: int = 5,
    sources: list[str] | None = None,
    skip_keywords: list[str] | None = None,
    state_repo: NewsRepository | None = None,
    body_fetcher: Any = fetch_article_body,
) -> list[dict[str, str]]:
    """Collect up to max_items unseen, non-sensitive news candidates.

    Returns dicts: {source, url, title, body}. Links recorded in state_repo
    are skipped (in-run dedupe also applies); the caller is responsible for
    marking links as seen after a draft is successfully created.
    """
    feed_sources = sources if sources is not None else DEFAULT_SOURCES
    candidates: list[dict[str, str]] = []
    seen_in_run: set[str] = set()

    for source_url in feed_sources:
        if len(candidates) >= max_items:
            break
        source_name = _source_display_name(source_url)
        try:
            entries = parse_feed(fetch_url(source_url))
        except Exception:
            logger.warning("RSS fetch failed: %s", source_url, exc_info=True)
            continue

        for entry in entries:
            if len(candidates) >= max_items:
                break
            url = entry["link"]
            title = entry["title"]
            if not url or url in seen_in_run:
                continue
            if is_sensitive_title(title, skip_keywords):
                continue
            if state_repo is not None and state_repo.is_seen(url):
                continue
            seen_in_run.add(url)
            body = ""
            try:
                body = body_fetcher(url)
            except Exception:
                logger.warning("Body extraction failed: %s", url, exc_info=True)
            if not body:
                continue
            candidates.append(
                {"source": source_name, "url": url, "title": title, "body": body}
            )
    return candidates


def _source_display_name(feed_url: str) -> str:
    """Derive a readable source name from the feed URL, e.g. 'CNN Indonesia'."""
    lowered = feed_url.lower()
    if "cnnindonesia" in lowered:
        return "CNN Indonesia"
    if "cnbcindonesia" in lowered:
        return "CNBC Indonesia"
    if "antaranews" in lowered:
        return "Antara News"
    return feed_url

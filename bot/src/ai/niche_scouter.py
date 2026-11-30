"""Niche Scouter: learn hook patterns from viral posts of inspiration accounts.

Threads' official API cannot read other users' posts, so this module reads
public profile pages through the r.jina.ai markdown reader and parses each
post's text plus its engagement numbers (replies/likes/reposts/quotes shown
as plain number lines). Only high-engagement posts are kept as trend data.
"""

import asyncio
import logging
import re
from dataclasses import dataclass

import httpx

logger = logging.getLogger(__name__)

_READER_URL = "https://r.jina.ai/https://www.threads.net/@{username}"
_READER_TAG_URL = "https://r.jina.ai/https://www.threads.net/tag/{tag}"
_BLOCK_USERNAME_RE = re.compile(r"threads\.com/@([A-Za-z0-9._]+)")
_AVATAR_SPLIT_RE = re.compile(r"\[!\[Image \d+:")
_NUM_RE = re.compile(r"^(\d+(?:[.,]\d+)?)([KM])?$")
_MIN_TEXT_LEN = 30
_MAX_TEXT_LEN = 500


@dataclass
class NichePost:
    """A viral post harvested from an inspiration account."""

    username: str
    text: str
    popularity: int  # max engagement number shown (likes/replies/reposts/quotes)


def _parse_number(raw: str) -> int | None:
    """Parse a Threads-style engagement number like '3.4K' or '15K' or '273'."""
    match = _NUM_RE.match(raw.strip())
    if not match:
        return None
    value = float(match.group(1).replace(",", "."))
    suffix = match.group(2) or ""
    if suffix == "K":
        value *= 1_000
    elif suffix == "M":
        value *= 1_000_000
    return int(value)


_MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_MD_LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")


_DATE_RE = re.compile(r"^\d{1,2}/\d{1,2}/\d{2,4}$")
_PLAYER_ERROR_MARKERS = ("having trouble playing", "browser does not support")


def _clean_markdown_line(line: str) -> str:
    """Strip markdown images/links, leaving only readable text."""
    line = _MD_IMAGE_RE.sub("", line)
    line = _MD_LINK_RE.sub(r"\1", line)
    return line.strip()


def _is_noise(stripped: str, username: str) -> bool:
    """Detect profile-header and player-error junk lines."""
    lowered = stripped.lower()
    if lowered == username.lower():
        return True
    if _DATE_RE.match(stripped):
        return True
    return any(marker in lowered for marker in _PLAYER_ERROR_MARKERS)


def parse_posts_from_markdown(username: str, markdown: str) -> list[NichePost]:
    """Extract post texts and engagement numbers from a reader-mode page.

    `username` is the fallback when a block has no resolvable author link;
    tag pages embed per-post author links, so posts from different authors
    are attributed individually.
    """
    posts: list[NichePost] = []
    blocks = _AVATAR_SPLIT_RE.split(markdown)
    for block in blocks[1:]:  # skip the profile header block
        author_match = _BLOCK_USERNAME_RE.search(block)
        block_username = author_match.group(1) if author_match else username
        lines = block.splitlines()
        text_lines: list[str] = []
        numbers: list[int] = []
        for line in lines:
            stripped = _clean_markdown_line(line)
            if not stripped or stripped.startswith("![") or stripped.startswith("[!"):
                if text_lines and numbers:
                    break  # next post began
                continue
            parsed = _parse_number(stripped)
            if parsed is not None:
                numbers.append(parsed)
                continue
            if stripped.startswith("http") or stripped.startswith("#") or "scontent" in stripped:
                continue
            if _is_noise(stripped, username):
                continue
            if numbers:  # trailing footer lines after numbers: ignore
                break
            text_lines.append(stripped)

        text = " ".join(text_lines).strip()
        # Drop leading "username 6h" header and stray time markers/translate labels
        text = re.sub(rf"^{re.escape(block_username)}\s+\d+[hm]\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(rf"^{re.escape(block_username)}\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*\b(?:\d+[hm]|Translate)\b\s*", " ", text, flags=re.IGNORECASE)
        text = text.strip()
        if not text or len(text) < _MIN_TEXT_LEN:
            continue
        if not numbers:
            continue
        posts.append(
            NichePost(
                username=block_username,
                text=text[:_MAX_TEXT_LEN],
                popularity=max(numbers),
            )
        )
    return posts


def slugify_tag(keyword: str) -> str:
    """Convert a brief keyword into a Threads tag slug ('foto hp' -> 'fotohp')."""
    slug = keyword.strip().lower()
    slug = re.sub(r"[^a-z0-9\s-]", "", slug)
    return re.sub(r"[\s-]+", "", slug)


async def fetch_tag_posts(
    keyword: str,
    http_client: httpx.AsyncClient | None = None,
    min_popularity: int = 20,
    limit: int = 5,
    timeout: float = 45.0,
) -> list[NichePost]:
    """Fetch public tag-page posts for a brief keyword and return the most engaging ones.

    Tag pages surface currently-active conversations, which is exactly what a
    buzzer campaign needs when the niche changes per brief.
    """
    tag = slugify_tag(keyword)
    if not tag:
        return []
    url = _READER_TAG_URL.format(tag=tag)
    try:
        if http_client is not None:
            response = await http_client.get(url, timeout=timeout)
        else:
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.get(url, timeout=timeout)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        logger.warning("Niche scouter tag fetch failed for #%s: %s", tag, exc)
        return []

    posts = parse_posts_from_markdown(f"tag:{tag}", response.text)
    posts = [p for p in posts if p.username != f"tag:{tag}"]
    ranked = sorted(posts, key=lambda p: p.popularity, reverse=True)
    return [p for p in ranked if p.popularity >= min_popularity][:limit]


async def scout_keywords(
    keywords: list[str],
    http_client: httpx.AsyncClient | None = None,
    min_popularity: int = 20,
    limit_per_keyword: int = 5,
) -> list[NichePost]:
    """Scout public tag pages for each brief keyword concurrently."""
    keywords = [k for k in keywords if k.strip()][:3]
    if not keywords:
        return []
    results = await asyncio.gather(
        *(
            fetch_tag_posts(
                k,
                http_client=http_client,
                min_popularity=min_popularity,
                limit=limit_per_keyword,
            )
            for k in keywords
        ),
        return_exceptions=True,
    )
    merged: list[NichePost] = []
    for result in results:
        if isinstance(result, Exception):
            logger.warning("Keyword scout error: %s", result)
            continue
        merged.extend(result)
    return merged


_STOPWORDS_ID = {
    "yang", "dan", "di", "ke", "dari", "untuk", "dengan", "pada", "adalah",
    "itu", "ini", "kita", "kami", "anda", "para", "agar", "atau", "juga",
    "akan", "bisa", "dapat", "oleh", "sebagai", "dalam", "tidak", "bukan",
    "cara", "tips", "info", "terbaru", "update",
}


def derive_keywords_from_brief(doc_text: str, max_keywords: int = 2) -> list[str]:
    """Pull the most distinctive keywords out of a campaign brief.

    Uses hashtags first, then the most frequent non-stopword nouns-ish terms.
    """
    hashtags = re.findall(r"#([A-Za-z0-9_]{3,})", doc_text)
    seen: list[str] = []
    for tag in hashtags:
        cleaned = re.sub(r"[_0-9]+", " ", tag).strip().lower()
        if cleaned and cleaned not in seen:
            seen.append(cleaned)

    if len(seen) < max_keywords:
        words = re.findall(r"[a-zA-Z]{5,}", doc_text.lower())
        counts: dict[str, int] = {}
        for word in words:
            if word in _STOPWORDS_ID:
                continue
            counts[word] = counts.get(word, 0) + 1
        ranked = sorted(counts, key=lambda w: (-counts[w], -len(w)))
        for word in ranked:
            if word not in seen:
                seen.append(word)
            if len(seen) >= max_keywords:
                break
    return seen[:max_keywords]


async def fetch_viral_posts(
    username: str,
    http_client: httpx.AsyncClient | None = None,
    min_popularity: int = 500,
    limit: int = 5,
    timeout: float = 45.0,
) -> list[NichePost]:
    """Fetch an inspiration account's profile and return its most engaging posts."""
    url = _READER_URL.format(username=username.lstrip("@"))
    try:
        if http_client is not None:
            response = await http_client.get(url, timeout=timeout)
        else:
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.get(url, timeout=timeout)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        logger.warning("Niche scouter fetch failed for @%s: %s", username, exc)
        return []

    posts = parse_posts_from_markdown(username, response.text)
    ranked = sorted(posts, key=lambda p: p.popularity, reverse=True)
    return [p for p in ranked if p.popularity >= min_popularity][:limit]


async def scout_all_accounts(
    usernames: list[str],
    http_client: httpx.AsyncClient | None = None,
    min_popularity: int = 500,
    limit_per_account: int = 5,
) -> list[NichePost]:
    """Scout every inspiration account concurrently and merge the results."""
    results = await asyncio.gather(
        *(
            fetch_viral_posts(
                name,
                http_client=http_client,
                min_popularity=min_popularity,
                limit=limit_per_account,
            )
            for name in usernames
        ),
        return_exceptions=True,
    )
    merged: list[NichePost] = []
    for name, result in zip(usernames, results):
        if isinstance(result, Exception):
            logger.warning("Niche scouter error for @%s: %s", name, result)
            continue
        merged.extend(result)
    return merged

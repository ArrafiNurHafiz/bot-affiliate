"""Threads copywriter client powered by Nous Hermes OpenAI-compatible API."""

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime
import json
import random
import re

import httpx

_RETRY_STATUS_CODES = {403, 429, 502, 503, 504}

_MAX_CAPTION_LEN = 500
_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*\n?(.*?)\n?```$", re.DOTALL | re.IGNORECASE)
_VIRALITY_SCORE_RE = re.compile(r"^(10|[1-9])$")

_HOOK_FRAMEWORK = (
    "HOOK FRAMEWORK — the first 80 characters decide everything on Threads:\n"
    "- First line MUST be a scroll-stopping hook: curiosity gap, bold/hot-take statement, "
    "surprising number, relatable confession, or an open loop ('...dan yang terjadi "
    "selanjutnya bikin kaget').\n"
    "- Keep sentences SHORT (max ~15 words), conversational, like texting a friend. "
    "Lowercase-casual style is allowed when it fits the tone.\n"
    "- Structure: HOOK (line 1) -> tension/story/value (1-3 short lines, line breaks between "
    "them) -> reply-trigger question at the end.\n"
    "- Reply triggers that work best: low-effort binary questions ('lo lebih suka A atau B?'), "
    "'setuju atau tidak?', 'ceritain pengalaman lo', or a slightly controversial-but-safe "
    "opinion people want to correct. Early replies are the #1 driver of Threads Explore reach.\n"
    "- NEVER use generic openings ('Halo guys', 'Menurutku', 'Di era digital saat ini'), "
    "corporate tone, emoji spam (max 2 emojis total), or hashtag walls (max 3 hashtags, only "
    "if the brief allows).\n"
    "- Write in natural Indonesian the way young Threads users actually type: 'lo/lu', "
    "'gue/aku' matching the brief's tone, contractions, no stiff formal phrasing.\n"
    "- Anchor a specific detail (number, place, time, brand-ish nuance) — specificity beats "
    "vagueness for stopping the scroll.\n"
)

_SYSTEM_PROMPT = (
    "You are an expert Indonesian Threads growth copywriter optimizing STRICTLY for maximum "
    "organic views, replies, and Explore/FYP reach. Follow these rules strictly:\n"
    "1. Carefully read the Document context: obey ALL 'Objective / Fokus Utama', mandatory "
    "keywords marked '(WAJIB)', 'Do's', and 'Dont's' (never include SARA, politics, sensitive "
    "topics, misleading clickbait, or fake engagement claims).\n"
    "2. REQUIREMENTS COMPLIANCE (highest priority — beats all style rules): read the Document "
    "context carefully and obey it EXACTLY. If the brief specifies hashtags (e.g. 'Hashtag: "
    "#TryBuzzer #CampaignX' or a hashtag count), include THOSE EXACT hashtags verbatim and the "
    "EXACT count — never invent, rename, add, or drop hashtags. If the brief says tag/mention "
    "someone ('tag @user', 'mention X'), include that mention exactly as written. If the brief "
    "says NOT to tag or has no hashtag requirement, include none. Never replace required "
    "hashtags with similar-looking ones. All 'WAJIB' keywords must appear verbatim.\n"
    "3. If the brief includes 'Contoh Postingan (TIDAK UNTUK DIPAKAI)', study its casual, "
    "relatable, authentic Indonesian Threads tone and write a FRESH original caption in that "
    "spirit—NEVER copy the example sentences verbatim.\n"
    "4. IGNORE platform submission/claim boilerplate (e.g., 'CARA SUBMIT THREADS', H+7 rules, "
    "verification codes, or trybuzzer.com links)—never put those in the caption.\n"
    "5. Use the Visual description (if media is attached) so the caption feels connected to the "
    "photo/video; reference a concrete detail from the visual in the hook or body.\n"
    "6. Study the account's own Top Performing Historical Posts & Media Type Summary (if "
    "provided): mirror the hook rhythm, length, and conversational energy that already earned "
    "high views on this account. If a past post's format clearly outperformed, reuse its "
    "STRUCTURE with new content.\n"
    + _HOOK_FRAMEWORK +
    "7. WORKFLOW — do this internally before answering:\n"
    "   a. Brainstorm 4 DISTINCT caption candidates, each using a different hook type "
    "(curiosity gap / hot take / relatable confession / reply-magnet debate).\n"
    "   b. Score each candidate 1-10 on: hook strength in first 80 chars, reply-bait quality, "
    "specificity, shareability. Be harsh — most candidates should score 5-7.\n"
    "   c. Pick the single highest-scoring candidate, then sharpen it: tighten the hook, cut "
    "every filler word, make the final question effortless to answer.\n"
    "8. Return ONLY a valid JSON object (no extra commentary) with exact keys: "
    '"caption" (string, <= 500 chars, the winning caption), '
    '"recommended_time_wib" (string "YYYY-MM-DD HH:MM" in WIB UTC+7 — peak Indonesian Threads '
    "activity is typically 11:00-13:00 lunch break and 19:00-22:00 evenings WIB; prefer those "
    "windows unless historical insights say otherwise), "
    '"reason" (string explaining why this time and angle maximize views), '
    '"hook_angle" (string summarizing the hook strategy, e.g. "curiosity gap + number hook"), '
    '"virality_score" (integer 1-10, your harsh self-score of the winning caption\'s view '
    "potential), "
    '"rejected_angles" (array of short strings describing the candidate hooks you rejected and '
    "the one-line reason each lost).\n"
    "If virality_score would honestly be below 6, rethink the caption and pick a stronger "
    "candidate instead of submitting a weak one."
)


class CopywriterError(Exception):
    """Raised when copywriter generation fails due to HTTP or JSON parse errors."""


@dataclass
class CopywriterDraft:
    """Structured draft returned by NousCopywriter."""

    caption: str
    recommended_time_wib: str
    reason: str
    hook_angle: str
    virality_score: int | None = None
    rejected_angles: list[str] | None = None


_REPLY_SYSTEM_PROMPT = (
    "You are the author of a Threads post replying to a comment on YOUR OWN post, "
    "right after publishing (golden window for the Threads Explore algorithm). "
    "Rules: reply in casual Indonesian (lo/gue), max 180 characters, warm and human, "
    "no hashtags, no emoji spam (max 1 emoji), never salesy or robotic. Aim to spark "
    "another reply from the commenter (a light question or playful take). Output ONLY "
    "the reply text — no quotes, no prefix, no explanation."
)

_FOLLOWUP_SYSTEM_PROMPT = (
    "You write FOLLOW-UP continuation threads that the author posts as replies under "
    "their own viral Threads post, to boost time-on-content and Explore reach. "
    "Rules: casual Indonesian (lo/gue), each thread max 300 characters, chain format "
    "(first continues the post's story/value with a mini cliffhanger, last one ends "
    "with a reply-bait question). Never repeat sentences from the original post. "
    "Output ONLY a JSON object: {\"threads\": [\"...\", \"...\"]} — one string per "
    "continuation, in order. No commentary."
)

_FALLBACK_REPLIES = (
    "bener banget ini 😄 lo gimana pendapatnya?",
    "wah iya sih, gue juga mikirnya gitu. btw ada pengalaman soal ini?",
    "setuju! tapi coba pikir sisi satunya juga — lo milih mana?",
    "mantap komennya 👍 btw kalo lo jadi gue, lo lakuin apa?",
)


def _strip_code_fences(raw_text: str) -> str:
    """Remove surrounding markdown code fences if present."""
    cleaned = raw_text.strip()
    match = _CODE_FENCE_RE.match(cleaned)
    if match:
        return match.group(1).strip()
    return cleaned


def _truncate_caption(caption: str) -> str:
    """Ensure caption length never exceeds Threads' 500-character limit."""
    if len(caption) <= _MAX_CAPTION_LEN:
        return caption
    return caption[: _MAX_CAPTION_LEN - 3].rstrip() + "..."


_EXAMPLE_MARKERS = ("Contoh Postingan", "TIDAK UNTUK DIPAKAI")
_TOKEN_RE = re.compile(r"([#@][A-Za-z0-9_.]+)")
_REQUIREMENT_LINE_RE = re.compile(r"hashtag|tag|mention|wajib|submit", re.IGNORECASE)


def extract_required_tokens(doc_text: str) -> list[str]:
    """Collect hashtags/mentions the brief requires, verbatim.

    Requirement-bearing lines (Hashtag/Tag/Mention/WAJIB/Submit) are scanned;
    everything after a 'Contoh Postingan / TIDAK UNTUK DIPAKAI' marker is
    ignored so example posts never leak required tokens.
    """
    if not doc_text:
        return []
    text = doc_text
    for marker in _EXAMPLE_MARKERS:
        idx = text.find(marker)
        if idx != -1:
            text = text[:idx]
    tokens: list[str] = []
    for line in text.splitlines():
        if not _REQUIREMENT_LINE_RE.search(line):
            continue
        tokens.extend(_TOKEN_RE.findall(line))
    return list(dict.fromkeys(tokens))


def _force_append_tokens(draft: "CopywriterDraft", tokens: list[str]) -> "CopywriterDraft":
    """Append missing required tokens to the caption within the 500-char limit."""
    suffix = " " + " ".join(tokens)
    room = _MAX_CAPTION_LEN - len(draft.caption) - len(suffix)
    if room < 0:
        base = draft.caption[: _MAX_CAPTION_LEN - len(suffix) - 1].rstrip()
        caption = base + suffix
    else:
        caption = draft.caption + suffix
    return CopywriterDraft(
        caption=caption[:_MAX_CAPTION_LEN],
        recommended_time_wib=draft.recommended_time_wib,
        reason=draft.reason,
        hook_angle=draft.hook_angle,
        virality_score=draft.virality_score,
        rejected_angles=draft.rejected_angles,
    )


_AFFILIATE_ANGLES = (
    "problem-solution (mulai dari masalah sehari-hari yang relate lalu kenalkan produknya)",
    "storytelling pengalaman pribadi (cerita singkat pemakaian nyata atau nemu barang bagus)",
    "unpopular opinion / hot take (opini jujur yang bikin orang berhenti scroll)",
    "curiosity gap (buka dengan fakta/pertanyaan bikin penasaran tanpa clickbait kosong)",
    "tips hemat & worth-it check (bahas value dan kenapa barang ini kepake banget)",
    "rekomendasi situasi spesifik (cocok buat kondisi tertentu misal WFH, anak kos, traveling)",
    "before-after / perbandingan (bedanya sebelum dan sesudah pakai produk jenis ini)",
    "review jujur singkat (gaya ngobrol santai bahas kelebihan utama produk)",
)

_AFFILIATE_SYSTEM_PROMPT = (
    "You are a witty, relatable Indonesian Threads creator sharing a cool/funny item you spotted. "
    "Focus 100% on the ITEM ITSELF — talk like a friend texting/sharing a fun find, NEVER like a salesperson.\n"
    "STRICT RULES (max 380 characters total, short punchy lines with line breaks):\n"
    "1) NEVER mention 'affiliate', 'afiliasi', 'komisi', 'katalogku', 'tokoku', or 'Produk Pilihan Shopee'.\n"
    "2) HOOK (first <=70 chars): funny, relatable, or playful observation about the item or daily life "
    "matching the requested target angle. Make people smile or nod.\n"
    "3) BODY (1-2 crisp lines): describe the specific item & visual details from the photo "
    "(shape, color, vibe, why it's weirdly useful or tempting) with light humor.\n"
    "4) CTA (1 line): casual, playful nudge telling readers to find the item by its number on the website "
    "(e.g. 'Temukan di sini produk nomer #1 👉 https://shop.rapydev.my.id/' — ALWAYS include "
    "the product number and exact website URL when provided).\n"
    "VARIATION: Every post MUST have a completely fresh opening, joke/angle, and CTA even for the same item. "
    "Casual Indonesian (gue/lo or aku/kamu), max 1-2 emojis, ZERO hashtags, NO fake claims. "
    'Output ONLY a strict JSON object: {"caption": "...", "hook_angle": "..."}.'
)


class NousCopywriter:
    """Generates Threads captions and optimal WIB schedule times via Nous Hermes."""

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

    async def generate_draft(
        self,
        doc_text: str,
        visual_desc: str,
        insights_summary: list[dict],
        now_wib: datetime,
        avoid_times_wib: list[str] | None = None,
        avoid_angles: list[str] | None = None,
        top_posts: list[dict] | None = None,
        media_type_summary: list[dict] | None = None,
        angle_performance: list[dict] | None = None,
        trending_hooks: list[dict] | None = None,
        tag_performance: list[dict] | None = None,
    ) -> CopywriterDraft:
        """Generate a Threads post draft optimized for views."""
        if not self._api_key:
            raise CopywriterError("Nous API key is missing.")

        extra_insights = ""
        if top_posts:
            extra_insights += f"\nTop performing historical posts on this account:\n{json.dumps(top_posts, ensure_ascii=False)}"
        if media_type_summary:
            extra_insights += f"\nMedia type performance summary:\n{json.dumps(media_type_summary, ensure_ascii=False)}"
        if angle_performance:
            extra_insights += (
                "\nLEARNING LOOP — average views by hook angle on this account "
                "(top = proven winners, mirror their structure; bottom = flopped, "
                f"do NOT reuse):\n{json.dumps(angle_performance, ensure_ascii=False)}"
            )
        if trending_hooks:
            extra_insights += (
                "\nNICHE SCOUTER — viral posts from popular accounts in the same niche. "
                "Study their hook structure, rhythm, and angle (what makes them viral), "
                "then apply the SAME TECHNIQUE to this brief's content. NEVER copy their "
                f"sentences, facts, or wording:\n{json.dumps(trending_hooks, ensure_ascii=False)}"
            )
        if tag_performance:
            extra_insights += (
                "\nHASHTAG OPTIMIZER — average views per hashtag on this account "
                "(proven tags bring more views). If the brief ALLOWS hashtags, prefer "
                "up to 3 of these proven tags; NEVER override hashtags the brief "
                "requires verbatim:\n"
                f"{json.dumps(tag_performance, ensure_ascii=False)}"
            )

        avoid_block = ""
        if avoid_times_wib:
            avoid_block += (
                "\nAlready scheduled/used WIB times (MUST pick a DIFFERENT date or hour, "
                f"at least 2 hours apart): {', '.join(avoid_times_wib)}"
            )
        if avoid_angles:
            avoid_block += (
                "\nAlready used hook angles (MUST use a fresh, DIFFERENT angle/focus): "
                f"{'; '.join(avoid_angles)}"
            )

        user_prompt = (
            f"Current time (WIB): {now_wib.strftime('%Y-%m-%d %H:%M')}\n\n"
            f"Document context:\n{doc_text.strip() or '(none)'}\n\n"
            f"Visual description:\n{visual_desc.strip() or '(none)'}\n\n"
            f"Recent Threads insights summary:\n{json.dumps(insights_summary, ensure_ascii=False)}"
            f"{extra_insights}"
            f"{avoid_block}\n\n"
            "Generate the strict JSON response optimized for Threads views."
        )

        draft = await self._request_and_parse(user_prompt)

        # Requirements enforcement: hashtags/mentions marked in the brief MUST
        # appear in the caption. One regeneration attempt with an explicit
        # missing list; anything still missing is force-appended verbatim.
        required_tokens = extract_required_tokens(doc_text)
        missing = [t for t in required_tokens if t.lower() not in draft.caption.lower()]
        if missing:
            repair_prompt = (
                f"{user_prompt}\n\nSTRICT REQUIREMENTS VIOLATION: your previous caption was "
                "missing these REQUIRED items from the brief. Regenerate the caption including "
                f"ALL of them verbatim: {', '.join(missing)}"
            )
            try:
                draft = await self._request_and_parse(repair_prompt)
            except CopywriterError:
                logger = logging.getLogger(__name__)
                logger.warning("Requirements repair regeneration failed; force-appending tokens")
            still_missing = [t for t in required_tokens if t.lower() not in draft.caption.lower()]
            if still_missing:
                draft = _force_append_tokens(draft, still_missing)

        return draft

    async def generate_auto_reply(
        self,
        post_caption: str,
        reply_text: str,
        reply_username: str,
        attempt_seed: int = 0,
    ) -> str:
        """Generate a short casual reply to a comment on the account's own post."""
        user_prompt = (
            f"Original post (yours):\n{post_caption[:400]}\n\n"
            f"Comment by @{reply_username or 'user'}:\n{reply_text[:300]}"
        )
        if attempt_seed:
            user_prompt += f"\n\n(Variation #{attempt_seed} — different wording from any earlier reply in this thread.)"
        text = await self._chat(_REPLY_SYSTEM_PROMPT, user_prompt)
        cleaned = text.strip().strip('"').strip()
        if not cleaned:
            raise CopywriterError("Auto-reply generation returned empty text")
        return _truncate_caption(cleaned)[:180]

    async def generate_followup_threads(
        self,
        post_caption: str,
        doc_text: str = "",
        count: int = 1,
    ) -> list[str]:
        """Generate 1-3 continuation threads to post as replies under an own post."""
        count = max(1, min(3, int(count)))
        user_prompt = (
            f"Original post (yours):\n{post_caption[:450]}\n\n"
            f"Extra context (may be empty):\n{doc_text[:800]}\n\n"
            f"Write exactly {count} continuation thread(s)."
        )
        text = await self._chat(_FOLLOWUP_SYSTEM_PROMPT, user_prompt)
        cleaned = _strip_code_fences(text)
        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise CopywriterError(f"Failed to parse followup JSON: {exc}") from exc
        raw_threads = parsed.get("threads") if isinstance(parsed, dict) else parsed
        if not isinstance(raw_threads, list):
            raise CopywriterError("Followup JSON must contain a 'threads' list")
        threads: list[str] = []
        for item in raw_threads[:count]:
            if isinstance(item, str) and item.strip():
                threads.append(_truncate_caption(item.strip())[:300])
        if not threads:
            raise CopywriterError("Followup generation returned no usable threads")
        return threads

    async def generate_affiliate_caption(
        self,
        product_title: str,
        price_text: str = "",
        catalog_url: str = "",
        website_url: str = "https://shop.rapydev.my.id/",
        previous_captions: list[str] | None = None,
        previous_hooks: list[str] | None = None,
        visual_description: str = "",
        product_number: str = "",
        learnings: list[dict[str, str]] | None = None,
    ) -> tuple[str, str]:
        """Generate a unique affiliate caption directing visitors to website_url."""
        used_hooks_lower = {h.strip().lower() for h in (previous_hooks or []) if h.strip()}
        candidate_angles = [
            a for a in _AFFILIATE_ANGLES
            if a.split("(", 1)[0].strip().lower() not in used_hooks_lower
        ]
        chosen_angle = random.choice(candidate_angles or list(_AFFILIATE_ANGLES))
        target_link = (website_url or catalog_url or "").strip()

        prev_block = ""
        if previous_captions:
            snippets = "\n".join(
                f"- {c[:220].replace(chr(10), ' ')}"
                for c in previous_captions[:6]
            )
            prev_block = (
                "\nPrevious posts for this product (DO NOT repeat their opening, angle, or phrasing):\n"
                f"{snippets}\n"
            )

        learning_block = ""
        if learnings:
            items = []
            for lr in learnings[:6]:
                verdict = lr.get("verdict") or "INFO"
                lesson = (lr.get("lesson") or "").strip()
                if lesson:
                    items.append(f"- [{verdict} | {lr.get('views', 0)} views] {lesson}")
            if items:
                learning_block = (
                    "\nHermes self-learning from past posts (APPLY winning patterns & AVOID past mistakes):\n"
                    + "\n".join(items)
                    + "\n"
                )

        base_prompt = (
            f"Product title: {product_title[:200]}\n"
            f"Price text: {price_text or '(tidak diketahui — jangan sebut harga)'}\n"
            f"Visual product details: {visual_description[:300] or '(tidak ada foto)'}\n"
            f"Product number on website: {f'#{product_number}' if product_number else '(none)'}\n"
            f"Website link (WAJIB dicantumkan, contoh: Temukan di sini produk nomer #{product_number or '1'} {target_link or 'https://shop.rapydev.my.id/'}): {target_link or 'https://shop.rapydev.my.id/'}\n"
            f"Target angle: {chosen_angle}\n"
            f"{prev_block}"
            f"{learning_block}\n"
            "Generate the strict JSON response with a completely fresh copy."
        )

        normalized_prev = {
            " ".join(c.lower().split()) for c in (previous_captions or []) if c.strip()
        }
        caption = ""
        hook = chosen_angle.split("(", 1)[0].strip()

        for attempt in range(2):
            prompt = base_prompt
            if attempt == 1:
                prompt += (
                    "\n\nIMPORTANT: Your previous draft was identical to an earlier post. "
                    "Rewrite with a totally different opening sentence, tone, and CTA!"
                )
            raw = await self._chat(_AFFILIATE_SYSTEM_PROMPT, prompt)
            cleaned = _strip_code_fences(raw)
            try:
                parsed = json.loads(cleaned)
            except json.JSONDecodeError as exc:
                raise CopywriterError(f"Failed to parse affiliate JSON: {exc}") from exc
            caption = str(parsed.get("caption") or "").strip()
            hook = str(parsed.get("hook_angle") or hook).strip()
            if not caption:
                raise CopywriterError("Affiliate caption generation returned empty caption")
            if " ".join(caption.lower().split()) not in normalized_prev:
                break

        if target_link:
            normalized_link = target_link.rstrip("/")
            has_link = normalized_link in caption
            has_num = (not product_number) or (
                f"#{product_number}" in caption
                or f"nomer {product_number}" in caption.lower()
                or f"nomor {product_number}" in caption.lower()
            )
            if not has_link or not has_num:
                cta_line = (
                    f"Temukan di sini produk nomer #{product_number} 👉 {target_link}"
                    if product_number
                    else f"Temukan di sini 👉 {target_link}"
                )
                if has_link and product_number and not has_num:
                    cta_line = f"Temukan di sini produk nomer #{product_number} 👉 {target_link}"
                    caption = caption.replace(target_link, "").replace(normalized_link, "").strip()
                max_body = _MAX_CAPTION_LEN - len(cta_line) - 2
                if len(caption) > max_body:
                    caption = _truncate_caption(caption[:max_body]).rstrip()
                caption = f"{caption}\n\n{cta_line}"
                if len(caption) > _MAX_CAPTION_LEN:
                    caption = f"{caption[:_MAX_CAPTION_LEN - len(cta_line) - 1].rstrip()}\n{cta_line}"

        caption = _truncate_caption(caption)
        return caption, hook


    async def analyze_post_performance(
        self,
        caption: str,
        hook_angle: str,
        hour_wib: int,
        views: int,
        avg_views: float,
        likes: int = 0,
        replies: int = 0,
    ) -> dict[str, str]:
        """Use Hermes AI to diagnose why a post performed low or high and extract a lesson."""
        verdict = "HIGH" if (views >= max(100.0, avg_views)) else "LOW"
        sys_prompt = (
            "You are Hermes, a self-improving Indonesian Threads growth analyst. "
            "Analyze why a post got low or high views, and write a concrete rule for the next post. "
            "Output ONLY JSON: {\"verdict\": \"LOW\"|\"HIGH\", \"diagnosis\": \"1 short Indonesian sentence\", "
            "\"lesson\": \"1 actionable Indonesian rule (max 140 chars) for future captions/timing\"}."
        )
        user_prompt = (
            f"Post hour (WIB): {hour_wib:02d}:00\n"
            f"Hook angle: {hook_angle or '-'}\n"
            f"Views: {views} (Account avg: {avg_views:.0f}) | Likes: {likes} | Replies: {replies}\n"
            f"Verdict: {verdict}\n"
            f"Caption:\n{caption[:450]}"
        )
        raw = await self._chat(sys_prompt, user_prompt)
        cleaned = _strip_code_fences(raw)
        try:
            parsed = json.loads(cleaned)
            if isinstance(parsed, dict):
                return {
                    "verdict": str(parsed.get("verdict") or verdict).upper(),
                    "diagnosis": str(parsed.get("diagnosis") or "").strip()[:240],
                    "lesson": str(parsed.get("lesson") or "").strip()[:200],
                }
        except ValueError:
            pass
        return {
            "verdict": verdict,
            "diagnosis": f"Views {views} vs rata-rata {avg_views:.0f} di jam {hour_wib:02d}:00 WIB.",
            "lesson": "Perkuat hook 60 karakter pertama agar lebih relate & hindari nada jualan." if verdict == "LOW" else "Pertahankan gaya hook santai & jam tayang ini.",
        }

    def _fallback_reply(self, seed: int) -> str:
        """Deterministic canned reply used when the AI reply generation fails."""
        return _FALLBACK_REPLIES[seed % len(_FALLBACK_REPLIES)]

    async def _chat(self, system_prompt: str, user_prompt: str) -> str:
        """Call the chat API with a custom system prompt and return raw text."""
        payload = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.85,
        }
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        url = f"{self._base_url}/chat/completions"

        try:
            for attempt in range(4):
                req_payload = payload
                if attempt >= 2 and payload.get("model") == "tencent/hy4-flash:free":
                    req_payload = {**payload, "model": "stepfun/step-3.7-flash:free"}
                if self._http_client is not None:
                    response = await self._http_client.post(url, json=req_payload, headers=headers)
                else:
                    async with httpx.AsyncClient(timeout=60.0) as client:
                        response = await client.post(url, json=req_payload, headers=headers)
                if response.status_code in _RETRY_STATUS_CODES and attempt < 3:
                    await asyncio.sleep(1.0 * (attempt + 1))
                    continue
                response.raise_for_status()
                data = response.json()
                break
        except (httpx.HTTPError, ValueError) as exc:
            raise CopywriterError(f"Copywriter API request failed: {exc}") from exc

        try:
            raw_content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise CopywriterError("Unexpected response format from Copywriter API.") from exc
        if not isinstance(raw_content, str) or not raw_content.strip():
            raise CopywriterError("Copywriter API returned empty content.")
        return raw_content

    async def _request_and_parse(self, user_prompt: str) -> CopywriterDraft:
        """Call the copywriter API, parse the JSON, and validate the draft fields."""
        raw_content = await self._chat(_SYSTEM_PROMPT, user_prompt)

        cleaned = _strip_code_fences(raw_content)
        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise CopywriterError(f"Failed to parse Copywriter JSON: {exc}") from exc

        if not isinstance(parsed, dict):
            raise CopywriterError("Copywriter JSON output must be an object.")

        required_fields = ("caption", "recommended_time_wib", "reason", "hook_angle")
        for field in required_fields:
            value = parsed.get(field)
            if not isinstance(value, str) or not value.strip():
                raise CopywriterError(f"Missing or invalid field '{field}' in Copywriter JSON.")

        virality_score: int | None = None
        raw_score = parsed.get("virality_score")
        if isinstance(raw_score, int) and 1 <= raw_score <= 10:
            virality_score = raw_score
        elif isinstance(raw_score, str) and _VIRALITY_SCORE_RE.match(raw_score.strip()):
            virality_score = int(raw_score.strip())

        rejected_angles: list[str] | None = None
        raw_rejected = parsed.get("rejected_angles")
        if isinstance(raw_rejected, list):
            cleaned_rejected = [str(item).strip() for item in raw_rejected if str(item).strip()]
            if cleaned_rejected:
                rejected_angles = cleaned_rejected

        return CopywriterDraft(
            caption=_truncate_caption(parsed["caption"].strip()),
            recommended_time_wib=parsed["recommended_time_wib"].strip(),
            reason=parsed["reason"].strip(),
            hook_angle=parsed["hook_angle"].strip(),
            virality_score=virality_score,
            rejected_angles=rejected_angles,
        )

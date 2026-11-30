"""End-to-end content processing pipeline for document, vision, and copywriting."""

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
import shutil
import tempfile
from typing import Any
from zoneinfo import ZoneInfo

from src.ai.copywriter import NousCopywriter
from src.ai.news_fetcher import DEFAULT_SKIP_KEYWORDS, DEFAULT_SOURCES, fetch_news_candidates
from src.ai.niche_scouter import derive_keywords_from_brief, scout_keywords
from src.ai.vision import VisionAnalyzer
from src.db.repositories import InsightsRepository, NewsRepository, PostRepository
from src.extractors.document import extract_document_text
from src.extractors.video import extract_video_keyframes
from src.scheduler.best_time import compute_best_slot_wib

logger = logging.getLogger(__name__)

_WIB_TZ = ZoneInfo("Asia/Jakarta")


def wib_str_to_utc_iso(wib_str: str) -> str:
    """Parse a 'YYYY-MM-DD HH:MM' string in Asia/Jakarta (UTC+7) to UTC ISO-8601."""
    dt_wib = datetime.strptime(wib_str.strip(), "%Y-%m-%d %H:%M").replace(tzinfo=_WIB_TZ)
    return dt_wib.astimezone(timezone.utc).isoformat()


class ContentPipeline:
    """Coordinates extraction, vision analysis, AI copywriting, and draft persistence."""

    def __init__(
        self,
        post_repo: PostRepository,
        insights_repo: InsightsRepository,
        vision_analyzer: VisionAnalyzer,
        copywriter: NousCopywriter,
        frames_temp_dir: str,
        niche_repo: Any | None = None,
        niche_keywords: list[str] | None = None,
        rapystore_client: Any | None = None,
        rapystore_base_url: str = "",
        website_url: str = "https://shop.rapydev.my.id/",
        learning_repo: Any | None = None,
    ) -> None:
        self._post_repo = post_repo
        self._insights_repo = insights_repo
        self._vision_analyzer = vision_analyzer
        self._copywriter = copywriter
        self._frames_temp_dir = Path(frames_temp_dir)
        self._niche_repo = niche_repo
        self._niche_keywords = niche_keywords or []
        self._rapystore_client = rapystore_client
        self._rapystore_base_url = rapystore_base_url.rstrip("/")
        self._website_url = website_url.strip() or "https://shop.rapydev.my.id/"
        self._learning_repo = learning_repo

    async def process_submission(
        self,
        chat_id: int,
        doc_path: str,
        doc_filename: str,
        media_path: str,
        media_type: str,
    ) -> dict:
        """Extract document text, analyze media, generate AI draft, and persist it."""
        doc_text = extract_document_text(doc_path)
        media_description = await self._describe_media(media_path, media_type)

        post_id = self._post_repo.create_draft(
            telegram_chat_id=chat_id,
            doc_filename=doc_filename,
            doc_summary=doc_text,
            media_path=media_path,
            media_type=media_type,
            media_description=media_description,
        )
        return await self._generate_and_save_draft(
            post_id=post_id,
            doc_text=doc_text,
            media_description=media_description,
        )

    async def process_batch_submission(
        self,
        chat_id: int,
        doc_path: str,
        doc_filename: str,
        media_items: list[tuple[str, str]],
        count: int,
    ) -> list[dict]:
        """Generate `count` distinct drafts (parallel vision + unique angles & WIB hours)."""
        doc_text = extract_document_text(doc_path)
        items = media_items or [("", "TEXT")]
        target_count = max(1, count)

        unique_keys = list(dict.fromkeys(items[idx % len(items)] for idx in range(target_count)))

        async def _safe_describe(path: str, mtype: str) -> str:
            try:
                return await self._describe_media(path, mtype)
            except Exception:
                return "(Visual analysis temporarily unavailable; rely on document context)"

        descriptions = await asyncio.gather(*(_safe_describe(p, t) for p, t in unique_keys))
        vision_cache: dict[tuple[str, str], str] = dict(zip(unique_keys, descriptions))

        used_times: list[str] = []
        for existing in self._post_repo.list_scheduled_posts():
            raw_utc = existing.get("scheduled_at_utc") or ""
            if raw_utc:
                try:
                    dt_wib = datetime.fromisoformat(raw_utc).astimezone(_WIB_TZ)
                    used_times.append(dt_wib.strftime("%Y-%m-%d %H:%M"))
                except ValueError:
                    pass

        used_angles: list[str] = []
        chosen_dts: list[datetime] = []
        drafts: list[dict] = []

        for idx in range(target_count):
            media_path, media_type = items[idx % len(items)]
            media_description = vision_cache[(media_path, media_type)]

            post_id = self._post_repo.create_draft(
                telegram_chat_id=chat_id,
                doc_filename=doc_filename,
                doc_summary=doc_text,
                media_path=media_path,
                media_type=media_type,
                media_description=media_description,
            )
            draft = await self._generate_and_save_draft(
                post_id=post_id,
                doc_text=doc_text,
                media_description=media_description,
                avoid_times_wib=used_times or None,
                avoid_angles=used_angles or None,
            )
            used_times.append(draft["recommended_time_wib"])
            used_angles.append(draft["hook_angle"])
            draft["media_path"] = media_path
            draft["media_type"] = media_type
            drafts.append(draft)

        return drafts

    async def regenerate_draft(self, post_id: int) -> dict:
        """Regenerate AI copywriting from cached document and vision descriptions."""
        post = self._post_repo.get_post(post_id)
        if post is None:
            raise ValueError(f"Post {post_id} not found")

        if int(post.get("source_affiliate") or 0):
            return await self._generate_affiliate_and_save(
                post_id=post_id,
                doc_summary=str(post.get("doc_summary") or ""),
            )

        doc_text = post.get("doc_summary") or ""
        media_description = post.get("media_description") or ""
        return await self._generate_and_save_draft(
            post_id=post_id,
            doc_text=doc_text,
            media_description=media_description,
        )

    async def _download_product_image(self, image_url: str) -> str:
        """Download a remote product image into media_dir; return local path or empty string."""
        if not image_url:
            return ""
        if image_url.startswith("/") and self._rapystore_base_url:
            image_url = f"{self._rapystore_base_url}{image_url}"
        if not image_url.startswith(("http://", "https://")):
            return ""
        import httpx
        from uuid import uuid4

        media_root = self._frames_temp_dir.parent
        media_root.mkdir(parents=True, exist_ok=True)
        dest = media_root / f"affiliate_{uuid4().hex}.jpg"
        try:
            async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
                resp = await client.get(image_url)
            if resp.status_code == 200 and len(resp.content) > 500:
                dest.write_bytes(resp.content)
                return str(dest)
        except Exception:
            logger.warning("Failed to download product image from %s", image_url, exc_info=True)
        return ""

    async def create_affiliate_draft(
        self,
        chat_id: int,
        affiliate_url: str,
        product: dict[str, Any],
        local_media_path: str = "",
        visual_description: str = "",
    ) -> dict:
        """Add a Shopee product to the RapyShop katalog and draft an affiliate caption."""
        product_id = str(product.get("id") or "")
        title = str(product.get("title") or affiliate_url)
        price = str(product.get("priceText") or "")
        catalog_url = f"{self._rapystore_base_url}/go/{product_id}" if product_id else ""

        media_path = ""
        media_type = "TEXT"
        if local_media_path and Path(local_media_path).is_file():
            media_path = local_media_path
            media_type = "IMAGE"
        elif product.get("imageUrl"):
            downloaded = await self._download_product_image(str(product["imageUrl"]))
            if downloaded:
                media_path = downloaded
                media_type = "IMAGE"

        if media_type == "IMAGE" and not visual_description:
            try:
                visual_description = await self._describe_media(media_path, "IMAGE")
            except Exception:
                logger.warning("Vision analysis failed for affiliate image", exc_info=True)

        doc_summary = (
            f"PRODUCT_TITLE: {title}\n"
            f"PRICE: {price}\n"
            f"CATALOG_URL: {catalog_url}\n"
            f"AFFILIATE_URL: {affiliate_url}\n"
            f"KATALOG_ID: {product_id}"
        )
        post_id = self._post_repo.create_draft(
            telegram_chat_id=chat_id,
            doc_filename=f"affiliate_{product_id or 'product'}.txt",
            doc_summary=doc_summary,
            media_path=media_path,
            media_type=media_type,
            media_description=visual_description or f"(Produk affiliate RapyShop: {title})",
            source_affiliate=1,
        )
        return await self._generate_affiliate_and_save(
            post_id=post_id,
            doc_summary=doc_summary,
        )

    async def _generate_affiliate_and_save(self, post_id: int, doc_summary: str) -> dict:
        """Generate an affiliate caption for an affiliate draft and persist it."""
        labels: dict[str, str] = {}
        for line in doc_summary.splitlines():
            if ":" in line:
                key, _, value = line.partition(":")
                labels[key.strip()] = value.strip()
        title = labels.get("PRODUCT_TITLE", "")
        price = labels.get("PRICE", "")
        catalog_url = labels.get("CATALOG_URL", "")

        post = self._post_repo.get_post(post_id) or {}
        doc_filename = str(post.get("doc_filename") or "")
        recent = [
            r for r in self._post_repo.list_recent_affiliate_posts(doc_filename=doc_filename, limit=8)
            if int(r.get("id") or 0) != post_id
        ]
        previous_captions = [str(r["caption"]) for r in recent if r.get("caption")]
        previous_hooks = [str(r["hook_angle"]) for r in recent if r.get("hook_angle")]
        visual_desc = str(post.get("media_description") or "")

        from src.affiliate.rapystore import extract_product_number
        product_number = extract_product_number(title)
        learnings = (
            self._learning_repo.list_recent_learnings(limit=6)
            if self._learning_repo is not None
            else []
        )

        caption, hook = await self._copywriter.generate_affiliate_caption(
            product_title=title,
            price_text=price,
            catalog_url=catalog_url,
            website_url=self._website_url,
            previous_captions=previous_captions,
            previous_hooks=previous_hooks,
            visual_description=visual_desc,
            product_number=product_number,
            learnings=learnings,
        )

        now_wib = datetime.now(_WIB_TZ)
        heatmap = self._insights_repo.get_hour_heatmap()
        avoid_wib: list[datetime] = []
        for sched in self._post_repo.list_scheduled_posts():
            raw_ts = str(sched.get("scheduled_at_utc") or "")
            if raw_ts:
                try:
                    avoid_wib.append(datetime.fromisoformat(raw_ts).astimezone(_WIB_TZ))
                except ValueError:
                    pass

        engine = compute_best_slot_wib(heatmap, now_wib, avoid_datetimes=avoid_wib)
        if engine is not None:
            slot, note = engine
        else:
            # Fallback: pick next open active hour (07:00-22:59 WIB) >= 60 min away from existing posts
            slot = now_wib + timedelta(hours=1)
            peak_hours = [19, 20, 21, 12, 13, 18, 8, 9, 17, 22, 11, 15, 10, 14, 16, 7]
            found = None
            for day_offset in range(4):
                day = (now_wib + timedelta(days=day_offset)).date()
                for h in peak_hours:
                    cand = datetime.combine(day, datetime.min.time()).replace(hour=h, tzinfo=_WIB_TZ)
                    if cand <= now_wib + timedelta(minutes=20):
                        continue
                    if all(abs(cand - other) >= timedelta(minutes=60) for other in avoid_wib):
                        found = cand
                        break
                if found is not None:
                    break
            slot = found or (now_wib + timedelta(hours=1))

        scheduled_at_utc = slot.astimezone(timezone.utc).isoformat()
        recommended_time_wib = slot.strftime("%Y-%m-%d %H:%M")

        self._post_repo.update_draft_ai(
            post_id=post_id,
            caption=caption,
            scheduled_at_utc=scheduled_at_utc,
            ai_reason=f"Affiliate: produk masuk katalog RapyShop",
            status="PENDING_APPROVAL",
            hook_angle=hook,
        )
        return {
            "post_id": post_id,
            "caption": caption,
            "recommended_time_wib": recommended_time_wib,
            "scheduled_at_utc": scheduled_at_utc,
            "hook_angle": hook,
            "reason": "Affiliate: produk masuk katalog RapyShop",
            "media_path": str(post.get("media_path") or ""),
            "media_type": str(post.get("media_type") or "TEXT"),
        }

    async def recycle_top_posts(
        self,
        chat_id: int,
        min_views: int = 500,
        min_age_days: int = 3,
        limit: int = 2,
    ) -> list[dict]:
        """Create fresh drafts recycling proven top posts with a NEW hook angle.

        The original media file was deleted after publishing, so recycled
        posts are TEXT-only; the copywriter must use a different angle than
        the original post's.
        """
        candidates = self._post_repo.list_recycle_candidates(
            min_views=min_views,
            min_age_days=min_age_days,
            limit=limit,
        )
        results: list[dict] = []
        for original in candidates:
            original_angle = str(original.get("hook_angle") or "")
            post_id = self._post_repo.create_draft(
                telegram_chat_id=int(original["telegram_chat_id"]),
                doc_filename=str(original["doc_filename"]),
                doc_summary=str(original["doc_summary"]),
                media_path="",
                media_type="TEXT",
                media_description="(Recycled top post; original media no longer stored)",
                recycled_from=int(original["id"]),
            )
            try:
                draft = await self._generate_and_save_draft(
                    post_id=post_id,
                    doc_text=str(original["doc_summary"]),
                    media_description="",
                    avoid_angles=[original_angle] if original_angle else None,
                )
                draft["recycled_from"] = int(original["id"])
                draft["original_views"] = int(original.get("views") or 0)
                results.append(draft)
            except Exception:
                self._post_repo.mark_cancelled(post_id)
                raise
        return results

    async def create_news_drafts(
        self,
        chat_id: int,
        max_drafts: int = 3,
        sources: list[str] | None = None,
        skip_keywords: list[str] | None = None,
        candidate_fetcher: Any = None,
    ) -> list[dict]:
        """Fetch fresh RSS news and turn each item into a TEXT-only news draft.

        Reuses the standard approval pipeline: drafts land in PENDING_APPROVAL
        and require manual approval in Telegram, tagged source_news=1. Failed
        generations are cancelled and skipped (not raised) so one bad article
        does not abort the whole batch.
        """
        if not hasattr(self, "_news_repo") or self._news_repo is None:
            self._news_repo: NewsRepository | None = NewsRepository(self._post_repo._conn)
        fetcher = candidate_fetcher or fetch_news_candidates
        keywords = skip_keywords if skip_keywords is not None else DEFAULT_SKIP_KEYWORDS
        candidates = fetcher(
            max_items=max(1, max_drafts),
            sources=sources if sources is not None else DEFAULT_SOURCES,
            skip_keywords=keywords,
            state_repo=self._news_repo,
        )

        results: list[dict] = []
        for candidate in candidates:
            source = str(candidate.get("source") or "RSS")
            url = str(candidate.get("url") or "")
            title = str(candidate.get("title") or "")
            body = str(candidate.get("body") or "")
            news_brief = (
                "TULIS ULANG berita berikut sebagai caption Threads berbahasa "
                "Indonesia santai-info (lo/gue), 3-5 kalimat, 100% kalimat ORISINAL "
                "buatanmu — JANGAN meniru struktur kalimat artikel asli, tulis ulang "
                "dengan sudut pandang dan gaya sendiri tanpa mengubah faktanya.\n\n"
                f"Judul berita: {title}\n\nIsi berita:\n{body[:4000]}"
            )
            post_id = self._post_repo.create_draft(
                telegram_chat_id=chat_id,
                doc_filename=f"news_{url.split('/')[-1] or 'article'}.txt",
                doc_summary=news_brief,
                media_path="",
                media_type="TEXT",
                media_description=f"(News Autoposter dari {source}: {title})",
                source_news=1,
            )
            try:
                draft = await self._generate_and_save_draft(
                    post_id=post_id,
                    doc_text=news_brief,
                    media_description="",
                )
            except Exception:
                logging.getLogger(__name__).warning(
                    "News draft generation failed for %s", url, exc_info=True
                )
                self._post_repo.mark_cancelled(post_id)
                continue

            caption = str(draft.get("caption") or "")
            source_line = f"Sumber: {source}"
            if "Sumber:" not in caption:
                caption = f"{caption}\n\n{source_line}"
                self._post_repo.update_draft_ai(
                    post_id=post_id,
                    caption=caption,
                    scheduled_at_utc=str(draft.get("scheduled_at_utc") or ""),
                    ai_reason=str(draft.get("reason") or ""),
                    status="PENDING_APPROVAL",
                )
                draft["caption"] = caption
            self._news_repo.mark_seen(url, source)
            draft["news_source"] = source
            draft["news_url"] = url
            results.append(draft)
        return results

    async def process_batch_submission(
        self,
        chat_id: int,
        doc_path: str,
        doc_filename: str,
        media_items: list[tuple[str, str]],
        count: int,
    ) -> list[dict]:
        """Generate `count` distinct drafts (parallel vision + unique angles & WIB hours)."""
        doc_text = extract_document_text(doc_path)
        items = media_items or [("", "TEXT")]
        target_count = max(1, count)

        unique_keys = list(dict.fromkeys(items[idx % len(items)] for idx in range(target_count)))

        async def _safe_describe(path: str, mtype: str) -> str:
            try:
                return await self._describe_media(path, mtype)
            except Exception:
                return "(Visual analysis temporarily unavailable; rely on document context)"

        descriptions = await asyncio.gather(*(_safe_describe(p, t) for p, t in unique_keys))
        vision_cache: dict[tuple[str, str], str] = dict(zip(unique_keys, descriptions))

        used_times: list[str] = []
        for existing in self._post_repo.list_scheduled_posts():
            raw_utc = existing.get("scheduled_at_utc") or ""
            if raw_utc:
                try:
                    dt_wib = datetime.fromisoformat(raw_utc).astimezone(_WIB_TZ)
                    used_times.append(dt_wib.strftime("%Y-%m-%d %H:%M"))
                except ValueError:
                    pass

        used_angles: list[str] = []
        chosen_dts: list[datetime] = []
        drafts: list[dict] = []

        for idx in range(target_count):
            media_path, media_type = items[idx % len(items)]
            media_description = vision_cache[(media_path, media_type)]

            post_id = self._post_repo.create_draft(
                telegram_chat_id=chat_id,
                doc_filename=doc_filename,
                doc_summary=doc_text,
                media_path=media_path,
                media_type=media_type,
                media_description=media_description,
            )
            draft = await self._generate_and_save_draft(
                post_id=post_id,
                doc_text=doc_text,
                media_description=media_description,
                avoid_times_wib=used_times or None,
                avoid_angles=used_angles or None,
                scheduled_datetimes_wib=chosen_dts or None,
            )
            used_times.append(draft["recommended_time_wib"])
            used_angles.append(draft["hook_angle"])
            chosen_dts.append(datetime.fromisoformat(draft["scheduled_at_utc"]))
            draft["media_path"] = media_path
            draft["media_type"] = media_type
            drafts.append(draft)

        return drafts

    async def _describe_media(self, media_path: str, media_type: str) -> str:
        """Run vision analysis on an image or extracted video keyframes."""
        if media_type == "TEXT":
            return "(Text-only post, no media attached)"

        if media_type == "IMAGE":
            return await self._vision_analyzer.describe_media([media_path])

        if media_type == "VIDEO":
            self._frames_temp_dir.mkdir(parents=True, exist_ok=True)
            temp_subdir = Path(tempfile.mkdtemp(dir=self._frames_temp_dir))
            try:
                frame_paths = extract_video_keyframes(media_path, str(temp_subdir))
                return await self._vision_analyzer.describe_media(frame_paths)
            finally:
                # Remove only extracted keyframes; never delete the original video file.
                shutil.rmtree(temp_subdir, ignore_errors=True)

        raise ValueError(f"Unsupported media_type: '{media_type}'")

    async def _generate_and_save_draft(
        self,
        post_id: int,
        doc_text: str,
        media_description: str,
        avoid_times_wib: list[str] | None = None,
        avoid_angles: list[str] | None = None,
        scheduled_datetimes_wib: list[datetime] | None = None,
    ) -> dict:
        """Fetch insights, generate copywriter draft, and update the post record."""
        insights_summary = self._insights_repo.get_top_hours_summary(limit=5)
        top_posts = self._insights_repo.get_top_performing_posts(limit=5)
        media_type_summary = self._insights_repo.get_media_type_summary()
        angle_performance = self._post_repo.get_hook_angle_performance(limit=5)
        heatmap = self._insights_repo.get_hour_heatmap()
        tag_performance = self._insights_repo.get_hashtag_performance(limit=5)
        trending_hooks = None
        if self._niche_repo is not None:
            # Live keyword scouting: find what is hot on Threads right now for
            # this brief's niche (buzzer briefs change campaign by campaign).
            try:
                keywords = list(dict.fromkeys(
                    self._niche_keywords + derive_keywords_from_brief(doc_text)
                ))[:3]
                found = await scout_keywords(keywords)
                for p in found:
                    self._niche_repo.upsert_trend(p.username, p.text, p.popularity)
            except Exception:
                logging.getLogger(__name__).warning(
                    "Keyword scouting failed; falling back to stored trends", exc_info=True
                )
            trending_hooks = self._niche_repo.get_trending_hooks(
                limit=5,
                niche_keywords=self._niche_keywords or None,
            ) or None
        now_wib = datetime.now(_WIB_TZ)
        kwargs: dict = {
            "doc_text": doc_text,
            "visual_desc": media_description,
            "insights_summary": insights_summary,
            "now_wib": now_wib,
        }
        if angle_performance:
            kwargs["angle_performance"] = angle_performance
        if trending_hooks:
            kwargs["trending_hooks"] = trending_hooks
        if tag_performance:
            kwargs["tag_performance"] = tag_performance
        if avoid_times_wib is not None:
            kwargs["avoid_times_wib"] = avoid_times_wib
        if avoid_angles is not None:
            kwargs["avoid_angles"] = avoid_angles
        if top_posts:
            kwargs["top_posts"] = top_posts
        if media_type_summary:
            kwargs["media_type_summary"] = media_type_summary
        draft = await self._copywriter.generate_draft(**kwargs)

        try:
            scheduled_at_utc = wib_str_to_utc_iso(draft.recommended_time_wib)
        except ValueError:
            scheduled_at_utc = (now_wib + timedelta(hours=1)).astimezone(timezone.utc).isoformat()

        # Best-Time Engine override: trust this account's own hourly view data
        # over the LLM's guess when historical insights exist. With no data yet,
        # keep the copywriter's suggested time (its prompt already targets peak windows).
        avoid_dts = list(scheduled_datetimes_wib or [])
        if avoid_dts:
            avoid_dts.append(datetime.fromisoformat(scheduled_at_utc))
        engine_note = ""
        engine = compute_best_slot_wib(heatmap, now_wib, avoid_dts)
        if engine is not None:
            engine_slot, engine_note = engine
            scheduled_at_utc = engine_slot.astimezone(timezone.utc).isoformat()
            draft.recommended_time_wib = engine_slot.strftime("%Y-%m-%d %H:%M")

        reason_full = draft.reason
        if engine_note:
            reason_full = f"{reason_full} | ⏰ {engine_note}"

        self._post_repo.update_draft_ai(
            post_id=post_id,
            caption=draft.caption,
            scheduled_at_utc=scheduled_at_utc,
            ai_reason=reason_full,
            status="PENDING_APPROVAL",
            hook_angle=draft.hook_angle,
            virality_score=draft.virality_score,
        )

        return {
            "post_id": post_id,
            "caption": draft.caption,
            "recommended_time_wib": draft.recommended_time_wib,
            "scheduled_at_utc": scheduled_at_utc,
            "reason": reason_full,
            "hook_angle": draft.hook_angle,
            "virality_score": draft.virality_score,
            "rejected_angles": draft.rejected_angles,
        }

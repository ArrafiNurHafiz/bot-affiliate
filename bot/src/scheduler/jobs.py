"""Asyncio scheduler jobs for publishing due posts, syncing insights, and refreshing tokens."""

from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from typing import Any
import html
import logging
from pathlib import Path
import time
from zoneinfo import ZoneInfo

from src.config import Settings
from src.db.repositories import InsightsRepository, PostRepository, TokenRepository
from src.facebook.publisher import publish_to_facebook
from src.media_server.signing import sign_media_token
from src.threads.client import ThreadsClient

logger = logging.getLogger(__name__)

_WIB = ZoneInfo("Asia/Jakarta")
_MAX_RETRIES = 3
_PERMANENT_ERROR_MARKERS = ("HTTP 400", "HTTP 401", "HTTP 403", "Unsupported media_type")


def _parse_iso_utc(raw_ts: str) -> datetime:
    """Parse an ISO-8601 timestamp string into a UTC-aware datetime."""
    dt = datetime.fromisoformat(raw_ts)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _remove_file_if_exists(file_path: str | None) -> None:
    """Delete a local media file if it exists on disk."""
    if not file_path:
        return
    path = Path(file_path)
    if path.is_file():
        path.unlink()


async def run_due_posts(
    post_repo: PostRepository,
    token_repo: TokenRepository,
    threads_client: ThreadsClient,
    settings: Settings,
    notify_fn: Callable[[int, str], Awaitable[None]],
    copywriter: Any | None = None,
) -> None:
    """Publish all due SCHEDULED posts to Threads and notify the user."""
    now_utc_iso = datetime.now(timezone.utc).isoformat()
    released = post_repo.release_stale_publish_claims()
    if released:
        logger.warning("Released %s stale PUBLISHING claim(s) back to SCHEDULED", released)
    due_posts = post_repo.list_due_posts(now_utc_iso)
    if not due_posts:
        return

    token_record = token_repo.get_token("threads")
    has_threads_token = token_record is not None and bool(token_record.get("access_token"))
    if not has_threads_token:
        logger.warning("No Threads OAuth token stored; only Facebook-only news posts will be processed")
    access_token = str(token_record["access_token"]) if has_threads_token else ""
    base_url = settings.PUBLIC_BASE_URL.rstrip("/")

    for post in due_posts:
        post_id = int(post["id"])

        # News drafts (source_news=1) publish to Facebook ONLY — the Threads
        # path is skipped entirely (no container, no Threads publish call).
        if post.get("source_news"):
            if not settings.NEWS_FEATURE_ENABLED:
                logger.info(
                    "Skipping news post_id=%s: NEWS_FEATURE_ENABLED is false (news is handled by the dedicated News bot)",
                    post_id,
                )
                continue
            await _publish_news_to_facebook(post, post_repo, settings, notify_fn)
            continue

        if not has_threads_token:
            logger.warning("Skipping non-news post_id=%s: no Threads OAuth token stored", post_id)
            continue

        # Atomic claim: only ONE process may publish this post. Prevents the
        # double-publish race seen when multiple instances ran concurrently.
        if not post_repo.claim_post_for_publish(post_id):
            logger.info("post_id=%s already claimed by another publisher; skipping", post_id)
            continue

        media_type = str(post["media_type"]).upper()
        if media_type == "TEXT":
            media_url = ""
        else:
            expires_ts = int(time.time()) + 600
            signed_token = sign_media_token(post_id, settings.MEDIA_SIGNING_SECRET, expires_ts)
            media_url = f"{base_url}/media/{signed_token}"

        try:
            result = await threads_client.publish_media_post(
                user_id=settings.THREADS_USER_ID,
                access_token=access_token,
                media_type=post["media_type"],
                media_url=media_url,
                caption=post["caption"],
            )
            post_repo.mark_published(
                post_id=post_id,
                container_id=result["container_id"],
                threads_post_id=result["post_id"],
                permalink=result["permalink"],
            )
            _remove_file_if_exists(post.get("media_path"))
            await notify_fn(
                int(post["telegram_chat_id"]),
                f"🚀 Post #{post_id} sudah tayang di Threads!\n{result['permalink']}\n\n"
                "⚡ Jangan lupa: balas 3-5 reply pertama dalam 30 menit demi Explore.",
            )
            # Auto-Followup: chain AI continuation threads under the fresh post.
            if (
                getattr(settings, "AUTO_FOLLOWUP_ENABLED", False)
                and copywriter is not None
            ):
                try:
                    await _publish_followup_threads(
                        post=post,
                        threads_post_id=result["post_id"],
                        access_token=access_token,
                        post_repo=post_repo,
                        threads_client=threads_client,
                        copywriter=copywriter,
                        settings=settings,
                        notify_fn=notify_fn,
                    )
                except Exception:
                    logger.exception(
                        "Auto-followup failed for post_id=%s (main post unaffected)",
                        post_id,
                    )
        except Exception as exc:
            logger.exception("Failed to publish due post_id=%s", post_id)
            error_msg = str(exc)
            post_repo.mark_failed(post_id, error_msg, increment_retry=True)

            next_retry_count = int(post.get("retry_count", 0)) + 1
            is_permanent = any(marker in error_msg for marker in _PERMANENT_ERROR_MARKERS)
            if next_retry_count >= _MAX_RETRIES or is_permanent:
                await notify_fn(
                    int(post["telegram_chat_id"]),
                    f"⚠️ Post #{post_id} gagal tayang setelah {next_retry_count} percobaan:\n{error_msg}",
                )


async def _publish_news_to_facebook(
    post: dict[str, Any],
    post_repo: PostRepository,
    settings: Settings,
    notify_fn: Callable[[int, str], Awaitable[None]],
) -> None:
    """Publish a news draft (source_news=1) to Facebook only — never Threads.

    Mirrors the Threads failure policy: mark FAILED with retry increment and
    notify once the retry budget is exhausted or the error is permanent.
    """
    post_id = int(post["id"])
    if not settings.FB_POST_ENABLED:
        logger.warning(
            "News post_id=%s: FB_POST_ENABLED is disabled; leaving post SCHEDULED (news never goes to Threads)",
            post_id,
        )
        return
    try:
        fb_result = await publish_to_facebook(
            caption=str(post["caption"]),
            published=True,
            page_id=settings.FB_PAGE_ID or None,
            access_token=settings.FB_PAGE_TOKEN or None,
        )
        post_repo.set_fb_post_id(post_id, fb_result["post_id"])
        post_repo.mark_published_facebook(post_id, permalink=str(fb_result.get("url", "")))
        _remove_file_if_exists(post.get("media_path"))
        caption_snippet = html.escape(str(post["caption"])[:200])
        await notify_fn(
            int(post["telegram_chat_id"]),
            f"📣 <b>Raps News</b> #{post_id} sudah tayang di Facebook: "
            f"{html.escape(str(fb_result['url']))}\n\n{caption_snippet}",
        )
    except Exception as exc:
        logger.exception("Failed to publish news post_id=%s to Facebook", post_id)
        error_msg = str(exc)
        post_repo.mark_failed(post_id, error_msg, increment_retry=True)
        next_retry_count = int(post.get("retry_count", 0)) + 1
        is_permanent = any(marker in error_msg for marker in _PERMANENT_ERROR_MARKERS)
        if next_retry_count >= _MAX_RETRIES or is_permanent:
            try:
                await notify_fn(
                    int(post["telegram_chat_id"]),
                    f"⚠️ Raps News #{post_id} gagal tayang di Facebook setelah "
                    f"{next_retry_count} percobaan:\n{html.escape(error_msg)}",
                )
            except Exception:
                logger.exception("Failed to send FB failure notification post_id=%s", post_id)


async def run_insights_sync(
    insights_repo: InsightsRepository,
    token_repo: TokenRepository,
    threads_client: ThreadsClient,
    settings: Settings,
    post_repo: PostRepository | None = None,
    notify_fn: Callable[[int, str], Awaitable[None]] | None = None,
    milestone_views: int = 1000,
    learning_repo: Any | None = None,
    copywriter: Any | None = None,
) -> None:
    """Fetch recent Threads posts with insights and upsert them with WIB metadata."""
    token_record = token_repo.get_token("threads")
    if token_record is None or not token_record.get("access_token"):
        logger.warning("Skipping insights sync: no Threads OAuth token stored")
        return

    items = await threads_client.fetch_user_threads_with_insights(
        user_id=settings.THREADS_USER_ID,
        access_token=str(token_record["access_token"]),
    )

    for item in items:
        raw_ts = str(item.get("timestamp", "")).strip()
        try:
            published_utc = _parse_iso_utc(raw_ts) if raw_ts else datetime.now(timezone.utc)
        except ValueError:
            published_utc = datetime.now(timezone.utc)

        published_wib = published_utc.astimezone(_WIB)
        caption_snippet = str(item.get("text") or "")[:120]

        insights_repo.upsert_metric(
            threads_post_id=str(item["id"]),
            published_at_utc=published_utc.isoformat(),
            published_hour_wib=published_wib.hour,
            published_day_wib=published_wib.strftime("%A"),
            media_type=str(item.get("media_type", "")),
            caption_snippet=caption_snippet,
            views=int(item.get("views", 0)),
            likes=int(item.get("likes", 0)),
            replies=int(item.get("replies", 0)),
            reposts=int(item.get("reposts", 0)),
            quotes=int(item.get("quotes", 0)),
        )

    if post_repo is not None and notify_fn is not None:
        for hit in post_repo.list_milestone_candidates(min_views=milestone_views):
            await notify_fn(
                int(hit["telegram_chat_id"]),
                f"🎉 Milestone! Post #{hit['id']} sudah {hit['views']} views!\n{hit['permalink']}",
            )
            post_repo.mark_milestone_notified(int(hit["id"]))

        # Learning loop: report performance of posts published >= 24h ago.
        for hit in post_repo.list_performance_report_candidates(min_age_hours=24):
            score = hit.get("virality_score")
            score_line = f" (prediksi AI: {score}/10)" if score is not None else ""
            angle = str(hit.get("hook_angle") or "-")
            await notify_fn(
                int(hit["telegram_chat_id"]),
                (
                    f"📊 Laporan Performa Post #{hit['id']}\n"
                    f"👁 {hit['views']} views | ❤️ {hit['likes']} | 💬 {hit['replies']} replies"
                    f"{score_line}\n"
                    f"🎯 Hook angle: {angle}\n"
                    f"{hit['permalink']}\n\n"
                    "Angle dengan views tertinggi otomatis jadi prioritas AI di draft berikutnya."
                ),
            )
            post_repo.mark_perf_reported(int(hit["id"]))

        # Hermes self-learning: diagnose each post >= 3h old (why low or high) and store lesson.
        if learning_repo is not None and copywriter is not None and hasattr(copywriter, "analyze_post_performance"):
            heatmap = insights_repo.get_hour_heatmap()
            total_posts = sum(int(r["post_count"]) for r in heatmap) or 1
            total_views = sum(float(r["avg_views"]) * int(r["post_count"]) for r in heatmap)
            avg_views = (total_views / total_posts) if total_posts else 100.0
            for hit in post_repo.list_performance_report_candidates(min_age_hours=3):
                pid = int(hit["id"])
                if learning_repo.has_learning(pid):
                    continue
                raw_sched = str(hit.get("scheduled_at_utc") or hit.get("updated_at") or "")
                try:
                    hour_wib = _parse_iso_utc(raw_sched).astimezone(_WIB).hour
                except ValueError:
                    hour_wib = datetime.now(_WIB).hour
                try:
                    analysis = await copywriter.analyze_post_performance(
                        caption=str(hit.get("caption") or ""),
                        hook_angle=str(hit.get("hook_angle") or ""),
                        hour_wib=hour_wib,
                        views=int(hit.get("views") or 0),
                        avg_views=avg_views,
                        likes=int(hit.get("likes") or 0),
                        replies=int(hit.get("replies") or 0),
                    )
                    learning_repo.save_learning(
                        post_id=pid,
                        views=int(hit.get("views") or 0),
                        verdict=analysis["verdict"],
                        diagnosis=analysis["diagnosis"],
                        lesson=analysis["lesson"],
                    )
                    icon = "🔥" if analysis["verdict"] == "HIGH" else "🧠"
                    await notify_fn(
                        int(hit["telegram_chat_id"]),
                        (
                            f"{icon} <b>Hermes Belajar dari Post #{pid}</b> ({int(hit.get('views') or 0)} views)\n"
                            f"🔍 <b>Analisis:</b> {html.escape(analysis['diagnosis'])}\n"
                            f"📌 <b>Aturan baru:</b> {html.escape(analysis['lesson'])}"
                        ),
                    )
                except Exception:
                    logger.warning("Hermes post-mortem failed for post #%s", pid, exc_info=True)


async def run_top_post_recycle(
    pipeline: Any,
    notify_fn: Callable[[int, str], Awaitable[None]],
    chat_id: int,
    min_views: int = 500,
    min_age_days: int = 3,
    limit: int = 2,
) -> None:
    """Daily job: recycle proven top posts as fresh drafts with new angles."""
    try:
        recycled = await pipeline.recycle_top_posts(
            chat_id=chat_id,
            min_views=min_views,
            min_age_days=min_age_days,
            limit=limit,
        )
    except Exception:
        logger.exception("Top post recycle job failed")
        return
    if not recycled:
        return
    lines = ["♻️ Auto-Recycle: draft baru dari post top performer:\n"]
    for d in recycled:
        snippet = d["caption"][:60].replace("\n", " ")
        lines.append(
            f"• #{d['post_id']} (asal #{d['recycled_from']}, {d['original_views']} views) "
            f"— {d['recommended_time_wib']} WIB\n  {snippet}..."
        )
    lines.append("\nReview & approve manual ya — tidak auto-publish.")
    await notify_fn(chat_id, "\n".join(lines))


async def run_niche_scout(
    niche_repo: Any,
    settings: Settings,
    notify_fn: Callable[[int, str], Awaitable[None]],
) -> None:
    """Periodic job: harvest viral posts from inspiration accounts for the niche scouter."""
    accounts = [a.strip().lstrip("@") for a in settings.INSPIRATION_ACCOUNTS.split(",") if a.strip()]
    if not accounts:
        return
    keywords = [k.strip() for k in settings.NICHE_KEYWORDS.split(",") if k.strip()]
    from src.ai.niche_scouter import scout_all_accounts, scout_keywords

    posts = await scout_all_accounts(accounts, min_popularity=500, limit_per_account=5)
    if keywords:
        posts.extend(await scout_keywords(keywords))
    if not posts:
        logger.info("Niche scouter found no new viral posts")
        return
    for p in posts:
        niche_repo.upsert_trend(p.username, p.text, p.popularity)

    top = sorted(posts, key=lambda p: p.popularity, reverse=True)[:3]
    lines = ["🔭 Niche Scouter — post viral baru dari akun inspirasi:\n"]
    for p in top:
        snippet = p.text[:80].replace("\n", " ")
        lines.append(f"• @{p.username} ({p.popularity:,} engagement)\n  {snippet}...")
    lines.append(
        "\nStruktur hook post di atas otomatis jadi referensi AI untuk caption berikutnya "
        "(teknik dipelajari, bukan disalin)."
    )
    try:
        await notify_fn(settings.TELEGRAM_ALLOWED_USER_ID, "\n".join(lines))
    except Exception:
        logger.exception("Failed to notify niche scouter results")


def _wib_day_bounds(now: datetime | None = None) -> tuple[str, str, str]:
    """Return (start_utc_iso, end_utc_iso, label) for the current WIB day."""
    now_wib = (now or datetime.now(timezone.utc)).astimezone(_WIB)
    start_wib = now_wib.replace(hour=0, minute=0, second=0, microsecond=0)
    end_wib = start_wib + timedelta(days=1)
    label = start_wib.strftime("%Y-%m-%d")
    return (
        start_wib.astimezone(timezone.utc).isoformat(),
        end_wib.astimezone(timezone.utc).isoformat(),
        label,
    )


async def run_daily_evaluation(
    post_repo: PostRepository,
    insights_repo: InsightsRepository,
    settings: Settings,
    notify_fn: Callable[[int, str], Awaitable[None]],
) -> None:
    """Nightly report: daily target progress, performance recap, and tips."""
    start_utc, end_utc, label = _wib_day_bounds()
    posts = post_repo.list_published_between(start_utc, end_utc)
    scheduled_count = post_repo.count_scheduled_in_range(start_utc, end_utc)
    target = max(1, settings.DAILY_POST_TARGET)
    total_views = sum(int(p["views"]) for p in posts)
    total_replies = sum(int(p["replies"]) for p in posts)

    lines = [f"🌙 <b>Evaluasi Harian — {label}</b>\n"]
    if posts:
        best = max(posts, key=lambda p: int(p["views"]))
        lines.append(
            f"✅ Published: <b>{len(posts)}/{target}</b> post target hari ini\n"
            f"👁 Total views: <b>{total_views:,}</b> | 💬 {total_replies:,} replies\n"
            f"🏆 Terbaik: #{best['id']} — {int(best['views']):,} views"
            + (f" ({best['hook_angle']})" if best.get("hook_angle") else "")
        )
        for p in posts[:5]:
            snippet = (p.get("hook_angle") or "-")
            lines.append(f"  • #{p['id']} [{snippet}] {int(p['views']):,} views")
    else:
        lines.append(
            f"⚠️ Belum ada post tayang hari ini (target {target}). "
            "Konsistensi itu kunci Explore — jangan bolong ya!"
        )
    if scheduled_count:
        lines.append(f"⏳ {scheduled_count} post sudah terjadwal untuk sisanya hari ini.")

    top_hours = insights_repo.get_top_hours_summary(limit=2)
    if top_hours:
        h = top_hours[0]
        lines.append(
            f"\n💡 Tips: jam {int(h['hour_wib']):02d}:00 WIB masih jam terbaikmu "
            f"(rata-rata {h['avg_views']:.0f} views)."
        )
    angle_perf = post_repo.get_hook_angle_performance(limit=1)
    if angle_perf:
        lines.append(f"🎯 Angle juara sejauh ini: {angle_perf[0]['hook_angle']}")
    tag_perf = insights_repo.get_hashtag_performance(limit=2)
    if tag_perf:
        tags = ", ".join(
            f"{t['hashtag']} ({t['avg_views']:.0f} views)" for t in tag_perf
        )
        lines.append(f"#️⃣ Hashtag paling bawa views: {tags}")

    lines.append(
        "\n🎯 Target besok: tetap " + str(target) + " post. Kirim /produk untuk konten affiliate!"
    )
    try:
        await notify_fn(settings.TELEGRAM_ALLOWED_USER_ID, "\n".join(lines))
    except Exception:
        logger.exception("Failed to send daily evaluation report")


def _fallback_reply_text(copywriter: Any, seed: int) -> str:
    """Canned Indonesian reply when AI reply generation fails."""
    getter = getattr(copywriter, "fallback_reply", None) or getattr(
        copywriter, "_fallback_reply", None
    )
    if getter is not None:
        try:
            return str(getter(seed))
        except Exception:
            pass
    pool = (
        "bener banget ini 😄 lo gimana pendapatnya?",
        "wah iya sih, gue juga mikirnya gitu. btw ada pengalaman soal ini?",
        "setuju! tapi coba pikir sisi satunya juga — lo milih mana?",
    )
    return pool[seed % len(pool)]


async def _publish_followup_threads(
    post: dict[str, Any],
    threads_post_id: str,
    access_token: str,
    post_repo: PostRepository,
    threads_client: ThreadsClient,
    copywriter: Any,
    settings: Settings,
    notify_fn: Callable[[int, str], Awaitable[None]],
) -> None:
    """Publish AI-generated continuation threads chained under a freshly published post.

    Any failure only logs — it must never break the main publish flow.
    """
    count = max(1, min(3, int(settings.AUTO_FOLLOWUP_COUNT)))
    threads = await copywriter.generate_followup_threads(
        str(post.get("caption") or ""),
        str(post.get("doc_summary") or ""),
        count,
    )
    published_ids: list[str] = []
    parent_id = threads_post_id
    for text in threads:
        result = await threads_client.publish_media_post(
            user_id=settings.THREADS_USER_ID,
            access_token=access_token,
            media_type="TEXT",
            media_url="",
            caption=text,
            in_reply_to_post_id=parent_id,
        )
        published_ids.append(result["post_id"])
        parent_id = result["post_id"]
    if published_ids:
        post_repo.set_followup_post_ids(int(post["id"]), published_ids)
        await notify_fn(
            int(post["telegram_chat_id"]),
            (
                f"🧵 Auto-Followup: {len(published_ids)} thread lanjutan nempel di "
                f"post #{post['id']} (rantai balasan biar time-on-content naik).\n"
                f"{result['permalink']}"
            ),
        )


async def run_reply_boost(
    post_repo: PostRepository,
    notify_fn: Callable[[int, str], Awaitable[None]],
    token_repo: TokenRepository | None = None,
    threads_client: ThreadsClient | None = None,
    copywriter: Any | None = None,
    settings: Settings | None = None,
) -> None:
    """Golden-window engagement: auto-reply to comments on fresh posts (30-45 min old).

    With the full auto stack (token + client + copywriter + settings.AUTO_REPLY_ENABLED)
    each reply gets an AI-generated casual Indonesian response and the post is flagged
    auto_replied. Without it (or when there are no replies yet), falls back to the
    classic Telegram reminder.
    """
    auto_enabled = bool(
        settings is not None
        and getattr(settings, "AUTO_REPLY_ENABLED", False)
        and token_repo is not None
        and threads_client is not None
        and copywriter is not None
    )
    own_username = ""
    if auto_enabled:
        token_record = token_repo.get_token("threads")  # type: ignore[union-attr]
        if token_record and token_record.get("access_token"):
            own_username = await threads_client.fetch_own_username(  # type: ignore[union-attr]
                str(token_record["access_token"])
            )
        else:
            auto_enabled = False

    for hit in post_repo.list_reply_boost_candidates():
        if int(hit.get("auto_replied") or 0):
            continue
        auto_done = False
        if auto_enabled and hit.get("threads_post_id"):
            try:
                replies = await threads_client.fetch_post_replies(  # type: ignore[union-attr]
                    str(hit["threads_post_id"]),
                    str(token_record["access_token"]),
                )
            except Exception:
                logger.exception(
                    "Failed fetching replies for auto-reply boost post_id=%s", hit["id"]
                )
                replies = []
            external = [
                r
                for r in replies
                if r.get("username", "").lower() != own_username.lower() and r.get("text")
            ]
            if external:
                replied = 0
                max_replies = max(1, int(settings.AUTO_REPLY_MAX))  # type: ignore[union-attr]
                for idx, reply in enumerate(external[:max_replies]):
                    try:
                        text = await copywriter.generate_auto_reply(  # type: ignore[union-attr]
                            str(hit.get("caption") or ""),
                            str(reply["text"]),
                            str(reply["username"]),
                            attempt_seed=idx,
                        )
                    except Exception:
                        logger.warning(
                            "Auto-reply AI generation failed post_id=%s; using fallback",
                            hit["id"],
                            exc_info=True,
                        )
                        text = _fallback_reply_text(copywriter, idx)
                    try:
                        await threads_client.publish_media_post(  # type: ignore[union-attr]
                            user_id=settings.THREADS_USER_ID,  # type: ignore[union-attr]
                            access_token=str(token_record["access_token"]),  # type: ignore[union-attr]
                            media_type="TEXT",
                            media_url="",
                            caption=text,
                            in_reply_to_post_id=str(reply["id"]),
                        )
                        replied += 1
                    except Exception:
                        logger.exception(
                            "Failed publishing auto-reply to %s (post_id=%s)",
                            reply["id"],
                            hit["id"],
                        )
                post_repo.mark_auto_replied(int(hit["id"]))
                auto_done = True
                if replied:
                    await notify_fn(
                        int(hit["telegram_chat_id"]),
                        (
                            f"🤖 <b>Auto-Reply Boost!</b> Post #{hit['id']} — "
                            f"{replied} reply sudah dijawab otomatis di window emas "
                            "(sinyal Explore terkuat).\n"
                            f"{hit['permalink']}"
                        ),
                    )
        if not auto_done:
            await notify_fn(
                int(hit["telegram_chat_id"]),
                (
                    f"⚡ Reply-Boost! Post #{hit['id']} sudah tayang 30 menit tapi "
                    f"belum ada reply ({hit['replies']}).\n"
                    "Balas 3-5 reply pertama SEKARANG (dalam 30 menit pertama) — "
                    "reply cepat adalah sinyal terkuat naik ke Explore.\n"
                    f"{hit['permalink']}"
                ),
            )


async def run_posting_velocity(
    post_repo: PostRepository,
    insights_repo: InsightsRepository,
    settings: Settings,
    notify_fn: Callable[[int, str], Awaitable[None]],
) -> None:
    """Hourly velocity job: keep the daily target on track.

    Deficit = DAILY_POST_TARGET minus (published today + scheduled later today).
    When there is a deficit, SCHEDULED posts are re-slotted into the account's
    proven peak WIB hours (>=2h apart), and the user gets a nudge to send
    more briefs. Never auto-creates or auto-approves content.
    """
    if not getattr(settings, "VELOCITY_ENABLED", False):
        return
    start_utc, end_utc, label = _wib_day_bounds()
    published = post_repo.list_published_between(start_utc, end_utc)
    now_wib = datetime.now(timezone.utc).astimezone(_WIB)
    scheduled_today = []
    for p in post_repo.list_scheduled_posts():
        raw = str(p.get("scheduled_at_utc") or "")
        if not raw:
            continue
        try:
            dt = _parse_iso_utc(raw)
        except ValueError:
            continue
        if dt.astimezone(_WIB).date() >= now_wib.date():
            scheduled_today.append((p, dt))

    deficit = max(1, settings.DAILY_POST_TARGET) - len(published) - len(scheduled_today)
    heatmap = insights_repo.get_hour_heatmap()
    occupied = [dt for _, dt in scheduled_today]

    rescheduled = 0
    if heatmap and deficit > 0:
        from src.scheduler.best_time import compute_best_slot_wib

        for post, dt in scheduled_today:
            if int(dt.astimezone(_WIB).hour) in {
                int(r["hour_wib"]) for r in heatmap[:4]
            }:
                continue
            avoid = occupied + [datetime.fromisoformat(str(post["scheduled_at_utc"]))]
            slot = compute_best_slot_wib(heatmap, now_wib, avoid, look_ahead_days=2)
            if slot is None:
                continue
            slot_dt, note = slot
            if post_repo.reschedule_post(int(post["id"]), slot_dt.astimezone(timezone.utc).isoformat()):
                occupied.append(slot_dt)
                rescheduled += 1
            if rescheduled >= deficit:
                break

    if deficit > 0:
        lines = [
            f"🚀 <b>Posting Velocity</b> — {label}\n",
            f"Target {settings.DAILY_POST_TARGET} post hari ini, baru "
            f"<b>{len(published)}</b> tayang + {len(scheduled_today)} terjadwal "
            f"(kurang <b>{max(0, deficit)}</b>).",
        ]
        if rescheduled:
            lines.append(
                f"🔄 {rescheduled} post terjadwal dipindah ke jam peak WIB biar "
                "views maksimal."
            )
        lines.append(
            "\nKirim produk baru via /produk biar target hari ini gak bolong!"
        )
        try:
            await notify_fn(settings.TELEGRAM_ALLOWED_USER_ID, "\n".join(lines))
        except Exception:
            logger.exception("Failed to send posting velocity report")


async def run_catalog_autopost(
    post_repo: PostRepository,
    insights_repo: InsightsRepository,
    affiliate_repo: Any,
    rapystore_client: Any,
    pipeline: Any,
    settings: Settings,
    notify_fn: Callable[[int, str], Awaitable[None]],
) -> None:
    """Catalog autopilot: auto-post one katalog product to Threads per run.

    Before posting, the product's Shopee link is verified via the RapyShop
    preview resolver: a link that resolves to Shopee's error page (deleted /
    sold-out-dead listing) is marked dead and skipped. Each product is re-posted
    at most once every AUTO_CATALOG_POST_REPEAT_DAYS; hard daily cap and min gap
    protect against spam.
    """
    if not getattr(settings, "AUTO_CATALOG_POST_ENABLED", False):
        return
    if rapystore_client is None or not getattr(rapystore_client, "is_configured", lambda: False)():
        return

    now_utc = datetime.now(timezone.utc)
    now_wib = now_utc.astimezone(_WIB)
    if 0 <= now_wib.hour < 7:
        logger.info("Catalog autopost paused during quiet night hours (%02d:00 WIB)", now_wib.hour)
        return
    start_utc, end_utc, label = _wib_day_bounds()
    published_today = post_repo.list_published_between(start_utc, end_utc)
    scheduled_today = post_repo.count_scheduled_in_range(start_utc, end_utc)
    posted_today = len(published_today) + scheduled_today
    if posted_today >= max(1, settings.AUTO_CATALOG_POST_MAX_PER_DAY):
        logger.info(
            "Catalog autopost skipped: daily cap reached (%d/%d)",
            posted_today,
            settings.AUTO_CATALOG_POST_MAX_PER_DAY,
        )
        return

    # Minimum gap between affiliate auto-posts.
    affiliate_posts = [
        p for p in post_repo.list_scheduled_posts()
        if int(p.get("source_affiliate") or 0)
    ]
    published_rows = post_repo.list_published_between(
        (now_utc - timedelta(days=3)).isoformat(), now_utc.isoformat()
    )
    affiliate_posts.extend(
        p for p in published_rows if int(p.get("source_affiliate") or 0)
    )
    if affiliate_posts:
        last_times = []
        for p in affiliate_posts:
            raw = str(p.get("scheduled_at_utc") or p.get("updated_at") or "")
            try:
                last_times.append(_parse_iso_utc(raw))
            except ValueError:
                continue
        if last_times and (now_utc - max(last_times)) < timedelta(
            minutes=settings.AUTO_CATALOG_POST_MIN_GAP_MINUTES
        ):
            return

    try:
        products = await rapystore_client.list_products(limit=100)
    except Exception:
        logger.exception("Catalog autopost failed to list katalog products")
        return
    if not products:
        return

    repeat_days = int(getattr(settings, "AUTO_CATALOG_POST_REPEAT_DAYS", 7))
    if repeat_days <= 0:
        repeat_cutoff = now_utc - timedelta(
            minutes=max(90, int(getattr(settings, "AUTO_CATALOG_POST_MIN_GAP_MINUTES", 60)))
        )
    else:
        repeat_cutoff = now_utc - timedelta(days=repeat_days)

    def _sort_key(prod: dict[str, Any]) -> tuple[int, str]:
        kid = str(prod.get("id") or "")
        st = affiliate_repo.get(kid) if kid else None
        if st is None:
            return (0, "")
        return (1, str(st.get("updated_at_utc") or ""))

    products = sorted(products, key=_sort_key)
    dead_ids: list[str] = []
    for product in products:
        katalog_id = str(product.get("id") or "")
        if not katalog_id:
            continue
        state = affiliate_repo.get(katalog_id)
        if state is not None:
            if state["state"] == "dead":
                continue
            try:
                if _parse_iso_utc(state["updated_at_utc"]) > repeat_cutoff:
                    continue  # posted recently, wait for the repeat window
            except ValueError:
                pass

        affiliate_url = str(product.get("affiliateUrl") or "")
        try:
            preview = await rapystore_client.preview(affiliate_url)
        except Exception:
            logger.warning(
                "Catalog autopost: preview failed for %s (marking dead)", katalog_id
            )
            affiliate_repo.set_state(katalog_id, "dead")
            dead_ids.append(str(product.get("title") or katalog_id))
            continue
        resolved = str(preview.get("resolvedUrl") or "")
        if "error_page" in resolved or "error" in resolved.lower().rsplit("/", 1)[-1]:
            affiliate_repo.set_state(katalog_id, "dead")
            dead_ids.append(str(product.get("title") or katalog_id))
            continue

        # Product verified alive → generate caption and schedule (autopilot).
        try:
            draft = await pipeline.create_affiliate_draft(
                chat_id=settings.TELEGRAM_ALLOWED_USER_ID,
                affiliate_url=affiliate_url,
                product=product,
            )
        except Exception:
            logger.exception(
                "Catalog autopost: caption generation failed for %s", katalog_id
            )
            continue
        if settings.AUTO_CATALOG_POST_MAX_PER_DAY >= 8:
            heatmap = insights_repo.get_hour_heatmap()
            avg_by_hour = {int(r["hour_wib"]): float(r["avg_views"]) for r in heatmap}
            peak_priors = [19, 20, 21, 12, 13, 18, 8, 9, 17, 22, 11, 15, 10, 14, 16, 7]
            candidate_hours = sorted(
                range(7, 23),
                key=lambda h: (
                    avg_by_hour.get(h, -1.0),
                    -peak_priors.index(h) if h in peak_priors else -99,
                ),
                reverse=True,
            )
            min_gap = timedelta(minutes=max(30, int(settings.AUTO_CATALOG_POST_MIN_GAP_MINUTES)))
            existing_times = []
            for p in post_repo.list_scheduled_posts():
                try:
                    existing_times.append(_parse_iso_utc(str(p.get("scheduled_at_utc") or "")))
                except ValueError:
                    pass
            chosen_wib = None
            for h in candidate_hours:
                slot_wib = now_wib.replace(hour=h, minute=0, second=0, microsecond=0)
                if slot_wib < now_wib + timedelta(minutes=5):
                    if h == now_wib.hour:
                        slot_wib = now_wib + timedelta(minutes=5)
                    else:
                        continue
                slot_utc = slot_wib.astimezone(timezone.utc)
                if all(abs(slot_utc - t) >= min_gap for t in existing_times):
                    chosen_wib = slot_wib
                    break
            if chosen_wib is None:
                chosen_wib = now_wib + timedelta(minutes=5)
            sched_utc = chosen_wib.astimezone(timezone.utc).isoformat()
            sched_wib = chosen_wib.strftime("%Y-%m-%d %H:%M")
            avg_h = avg_by_hour.get(chosen_wib.hour)
            if avg_h is not None:
                draft["reason"] = f"Jam potensial {chosen_wib.hour:02d}:00 WIB (rata-rata {avg_h:.0f} views)"
            else:
                draft["reason"] = f"Jam aktif potensial {chosen_wib.hour:02d}:00 WIB"
        else:
            sched_utc = str(draft["scheduled_at_utc"])
            sched_wib = str(draft["recommended_time_wib"])
        draft["recommended_time_wib"] = sched_wib
        post_repo.mark_scheduled(int(draft["post_id"]), sched_utc)
        affiliate_repo.set_state(katalog_id, "posted")

        caption_snippet = html.escape(str(draft["caption"])[:160].replace("\n", " "))
        try:
            await notify_fn(
                settings.TELEGRAM_ALLOWED_USER_ID,
                (
                    f"🛒 <b>Auto-Post Katalog</b> — produk tayang otomatis!\n"
                    f"📦 {html.escape(str(product.get('title') or '-'))}\n"
                    f"⏰ Jadwal: {draft['recommended_time_wib']} WIB (post #{draft['post_id']})\n"
                    f"📝 {caption_snippet}...\n"
                    f"🛍 {html.escape(str(draft.get('reason') or ''))}"
                ),
            )
        except Exception:
            logger.exception("Failed to notify catalog autopost report")
        return  # one post per run

    if dead_ids:
        try:
            await notify_fn(
                settings.TELEGRAM_ALLOWED_USER_ID,
                (
                    "⚠️ <b>Auto-Post Katalog:</b> produk berikut dilewati karena "
                    "linknya sudah mati/tidak valid di Shopee:\n"
                    + "\n".join(f"• {html.escape(t)}" for t in dead_ids[:5])
                    + "\n\nHapus dari katalog kalau memang sudah tidak relevan "
                    "(kirim /produk link baru untuk mengganti)."
                ),
            )
        except Exception:
            logger.exception("Failed to notify dead catalog products")


async def run_ab_evaluation(
    post_repo: PostRepository,
    notify_fn: Callable[[int, str], Awaitable[None]],
) -> None:
    """Compare finished A/B groups and report the winning caption style."""
    for group in post_repo.list_ab_pair_candidates(min_age_hours=24):
        posts = group["posts"]
        winner, loser = posts[0], posts[1]
        post_repo.mark_ab_reported([int(p["id"]) for p in posts])
        await notify_fn(
            group["chat_id"],
            (
                f"🧪 <b>Hasil A/B Test</b> (grup {group['group']})\n\n"
                f"🏆 <b>Pemenang: #{winner['id']}</b>\n"
                f"👁 {int(winner['views']):,} views | 💬 {int(winner['replies']):,} replies\n"
                f"🎯 Hook: {winner['hook_angle'] or '-'}\n"
                f"{winner['permalink']}\n\n"
                f"❌ Kalah: #{loser['id']} — {int(loser['views']):,} views "
                f"(hook: {loser['hook_angle'] or '-'})\n\n"
                "AI otomatis memprioritaskan gaya hook pemenang untuk draft berikutnya."
            ),
        )


async def run_weekly_dashboard(
    post_repo: PostRepository,
    notify_fn: Callable[[int, str], Awaitable[None]],
    settings: Settings,
) -> None:
    """Monday morning: weekly performance dashboard vs the previous week."""
    now_wib = datetime.now(timezone.utc).astimezone(_WIB)
    this_start_wib = now_wib - timedelta(days=7)
    prev_start_wib = now_wib - timedelta(days=14)
    this_posts = post_repo.list_published_between(
        this_start_wib.astimezone(timezone.utc).isoformat(),
        now_wib.astimezone(timezone.utc).isoformat(),
    )
    prev_posts = post_repo.list_published_between(
        prev_start_wib.astimezone(timezone.utc).isoformat(),
        this_start_wib.astimezone(timezone.utc).isoformat(),
    )
    lines = [f"📊 <b>Dashboard Mingguan</b> (7 hari terakhir)\n"]
    if not this_posts:
        lines.append("Belum ada post tayang minggu ini. Mulai dengan /produk!")
        await notify_fn(settings.TELEGRAM_ALLOWED_USER_ID, "\n".join(lines))
        return

    total_views = sum(int(p["views"]) for p in this_posts)
    total_replies = sum(int(p["replies"]) for p in this_posts)
    best = max(this_posts, key=lambda p: int(p["views"]))
    lines.append(
        f"✅ Post tayang: {len(this_posts)}\n"
        f"👁 Views: <b>{total_views:,}</b> (rata-rata {total_views // len(this_posts):,}/post)\n"
        f"💬 Replies: {total_replies:,}\n"
        f"🏆 Terbaik: #{best['id']} — {int(best['views']):,} views"
        + (f" ({best['hook_angle']})" if best.get("hook_angle") else "")
    )
    if prev_posts:
        prev_views = sum(int(p["views"]) for p in prev_posts)
        delta = total_views - prev_views
        arrow = "📈" if delta >= 0 else "📉"
        pct = (delta / prev_views * 100) if prev_views else 0
        lines.append(
            f"\n{arrow} vs minggu lalu: {delta:+,} views ({pct:+.0f}%) "
            f"[{len(prev_posts)} post minggu lalu]"
        )
    angle_perf = post_repo.get_hook_angle_performance(limit=3)
    if angle_perf:
        lines.append("\n🎯 <b>Top 3 hook angle:</b>")
        for row in angle_perf:
            lines.append(f"  • {row['hook_angle']} — {row['avg_views']:.0f} views rata-rata")
    await notify_fn(settings.TELEGRAM_ALLOWED_USER_ID, "\n".join(lines))


async def run_token_refresh(
    token_repo: TokenRepository,
    threads_client: ThreadsClient,
    settings: Settings,
    notify_fn: Callable[[int, str], Awaitable[None]],
) -> None:
    """Refresh the Threads long-lived token if it is near expiry or stale."""
    token_record = token_repo.get_token("threads")
    if token_record is None or not token_record.get("access_token"):
        return

    now = datetime.now(timezone.utc)
    expires_at_raw = str(token_record.get("expires_at_utc", "")).strip()
    updated_at_raw = str(token_record.get("updated_at_utc", "")).strip()

    near_expiry = False
    if expires_at_raw:
        try:
            near_expiry = _parse_iso_utc(expires_at_raw) <= now + timedelta(days=35)
        except ValueError:
            near_expiry = True

    stale_update = False
    if updated_at_raw:
        try:
            stale_update = (now - _parse_iso_utc(updated_at_raw)) > timedelta(days=25)
        except ValueError:
            stale_update = True

    if not (near_expiry or stale_update):
        return

    try:
        refreshed = await threads_client.refresh_long_lived_token(
            str(token_record["access_token"])
        )
        new_token = str(refreshed["access_token"])
        expires_in = int(refreshed.get("expires_in", 5184000))
        new_expires_at = (now + timedelta(seconds=expires_in)).isoformat()
        token_repo.save_token("threads", new_token, new_expires_at)
    except Exception as exc:
        logger.exception("Failed to refresh Threads OAuth token")
        await notify_fn(
            settings.TELEGRAM_ALLOWED_USER_ID,
            f"Threads OAuth token refresh failed: {exc}",
        )


async def run_news_fetch(
    pipeline: Any,
    notify_fn: Callable[[int, str], Awaitable[None]],
    chat_id: int,
    max_drafts: int = 6,
) -> None:
    """Every-4-hours job: turn fresh RSS news into TEXT-only drafts needing manual approval."""
    try:
        drafts = await pipeline.create_news_drafts(chat_id=chat_id, max_drafts=max_drafts)
    except Exception:
        logger.exception("News fetch job failed")
        return
    if not drafts:
        return
    lines = ["📰 <b>News Autoposter</b> — draft berita baru:\n"]
    for d in drafts:
        snippet = html.escape(str(d["caption"])[:60].replace("\n", " "))
        source = html.escape(str(d.get("news_source") or "-"))
        lines.append(
            f"• #{d['post_id']} ({source}) — {d['recommended_time_wib']} WIB\n  {snippet}..."
        )
    lines.append("\nReview &amp; approve manual ya — tidak auto-publish.")
    await notify_fn(chat_id, "\n".join(lines))
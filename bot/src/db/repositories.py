"""SQLite repositories for posts, insights history, and auth tokens."""

from datetime import datetime, timedelta, timezone
import re
import sqlite3
from typing import Any


def _utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


class PostRepository:
    """Data access layer for the `posts` table."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def create_draft(
        self,
        telegram_chat_id: int,
        doc_filename: str,
        doc_summary: str,
        media_path: str,
        media_type: str,
        media_description: str,
        recycled_from: int | None = None,
        source_news: int = 0,
        source_affiliate: int = 0,
    ) -> int:
        """Insert a new post draft and return its generated ID."""
        now = _utc_now_iso()
        cursor = self._conn.execute(
            """
            INSERT INTO posts (
                telegram_chat_id,
                doc_filename,
                doc_summary,
                media_path,
                media_type,
                media_description,
                recycled_from,
                source_news,
                source_affiliate,
                status,
                created_at,
                updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'DRAFT', ?, ?)
            """,
            (
                telegram_chat_id,
                doc_filename,
                doc_summary,
                media_path,
                media_type,
                media_description,
                recycled_from,
                source_news,
                source_affiliate,
                now,
                now,
            ),
        )
        self._conn.commit()

        return int(cursor.lastrowid)

    def get_post(self, post_id: int) -> dict[str, Any] | None:
        """Fetch a single post by ID, or None if not found."""
        row = self._conn.execute(
            "SELECT * FROM posts WHERE id = ?",
            (post_id,),
        ).fetchone()
        return dict(row) if row is not None else None

    def update_draft_ai(
        self,
        post_id: int,
        caption: str,
        scheduled_at_utc: str,
        ai_reason: str,
        status: str = "PENDING_APPROVAL",
        hook_angle: str | None = None,
        virality_score: int | None = None,
    ) -> None:
        """Update AI-generated caption, schedule, reason, status, and angle metadata."""
        now = _utc_now_iso()
        self._conn.execute(
            """
            UPDATE posts
            SET caption = ?,
                scheduled_at_utc = ?,
                ai_reason = ?,
                status = ?,
                hook_angle = ?,
                virality_score = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                caption,
                scheduled_at_utc,
                ai_reason,
                status,
                hook_angle if hook_angle is not None else "",
                virality_score,
                now,
                post_id,
            ),
        )
        self._conn.commit()


    def mark_scheduled(self, post_id: int, scheduled_at_utc: str) -> None:
        """Mark a post as SCHEDULED with the confirmed UTC timestamp."""
        now = _utc_now_iso()
        self._conn.execute(
            """
            UPDATE posts
            SET scheduled_at_utc = ?,
                status = 'SCHEDULED',
                updated_at = ?
            WHERE id = ?
            """,
            (scheduled_at_utc, now, post_id),
        )
        self._conn.commit()


    def mark_cancelled(self, post_id: int) -> None:
        """Mark a post as CANCELLED."""
        now = _utc_now_iso()
        self._conn.execute(
            """
            UPDATE posts
            SET status = 'CANCELLED',
                updated_at = ?
            WHERE id = ?
            """,
            (now, post_id),
        )
        self._conn.commit()


    def mark_published_facebook(self, post_id: int, permalink: str = "") -> None:
        """Mark a news post as PUBLISHED (Facebook-only) and store the FB permalink."""
        now = _utc_now_iso()
        self._conn.execute(
            """
            UPDATE posts
            SET status = 'PUBLISHED',
                permalink = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (permalink, now, post_id),
        )
        self._conn.commit()

    def set_fb_post_id(self, post_id: int, fb_post_id: str) -> None:
        """Store the Facebook post id for a published post."""
        now = _utc_now_iso()
        self._conn.execute(
            "UPDATE posts SET fb_post_id = ?, updated_at = ? WHERE id = ?",
            (fb_post_id, now, post_id),
        )
        self._conn.commit()


    def mark_published(
        self,
        post_id: int,
        container_id: str,
        threads_post_id: str,
        permalink: str,
    ) -> None:
        """Mark a post as PUBLISHED and store Threads identifiers."""
        now = _utc_now_iso()
        self._conn.execute(
            """
            UPDATE posts
            SET status = 'PUBLISHED',
                threads_container_id = ?,
                threads_post_id = ?,
                permalink = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (container_id, threads_post_id, permalink, now, post_id),
        )
        self._conn.commit()


    def mark_failed(
        self,
        post_id: int,
        error_message: str,
        increment_retry: bool = True,
    ) -> None:
        """Mark a post as FAILED and optionally increment retry_count."""
        now = _utc_now_iso()
        retry_increment = 1 if increment_retry else 0
        self._conn.execute(
            """
            UPDATE posts
            SET status = 'FAILED',
                error_message = ?,
                retry_count = retry_count + ?,
                updated_at = ?
            WHERE id = ?
            """,
            (error_message, retry_increment, now, post_id),
        )
        self._conn.commit()


    def claim_post_for_publish(self, post_id: int) -> bool:
        """Atomically claim a SCHEDULED post for publishing (prevents double-publish races)."""
        now = _utc_now_iso()
        cur = self._conn.execute(
            "UPDATE posts SET status = 'PUBLISHING', updated_at = ? WHERE id = ? AND status = 'SCHEDULED'",
            (now, post_id),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def release_stale_publish_claims(self, max_age_minutes: int = 15) -> int:
        """Return stale PUBLISHING claims (crashed publisher) back to SCHEDULED."""
        cutoff = (
            datetime.now(timezone.utc) - timedelta(minutes=max_age_minutes)
        ).isoformat()
        cur = self._conn.execute(
            "UPDATE posts SET status = 'SCHEDULED', updated_at = ? WHERE status = 'PUBLISHING' AND updated_at < ?",
            (_utc_now_iso(), cutoff),
        )
        self._conn.commit()
        return cur.rowcount

    def list_due_posts(self, now_utc_iso: str) -> list[dict[str, Any]]:
        """Return all SCHEDULED posts whose scheduled_at_utc <= now_utc_iso."""
        rows = self._conn.execute(
            """
            SELECT * FROM posts
            WHERE status = 'SCHEDULED' AND scheduled_at_utc <= ?
            ORDER BY scheduled_at_utc ASC
            """,
            (now_utc_iso,),
        ).fetchall()
        return [dict(row) for row in rows]

    def list_scheduled_posts(self) -> list[dict[str, Any]]:
        """Return all SCHEDULED posts ordered by scheduled_at_utc ascending."""
        rows = self._conn.execute(
            """
            SELECT * FROM posts
            WHERE status = 'SCHEDULED'
            ORDER BY scheduled_at_utc ASC
            """
        ).fetchall()
        return [dict(row) for row in rows]

    def mark_many_scheduled(self, post_ids: list[int]) -> int:
        """Mark multiple posts as SCHEDULED using their existing scheduled_at_utc."""
        if not post_ids:
            return 0
        now = _utc_now_iso()
        placeholders = ",".join("?" for _ in post_ids)
        cur = self._conn.execute(
            f"""
            UPDATE posts
            SET status = 'SCHEDULED', updated_at = ?
            WHERE id IN ({placeholders}) AND scheduled_at_utc != ''
            """,
            [now, *post_ids],
        )
        self._conn.commit()

        return cur.rowcount

    def list_used_drive_ids(self) -> set[str]:
        """Return all previously used Google Drive file IDs."""
        rows = self._conn.execute("SELECT file_id FROM used_drive_files").fetchall()
        return {str(r["file_id"]) for r in rows}

    def record_used_drive_ids(self, file_ids: list[str]) -> None:
        """Persist used Google Drive file IDs to avoid duplicate selections."""
        if not file_ids:
            return
        now = _utc_now_iso()
        self._conn.executemany(
            """
            INSERT INTO used_drive_files (file_id, used_at_utc)
            VALUES (?, ?)
            ON CONFLICT(file_id) DO UPDATE SET used_at_utc = excluded.used_at_utc
            """,
            [(fid, now) for fid in file_ids],
        )
        self._conn.commit()



    def list_milestone_candidates(self, min_views: int = 1000) -> list[dict[str, Any]]:
        """Return published posts that reached `min_views` and have not been notified yet."""
        rows = self._conn.execute(
            """
            SELECT p.id, p.telegram_chat_id, p.permalink, ih.views
            FROM posts p
            JOIN insights_history ih ON ih.threads_post_id = p.threads_post_id
            WHERE p.status = 'PUBLISHED'
              AND p.milestone_notified = 0
              AND ih.views >= ?
            """,
            (min_views,),
        ).fetchall()
        return [dict(row) for row in rows]

    def mark_milestone_notified(self, post_id: int) -> None:
        """Mark a post as having received its views milestone alert."""
        now = _utc_now_iso()
        self._conn.execute(
            "UPDATE posts SET milestone_notified = 1, updated_at = ? WHERE id = ?",
            (now, post_id),
        )
        self._conn.commit()

    def get_hook_angle_performance(self, limit: int = 5) -> list[dict[str, Any]]:
        """Return avg views per hook angle from published posts joined with insights.

        Powers the learning loop: tells the copywriter which angles already
        earned high views on this account and which ones flopped.
        """
        rows = self._conn.execute(
            """
            SELECT
                p.hook_angle,
                AVG(ih.views) AS avg_views,
                AVG(ih.replies) AS avg_replies,
                COUNT(*) AS post_count
            FROM posts p
            JOIN insights_history ih ON ih.threads_post_id = p.threads_post_id
            WHERE p.status = 'PUBLISHED'
              AND p.hook_angle != ''
              AND ih.views > 0
            GROUP BY p.hook_angle
            ORDER BY avg_views DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [
            {
                "hook_angle": str(row["hook_angle"]),
                "avg_views": float(row["avg_views"]),
                "avg_replies": float(row["avg_replies"]),
                "post_count": int(row["post_count"]),
            }
            for row in rows
        ]

    def list_performance_report_candidates(
        self,
        min_age_hours: int = 24,
    ) -> list[dict[str, Any]]:
        """Return published posts older than min_age_hours not yet performance-reported."""
        cutoff = (
            datetime.now(timezone.utc) - timedelta(hours=min_age_hours)
        ).isoformat()
        rows = self._conn.execute(
            """
            SELECT p.id, p.telegram_chat_id, p.permalink, p.hook_angle,
                   p.virality_score, ih.views, ih.likes, ih.replies, ih.reposts
            FROM posts p
            JOIN insights_history ih ON ih.threads_post_id = p.threads_post_id
            WHERE p.status = 'PUBLISHED'
              AND p.perf_reported = 0
              AND p.threads_post_id != ''
              AND p.scheduled_at_utc != ''
              AND p.scheduled_at_utc <= ?
            """,
            (cutoff,),
        ).fetchall()
        return [dict(row) for row in rows]

    def mark_perf_reported(self, post_id: int) -> None:
        """Mark a post as having received its performance feedback report."""
        now = _utc_now_iso()
        self._conn.execute(
            "UPDATE posts SET perf_reported = 1, updated_at = ? WHERE id = ?",
            (now, post_id),
        )
        self._conn.commit()

    def list_recycle_candidates(
        self,
        min_views: int = 500,
        min_age_days: int = 3,
        limit: int = 2,
    ) -> list[dict[str, Any]]:
        """Return strong published posts old enough to recycle, not recycled before."""
        cutoff = (
            datetime.now(timezone.utc) - timedelta(days=min_age_days)
        ).isoformat()
        rows = self._conn.execute(
            """
            SELECT p.id, p.telegram_chat_id, p.doc_filename, p.doc_summary,
                   p.hook_angle, ih.views, ih.replies
            FROM posts p
            JOIN insights_history ih ON ih.threads_post_id = p.threads_post_id
            WHERE p.status = 'PUBLISHED'
              AND p.doc_summary != ''
              AND p.recycled_from IS NULL
              AND p.scheduled_at_utc != ''
              AND p.scheduled_at_utc <= ?
              AND ih.views >= ?
              AND NOT EXISTS (
                  SELECT 1 FROM posts child WHERE child.recycled_from = p.id
              )
            ORDER BY ih.views DESC
            LIMIT ?
            """,
            (cutoff, min_views, limit),
        ).fetchall()
        return [dict(row) for row in rows]

    def list_published_between(
        self,
        start_utc_iso: str,
        end_utc_iso: str,
    ) -> list[dict[str, Any]]:
        """Return PUBLISHED posts in [start, end) with their latest insights."""
        rows = self._conn.execute(
            """
            SELECT p.id, p.permalink, p.hook_angle, p.virality_score, p.media_type,
                   COALESCE(ih.views, 0) AS views,
                   COALESCE(ih.likes, 0) AS likes,
                   COALESCE(ih.replies, 0) AS replies
            FROM posts p
            LEFT JOIN insights_history ih ON ih.threads_post_id = p.threads_post_id
            WHERE p.status = 'PUBLISHED'
              AND p.scheduled_at_utc >= ?
              AND p.scheduled_at_utc < ?
            ORDER BY p.scheduled_at_utc ASC
            """,
            (start_utc_iso, end_utc_iso),
        ).fetchall()
        return [dict(row) for row in rows]

    def count_scheduled_in_range(
        self,
        start_utc_iso: str,
        end_utc_iso: str,
    ) -> int:
        """Count posts scheduled (or pending approval) within a UTC range."""
        row = self._conn.execute(
            """
            SELECT COUNT(*) AS n
            FROM posts
            WHERE status IN ('SCHEDULED', 'PENDING_APPROVAL')
              AND scheduled_at_utc >= ?
              AND scheduled_at_utc < ?
            """,
            (start_utc_iso, end_utc_iso),
        ).fetchone()
        return int(row["n"]) if row is not None else 0

    def set_ab_group(self, post_ids: list[int], group: str) -> None:
        """Tag posts as members of one A/B test group."""
        if not post_ids:
            return
        now = _utc_now_iso()
        placeholders = ",".join("?" for _ in post_ids)
        self._conn.execute(
            f"""
            UPDATE posts
            SET ab_group = ?, updated_at = ?
            WHERE id IN ({placeholders})
            """,
            [group, now, *post_ids],
        )
        self._conn.commit()

    def list_ab_pair_candidates(self, min_age_hours: int = 24) -> list[dict[str, Any]]:
        """Return finished A/B groups (both posts published, oldest >= min_age_hours)."""
        cutoff = (
            datetime.now(timezone.utc) - timedelta(hours=min_age_hours)
        ).isoformat()
        rows = self._conn.execute(
            """
            SELECT ab_group, COUNT(*) AS n,
                   MAX(scheduled_at_utc) AS latest_publish
            FROM posts
            WHERE ab_group != '' AND status = 'PUBLISHED' AND ab_reported = 0
            GROUP BY ab_group
            HAVING COUNT(*) >= 2 AND MIN(scheduled_at_utc) <= ?
            """,
            (cutoff,),
        ).fetchall()
        groups: list[dict[str, Any]] = []
        for row in rows:
            members = self._conn.execute(
                """
                SELECT p.id, p.caption, p.hook_angle, p.virality_score, p.permalink,
                       p.telegram_chat_id,
                       COALESCE(ih.views, 0) AS views,
                       COALESCE(ih.replies, 0) AS replies
                FROM posts p
                LEFT JOIN insights_history ih ON ih.threads_post_id = p.threads_post_id
                WHERE p.ab_group = ? AND p.status = 'PUBLISHED'
                ORDER BY ih.views DESC
                """,
                (row["ab_group"],),
            ).fetchall()
            groups.append(
                {
                    "group": row["ab_group"],
                    "chat_id": int(members[0]["telegram_chat_id"]),
                    "posts": [dict(m) for m in members],
                }
            )
        return groups

    def mark_ab_reported(self, post_ids: list[int]) -> None:
        """Mark an A/B group's posts as having received their comparison report."""
        if not post_ids:
            return
        now = _utc_now_iso()
        placeholders = ",".join("?" for _ in post_ids)
        self._conn.execute(
            f"UPDATE posts SET ab_reported = 1, updated_at = ? WHERE id IN ({placeholders})",
            [now, *post_ids],
        )
        self._conn.commit()

    def update_caption(self, post_id: int, caption: str) -> bool:
        """Replace the caption of a PENDING_APPROVAL or SCHEDULED post."""
        row = self._conn.execute(
            "SELECT status FROM posts WHERE id = ?",
            (post_id,),
        ).fetchone()
        if row is None or row["status"] not in ("PENDING_APPROVAL", "SCHEDULED"):
            return False
        self._conn.execute(
            "UPDATE posts SET caption = ?, updated_at = ? WHERE id = ?",
            (caption, _utc_now_iso(), post_id),
        )
        self._conn.commit()
        return True

    def list_reply_boost_candidates(
        self,
        from_minutes_ago: int = 45,
        to_minutes_ago: int = 30,
    ) -> list[dict[str, Any]]:
        """Published posts 30-45 minutes old with fewer than 3 replies."""
        now = datetime.now(timezone.utc)
        end = (now - timedelta(minutes=to_minutes_ago)).isoformat()
        start = (now - timedelta(minutes=from_minutes_ago)).isoformat()
        rows = self._conn.execute(
            """
            SELECT p.id, p.telegram_chat_id, p.permalink, p.caption,
                   p.threads_post_id, p.auto_replied,
                   COALESCE(ih.replies, 0) AS replies
            FROM posts p
            LEFT JOIN insights_history ih ON ih.threads_post_id = p.threads_post_id
            WHERE p.status = 'PUBLISHED'
              AND p.scheduled_at_utc >= ?
              AND p.scheduled_at_utc < ?
              AND COALESCE(ih.replies, 0) < 3
            """,
            (start, end),
        ).fetchall()
        return [dict(row) for row in rows]

    def mark_auto_replied(self, post_id: int, followup_ids: str = "") -> None:
        """Flag a post as auto-replied (optionally recording followup thread IDs)."""
        self._conn.execute(
            "UPDATE posts SET auto_replied = 1, "
            "followup_post_ids = CASE WHEN ? != '' THEN ? ELSE followup_post_ids END, "
            "updated_at = ? WHERE id = ?",
            (followup_ids, followup_ids, _utc_now_iso(), post_id),
        )
        self._conn.commit()

    def set_followup_post_ids(self, post_id: int, followup_ids: list[str]) -> None:
        """Record the Threads IDs of continuation threads published under a post."""
        csv_ids = ",".join(str(i) for i in followup_ids if str(i))
        self._conn.execute(
            "UPDATE posts SET followup_post_ids = ?, updated_at = ? WHERE id = ?",
            (csv_ids, _utc_now_iso(), post_id),
        )
        self._conn.commit()

    def list_recent_affiliate_posts(
        self,
        doc_filename: str = "",
        limit: int = 8,
    ) -> list[dict[str, Any]]:
        """Return recent affiliate posts (for the same product when doc_filename is given)."""
        if doc_filename:
            rows = self._conn.execute(
                """
                SELECT id, caption, hook_angle, created_at
                FROM posts
                WHERE source_affiliate = 1
                  AND doc_filename = ?
                  AND caption != ''
                ORDER BY id DESC
                LIMIT ?
                """,
                (doc_filename, limit),
            ).fetchall()
        else:
            rows = self._conn.execute(
                """
                SELECT id, caption, hook_angle, created_at
                FROM posts
                WHERE source_affiliate = 1
                  AND caption != ''
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def reschedule_post(self, post_id: int, scheduled_at_utc: str) -> bool:
        """Move a SCHEDULED post to a new UTC timestamp (velocity optimizer)."""
        row = self._conn.execute(
            "SELECT status FROM posts WHERE id = ?",
            (post_id,),
        ).fetchone()
        if row is None or row["status"] != "SCHEDULED":
            return False
        self._conn.execute(
            "UPDATE posts SET scheduled_at_utc = ?, updated_at = ? WHERE id = ?",
            (scheduled_at_utc, _utc_now_iso(), post_id),
        )
        self._conn.commit()
        return True


class InsightsRepository:
    """Data access layer for the `insights_history` table."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def upsert_metric(
        self,
        threads_post_id: str,
        published_at_utc: str,
        published_hour_wib: int,
        published_day_wib: str,
        media_type: str,
        caption_snippet: str,
        views: int,
        likes: int,
        replies: int,
        reposts: int,
        quotes: int,
    ) -> None:
        """Insert or update engagement metrics for a published Threads post."""
        now = _utc_now_iso()
        self._conn.execute(
            """
            INSERT INTO insights_history (
                threads_post_id,
                published_at_utc,
                published_hour_wib,
                published_day_wib,
                media_type,
                caption_snippet,
                views,
                likes,
                replies,
                reposts,
                quotes,
                synced_at_utc
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(threads_post_id) DO UPDATE SET
                published_at_utc = excluded.published_at_utc,
                published_hour_wib = excluded.published_hour_wib,
                published_day_wib = excluded.published_day_wib,
                media_type = excluded.media_type,
                caption_snippet = excluded.caption_snippet,
                views = excluded.views,
                likes = excluded.likes,
                replies = excluded.replies,
                reposts = excluded.reposts,
                quotes = excluded.quotes,
                synced_at_utc = excluded.synced_at_utc
            """,
            (
                threads_post_id,
                published_at_utc,
                published_hour_wib,
                published_day_wib,
                media_type,
                caption_snippet,
                views,
                likes,
                replies,
                reposts,
                quotes,
                now,
            ),
        )
        self._conn.commit()


    def get_top_hours_summary(self, limit: int = 5) -> list[dict[str, Any]]:
        """Return top publishing hours (WIB) ordered by average views descending."""
        rows = self._conn.execute(
            """
            SELECT
                published_hour_wib AS hour_wib,
                AVG(views) AS avg_views,
                COUNT(*) AS post_count
            FROM insights_history
            GROUP BY published_hour_wib
            ORDER BY avg_views DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [
            {
                "hour_wib": int(row["hour_wib"]),
                "avg_views": float(row["avg_views"]),
                "post_count": int(row["post_count"]),
            }
            for row in rows
        ]

    def get_hour_heatmap(self) -> list[dict[str, Any]]:
        """Return avg views per WIB publishing hour (all hours with data)."""
        rows = self._conn.execute(
            """
            SELECT
                published_hour_wib AS hour_wib,
                AVG(views) AS avg_views,
                COUNT(*) AS post_count
            FROM insights_history
            GROUP BY published_hour_wib
            HAVING COUNT(*) >= 1
            ORDER BY avg_views DESC
            """
        ).fetchall()
        return [
            {
                "hour_wib": int(row["hour_wib"]),
                "avg_views": float(row["avg_views"]),
                "post_count": int(row["post_count"]),
            }
            for row in rows
        ]

    def get_top_performing_posts(self, limit: int = 5) -> list[dict[str, Any]]:
        """Return top historical posts by views for hook/style learning."""
        rows = self._conn.execute(
            """
            SELECT caption_snippet, media_type, published_day_wib, published_hour_wib, views, replies, reposts
            FROM insights_history
            ORDER BY views DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]

    def get_media_type_summary(self) -> list[dict[str, Any]]:
        """Return average views grouped by media_type."""
        rows = self._conn.execute(
            """
            SELECT media_type, AVG(views) AS avg_views, COUNT(*) AS post_count
            FROM insights_history
            GROUP BY media_type
            ORDER BY avg_views DESC
            """
        ).fetchall()
        return [
            {
                "media_type": str(row["media_type"]),
                "avg_views": float(row["avg_views"]),
                "post_count": int(row["post_count"]),
            }
            for row in rows
        ]

    def get_hashtag_performance(self, limit: int = 10) -> list[dict[str, Any]]:
        """Return average views per hashtag found in historical captions.

        Hashtags are parsed from caption_snippet (lowercased, deduped per row);
        tags appearing in only one post are skipped as noise.
        """
        rows = self._conn.execute(
            """
            SELECT caption_snippet, views
            FROM insights_history
            WHERE views >= 0
            """
        ).fetchall()
        stats: dict[str, list[int]] = {}
        for row in rows:
            tags = {
                t.lower()
                for t in re.findall(r"#([A-Za-z0-9_]+)", str(row["caption_snippet"] or ""))
            }
            for tag in tags:
                stats.setdefault(tag, []).append(int(row["views"]))
        results = [
            {"hashtag": f"#{tag}", "avg_views": sum(v) / len(v), "post_count": len(v)}
            for tag, v in stats.items()
            if len(v) >= 2
        ]
        results.sort(key=lambda r: r["avg_views"], reverse=True)
        return results[:limit]


class TokenRepository:
    """Data access layer for the `auth_tokens` table."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def save_token(
        self,
        provider: str,
        access_token: str,
        expires_at_utc: str,
    ) -> None:
        """Insert or update an OAuth access token for a provider."""
        now = _utc_now_iso()
        self._conn.execute(
            """
            INSERT INTO auth_tokens (
                provider,
                access_token,
                expires_at_utc,
                updated_at_utc
            ) VALUES (?, ?, ?, ?)
            ON CONFLICT(provider) DO UPDATE SET
                access_token = excluded.access_token,
                expires_at_utc = excluded.expires_at_utc,
                updated_at_utc = excluded.updated_at_utc
            """,
            (provider, access_token, expires_at_utc, now),
        )
        self._conn.commit()


    def get_token(self, provider: str) -> dict[str, Any] | None:
        """Fetch stored token record for a provider, or None if absent."""
        row = self._conn.execute(
            "SELECT * FROM auth_tokens WHERE provider = ?",
            (provider,),
        ).fetchone()
        return dict(row) if row is not None else None


class NicheTrendsRepository:
    """Data access layer for the `niche_trends` table (viral posts from inspiration accounts)."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def upsert_trend(self, source_username: str, post_text: str, popularity: int) -> None:
        """Insert or refresh a harvested viral post from an inspiration account."""
        now = _utc_now_iso()
        self._conn.execute(
            """
            INSERT INTO niche_trends (source_username, post_text, popularity, fetched_at_utc)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(source_username, post_text) DO UPDATE SET
                popularity = excluded.popularity,
                fetched_at_utc = excluded.fetched_at_utc
            """,
            (source_username, post_text, popularity, now),
        )
        self._conn.commit()

    def get_trending_hooks(
        self,
        limit: int = 5,
        niche_keywords: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Return trending niche posts, keyword-matched first then by popularity."""
        rows = self._conn.execute(
            "SELECT source_username, post_text, popularity FROM niche_trends"
        ).fetchall()
        items = [dict(row) for row in rows]
        if niche_keywords:
            lowered = [k.strip().lower() for k in niche_keywords if k.strip()]

            def relevance(item: dict) -> tuple[int, int]:
                text = item["post_text"].lower()
                matches = sum(1 for k in lowered if k in text)
                return (matches, item["popularity"])

            items.sort(key=relevance, reverse=True)
        else:
            items.sort(key=lambda x: x["popularity"], reverse=True)
        return items[:limit]


class NewsRepository:
    """Deduplication state for the News Autoposter: which article links were processed."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def is_seen(self, link: str) -> bool:
        """Return True when the article link was already processed."""
        row = self._conn.execute(
            "SELECT 1 FROM news_seen WHERE link = ?", (link.strip(),)
        ).fetchone()
        return row is not None

    def mark_seen(self, link: str, source: str = "") -> None:
        """Record an article link as processed (idempotent)."""
        self._conn.execute(
            """
            INSERT INTO news_seen (link, source, seen_at_utc)
            VALUES (?, ?, ?)
            ON CONFLICT(link) DO NOTHING
            """,
            (link.strip(), source, _utc_now_iso()),
        )
        self._conn.commit()

class AffiliateProductRepository:
    """State tracking for RapyShop katalog products (posted / dead)."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def get(self, katalog_id: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT katalog_id, state, updated_at_utc FROM affiliate_product_state "
            "WHERE katalog_id = ?",
            (katalog_id,),
        ).fetchone()
        return dict(row) if row is not None else None

    def set_state(self, katalog_id: str, state: str) -> None:
        """Upsert the state ('posted' | 'dead') of a katalog product."""
        self._conn.execute(
            """
            INSERT INTO affiliate_product_state (katalog_id, state, updated_at_utc)
            VALUES (?, ?, ?)
            ON CONFLICT(katalog_id) DO UPDATE SET state = excluded.state,
                updated_at_utc = excluded.updated_at_utc
            """,
            (katalog_id, state, _utc_now_iso()),
        )
        self._conn.commit()

    def count_state(self, state: str) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) FROM affiliate_product_state WHERE state = ?",
            (state,),
        ).fetchone()
        return int(row[0])


class LearningRepository:
    """Stores and retrieves Hermes AI post-mortem learnings from post performance."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def has_learning(self, post_id: int) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM post_learnings WHERE post_id = ?",
            (post_id,),
        ).fetchone()
        return row is not None

    def save_learning(
        self,
        post_id: int,
        views: int,
        verdict: str,
        diagnosis: str,
        lesson: str,
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO post_learnings (post_id, views, verdict, diagnosis, lesson, created_at_utc)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(post_id) DO UPDATE SET
                views = excluded.views,
                verdict = excluded.verdict,
                diagnosis = excluded.diagnosis,
                lesson = excluded.lesson,
                created_at_utc = excluded.created_at_utc
            """,
            (post_id, views, verdict, diagnosis, lesson, _utc_now_iso()),
        )
        self._conn.commit()

    def list_recent_learnings(self, limit: int = 8) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            """
            SELECT post_id, views, verdict, diagnosis, lesson, created_at_utc
            FROM post_learnings
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

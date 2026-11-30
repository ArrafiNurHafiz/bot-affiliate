"""Deterministic best-time engine: pick the highest-view WIB slot from real insights data.

The LLM copywriter suggests a time, but this engine overrides it with a slot
computed from this account's own historical per-hour average views, so the
schedule is driven by evidence rather than model guesses.
"""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

_WIB = ZoneInfo("Asia/Jakarta")

_MIN_GAP_HOURS = 2
_LOOK_AHEAD_DAYS = 3

# Indonesian Threads activity peaks used when no historical data exists yet.
def _candidate_datetimes(hour_wib: int, now_wib: datetime, days: int) -> list[datetime]:
    """Return the next `days` occurrences of hour_wib (WIB), starting today."""
    candidates: list[datetime] = []
    for offset in range(days + 1):
        day = (now_wib + timedelta(days=offset)).date()
        candidate = datetime.combine(day, datetime.min.time()).replace(
            hour=hour_wib, tzinfo=_WIB
        )
        if candidate > now_wib + timedelta(hours=_MIN_GAP_HOURS):
            candidates.append(candidate)
    return candidates


def compute_best_slot_wib(
    heatmap: list[dict],
    now_wib: datetime,
    avoid_datetimes: list[datetime] | None = None,
    look_ahead_days: int = _LOOK_AHEAD_DAYS,
) -> tuple[datetime, str] | None:
    """Pick the next best WIB slot from the hourly heatmap.

    Returns (slot_wib, explanation) or None when the heatmap has no usable
    data (the caller then keeps the copywriter's suggested time).
    Slots that collide with avoid_datetimes (within the min gap) are skipped.
    """
    if not heatmap:
        return None
    avoid = list(avoid_datetimes or [])
    ranked = sorted(
        heatmap,
        key=lambda row: (float(row["avg_views"]), int(row["post_count"])),
        reverse=True,
    )
    for row in ranked[:5]:
        hour = int(row["hour_wib"])
        for slot in _candidate_datetimes(hour, now_wib, look_ahead_days):
            if all(abs(slot - other) >= timedelta(hours=_MIN_GAP_HOURS) for other in avoid):
                explanation = (
                    f"Best-time engine: jam {hour:02d}:00 WIB punya rata-rata "
                    f"{float(row['avg_views']):.0f} views dari {int(row['post_count'])} "
                    "posting historis di jam tersebut."
                )
                return slot, explanation
    return None

from __future__ import annotations
from datetime import datetime, timedelta, timezone

_MAX_AGE_DAYS = 2


def prune_stale_events(supabase_client, max_age_days: int = _MAX_AGE_DAYS) -> int:
    """Delete city_events rows older than max_age_days (by fetched_at).

    Elara is a live-news map, not an archive — sitting on a growing pile of
    week-old rows is exactly what Google Play's News/Magazines policy
    flagged as "static content." A row with a genuine future event_time is
    kept regardless of how stale fetched_at is (an upcoming event shouldn't
    disappear just because it was crawled a while ago), though extraction
    has never actually populated event_time in production yet, so that
    exemption is defensive, not load-bearing, today.
    """
    cutoff = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).isoformat()
    now = datetime.now(timezone.utc).isoformat()
    response = (
        supabase_client.table("city_events")
        .delete()
        .lt("fetched_at", cutoff)
        .or_(f"event_time.is.null,event_time.lt.{now}")
        .execute()
    )
    return len(response.data)

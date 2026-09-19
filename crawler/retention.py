from __future__ import annotations
import logging
from datetime import datetime, timedelta, timezone

from db.supabase_client import get_supabase_client

logger = logging.getLogger(__name__)

_MAX_AGE_DAYS = 2


def prune_stale_events(supabase_client=None, max_age_days: int = _MAX_AGE_DAYS) -> int:
    """Delete city_events rows older than max_age_days (by fetched_at).

    Elara is a live-news map, not an archive — sitting on a growing pile of
    week-old rows is exactly what Google Play's News/Magazines policy
    flagged as "static content." A row with a genuine future event_time is
    kept regardless of how stale fetched_at is (an upcoming event shouldn't
    disappear just because it was crawled a while ago), though extraction
    has never actually populated event_time in production yet, so that
    exemption is defensive, not load-bearing, today.

    Always fetches a FRESH client rather than trusting a passed-in one —
    this job runs once every 24h, and a Supabase client instance held open
    that whole time (as main.py originally passed in, created once at app
    startup) accumulates a connection pool that can go stale over a full
    day of inactivity. The crawl jobs share that same long-lived client
    across dozens of calls each run with per-item error handling, so one
    stale-connection failure barely shows; this job makes exactly ONE
    unprotected call, so the same failure here means the entire prune
    silently does nothing for that cycle — which is exactly what was
    happening: 255 rows had piled up past the 2-day cutoff, some over 2
    weeks old, despite the job showing as correctly scheduled the whole
    time. The supabase_client parameter is kept only for callers (tests,
    manual scripts) that want to inject a specific client explicitly.
    """
    client = supabase_client if supabase_client is not None else get_supabase_client()
    if client is None:
        logger.warning("prune_stale_events: no Supabase client available, skipping")
        return 0

    cutoff = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).isoformat()
    now = datetime.now(timezone.utc).isoformat()
    try:
        response = (
            client.table("city_events")
            .delete()
            .lt("fetched_at", cutoff)
            .or_(f"event_time.is.null,event_time.lt.{now}")
            .execute()
        )
    except Exception:
        logger.exception("prune_stale_events: delete failed")
        return 0
    deleted = len(response.data)
    logger.info("prune_stale_events: deleted %d rows older than %d days", deleted, max_age_days)
    return deleted

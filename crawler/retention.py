from __future__ import annotations
import logging
from datetime import datetime, timedelta, timezone

from db.supabase_client import get_supabase_client

logger = logging.getLogger(__name__)

_MAX_AGE_DAYS = 2


def is_stale_row(row: dict, max_age_days: int = _MAX_AGE_DAYS, now: datetime | None = None) -> bool:
    """True if this city_events row is too old to show a user.

    A row crawled recently can still describe a real-world event that
    already happened well in the past (e.g. a festival-traffic piece
    re-surfaced a year after the festival) — fetched_at alone can't catch
    that, so event_time is checked first when present. A future event_time
    is always kept regardless of how stale fetched_at is (an upcoming
    event shouldn't disappear just because it was crawled a while ago);
    only once event_time has actually passed does its own age (not
    fetched_at's) decide staleness. Falls back to fetched_at only when
    event_time is missing.
    """
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=max_age_days)
    event_time = row.get("event_time")
    if event_time:
        et = datetime.fromisoformat(event_time) if isinstance(event_time, str) else event_time
        if et > now:
            return False
        return et < cutoff
    fetched_at = row["fetched_at"]
    fa = datetime.fromisoformat(fetched_at) if isinstance(fetched_at, str) else fetched_at
    return fa < cutoff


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

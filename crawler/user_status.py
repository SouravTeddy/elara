from __future__ import annotations
import logging
from datetime import datetime, timedelta, timezone

from db.supabase_client import get_supabase_client

logger = logging.getLogger(__name__)

_ACTIVE_WINDOW_DAYS = 30


def sync_user_status(supabase_client=None, active_window_days: int = _ACTIVE_WINDOW_DAYS) -> int:
    """Flip app_users.status to 'dormant' for any device not seen within
    active_window_days. There's no OS-level uninstall signal available
    without push-notification device tokens (not wired up here), so this
    recency cutoff is the standard stand-in every app without that
    infrastructure uses — it's what makes the raw table itself readable for
    investor review instead of needing a separate report built from
    last_seen each time.

    The other direction ('dormant' -> 'active') doesn't need a sweep: it
    happens immediately, inline, the moment a device actually checks back in
    (see the /migrate and /track handlers in main.py setting status='active'
    on every upsert) — no reason to wait for this job to notice a comeback
    when the check-in itself is the ground truth.

    Fetches a fresh client per run rather than trusting a long-lived one —
    same reasoning as prune_stale_events (crawler/retention.py): this runs
    once every 24h, and a connection held open that whole time accumulates a
    pool that can go stale.
    """
    client = supabase_client if supabase_client is not None else get_supabase_client()
    if client is None:
        logger.warning("sync_user_status: no Supabase client available, skipping")
        return 0

    cutoff = (datetime.now(timezone.utc) - timedelta(days=active_window_days)).isoformat()
    try:
        response = (
            client.table("app_users")
            .update({"status": "dormant"})
            .lt("last_seen", cutoff)
            .neq("status", "dormant")
            .execute()
        )
    except Exception:
        logger.exception("sync_user_status: update failed")
        return 0
    updated = len(response.data)
    logger.info("sync_user_status: marked %d device(s) dormant (inactive >%d days)", updated, active_window_days)
    return updated

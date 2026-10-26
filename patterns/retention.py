from __future__ import annotations
import logging
from datetime import datetime, timedelta, timezone

from db.supabase_client import get_supabase_client

logger = logging.getLogger(__name__)

_MAX_PICKED_VIRAL_AGE_DAYS = 7


def prune_stale_viral_picks(supabase_client=None, max_age_days: int = _MAX_PICKED_VIRAL_AGE_DAYS) -> int:
    """Delete picked viral_moment discovery themes older than max_age_days
    (by updated_at, set to now() at pick time — see review_server.py's
    pick_theme) that never got acted on.

    Picking a viral theme has no seeder step by design (CONTENT_RULES.md
    rule 3's whole point is that a picked viral moment gets populated into
    the app by hand, not through an automated pipeline) — so unlike a
    picked recurring-pattern theme, which eventually flips to status
    'seeded' and drops out of the review queue on its own, a picked viral
    theme has no natural exit. Confirmed live: 11 of 16 picked viral themes
    were week-old leftovers from before this existed, sitting there as
    dead clutter with nothing to resolve them. Only status='picked' is
    pruned — a theme still sitting as 'new' hasn't been decided on yet and
    is a separate (not yet handled) question, not an abandoned pick.

    Always fetches a fresh Supabase client, same reasoning as
    prune_stale_events (crawler/retention.py): this runs on a 24h
    scheduler interval, and a client held open that long can go stale."""
    client = supabase_client if supabase_client is not None else get_supabase_client()
    if client is None:
        logger.warning("prune_stale_viral_picks: no Supabase client available, skipping")
        return 0

    cutoff = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).isoformat()
    try:
        response = (
            client.table("city_discovery_themes")
            .delete()
            .eq("theme_type", "viral_moment")
            .eq("status", "picked")
            .lt("updated_at", cutoff)
            .execute()
        )
    except Exception:
        logger.exception("prune_stale_viral_picks: delete failed")
        return 0
    deleted = len(response.data)
    logger.info("prune_stale_viral_picks: deleted %d rows older than %d days", deleted, max_age_days)
    return deleted


_MAX_LIVE_VIRAL_PIN_AGE_DAYS = 7


def prune_stale_live_viral_pins(supabase_client=None, max_age_days: int = _MAX_LIVE_VIRAL_PIN_AGE_DAYS) -> int:
    """Delete live_viral_pins rows older than max_age_days (by created_at,
    set once at publish time — see patterns/live_feed.py's publish_new_viral).

    This is the "every viral pin auto-removed after 7 days" rule actually
    being enforced on the LIVE map for the first time — the existing
    prune_stale_viral_picks above only ever covered picked-but-never-
    published themes sitting in the review queue; a static JS array baked
    into prototype/index.html had no way to expire itself, so a viral pin
    published before this table existed just stayed up indefinitely unless
    someone manually edited the file. Same fresh-client-per-run reasoning
    as prune_stale_events/prune_stale_viral_picks."""
    client = supabase_client if supabase_client is not None else get_supabase_client()
    if client is None:
        logger.warning("prune_stale_live_viral_pins: no Supabase client available, skipping")
        return 0

    cutoff = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).isoformat()
    try:
        response = (
            client.table("live_viral_pins")
            .delete()
            .lt("created_at", cutoff)
            .execute()
        )
    except Exception:
        logger.exception("prune_stale_live_viral_pins: delete failed")
        return 0
    deleted = len(response.data)
    logger.info("prune_stale_live_viral_pins: deleted %d rows older than %d days", deleted, max_age_days)
    return deleted

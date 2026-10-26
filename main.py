from __future__ import annotations
import logging
import os
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import anthropic
from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_MISSED
from apscheduler.schedulers.background import BackgroundScheduler
from dotenv import load_dotenv
from fastapi import FastAPI, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, Response
from postgrest.exceptions import APIError
from pydantic import BaseModel

from city.gazetteer import load_neighborhoods
from crawler.retention import is_stale_row, prune_stale_events
from crawler.scheduler import register_crawl_jobs
from crawler.user_status import sync_user_status
from db.supabase_client import get_supabase_client
from patterns.retention import prune_stale_viral_picks, prune_stale_live_viral_pins
from share import render_share_page
from share_image import render_share_image

load_dotenv()

# Without this, every logger.info() call in this file and crawler/ (including
# the "Crawl complete for %s" line that should print after every scheduled
# run) is silently dropped — Python's root logger has no handler by default,
# so anything below WARNING never reaches Railway's captured output at all.
# Discovered while trying to diagnose why the crawl scheduler's second cycle
# never fired: the historical logs had zero scheduler-related lines in
# either direction, working or broken, because nothing below an actual
# unhandled exception was ever being recorded in the first place.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

logger = logging.getLogger(__name__)

_scheduler = BackgroundScheduler()

# All 7 cities on the same cadence ahead of store review/launch — the
# earlier split (Bangalore every 4h, the other 6 at 12h since they had
# "no real usage yet") left Mumbai/Delhi/Chennai/Hyderabad thin enough
# that a reviewer choosing one as their free home city during onboarding
# could land on an empty map. Revisit splitting this again once there's
# real per-city traffic data to justify it.
# Dropped further to once a day (24h) — first cut to twice daily (12h)
# from every 4h to control Anthropic API spend (7 cities x every 4h was
# burning through the credit balance fast enough to cause a full day of
# silent zero-writes once — see crawler/extract_news.py/extract_events.py's
# exception logging, added after that incident); this cuts it again. Still
# comfortably inside the 2-day retention window (crawler/retention.py) and
# Google Play's staleness bar — each story gets a full day before its
# fetched_at ages toward the prune cutoff, not right up against it.
# register_crawl_jobs forces next_run_time=now for each job (see its own
# comment in crawler/scheduler.py) — the assumption that IntervalTrigger
# fires immediately on registration by default turned out to be wrong,
# and every city sat with zero crawls for a full 4-hour window after
# every deploy until that fix. This comment used to make the same wrong
# claim; corrected here too so it doesn't mislead the next reader.
_MONITORED_CITIES = [
    ("bangalore", "Bangalore"), ("mumbai", "Mumbai"), ("delhi", "Delhi"),
    ("chennai", "Chennai"), ("hyderabad", "Hyderabad"), ("pune", "Pune"),
    ("kolkata", "Kolkata"),
]


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Kill switch for local testing — set CRAWLER_ENABLED=false in .env to
    # skip scheduling entirely (no immediate first-run crawl on startup),
    # and work against whatever's already cached in Supabase instead.
    if os.environ.get("CRAWLER_ENABLED", "true").lower() == "false":
        logger.info("CRAWLER_ENABLED=false — crawl scheduler not started")
        yield
        return

    serper_api_key = os.environ.get("SERPER_API_KEY", "")
    anthropic_api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not serper_api_key or not anthropic_api_key:
        yield  # local/dev without keys — skip scheduling, don't crash
        return

    supabase_client = get_supabase_client()
    if supabase_client is None:
        logger.warning(
            "SUPABASE_URL/SUPABASE_SERVICE_KEY are not set — the crawl "
            "scheduler will run but every crawled row will be silently "
            "discarded instead of persisted."
        )

    anthropic_client = anthropic.Anthropic(api_key=anthropic_api_key)
    register_crawl_jobs(
        _scheduler,
        cities=_MONITORED_CITIES,
        supabase_client=supabase_client,
        anthropic_client=anthropic_client,
        serper_api_key=serper_api_key,
        interval_minutes=24 * 60,
    )
    if supabase_client is not None:
        # Elara is a live-news map, not an archive — Google Play's rejection
        # specifically flagged static/stale content, and Bangalore alone had
        # accumulated 9-10 day old rows before this existed. Runs on the
        # same cadence as the crawl jobs (cheap DELETE, no reason to
        # space it out further) and next_run_time=now so the existing
        # backlog gets cleaned up on this deploy, not 4 hours from now —
        # same reasoning as register_crawl_jobs's own next_run_time fix.
        # No kwargs here deliberately — prune_stale_events fetches its own
        # fresh Supabase client per run instead of reusing this one held
        # open across 24h gaps between runs (see its own docstring: that
        # was the actual reason it had been silently no-op'ing on its
        # scheduled runs for over a week, with 255 rows piling up well
        # past the retention cutoff despite showing as correctly scheduled
        # the whole time).
        _scheduler.add_job(
            prune_stale_events,
            trigger="interval",
            minutes=24 * 60,
            id="prune_stale_events",
            replace_existing=True,
            next_run_time=datetime.now(),
        )
        # Same cadence/pattern as prune_stale_events above — this is the
        # 'active' -> 'dormant' half of app_users.status (the reverse
        # direction happens inline on check-in, see /migrate and /track
        # below). next_run_time=now so the initial backfill from the
        # migration isn't the only time this ever runs.
        _scheduler.add_job(
            sync_user_status,
            trigger="interval",
            minutes=24 * 60,
            id="sync_user_status",
            replace_existing=True,
            next_run_time=datetime.now(),
        )
        # Same cadence/pattern as prune_stale_events above. Picking a viral
        # theme has no seeder step by design (see patterns/CONTENT_RULES.md
        # rule 3) — a picked viral theme never naturally leaves the review
        # queue the way a seeded recurring-pattern one does, so without this
        # it just accumulates as dead clutter forever (confirmed live: 11 of
        # 16 picked viral themes were week-old leftovers from before this
        # existed). Only 'picked' viral themes age out — an undecided 'new'
        # one is a separate question this job doesn't touch.
        _scheduler.add_job(
            prune_stale_viral_picks,
            trigger="interval",
            minutes=24 * 60,
            id="prune_stale_viral_picks",
            replace_existing=True,
            next_run_time=datetime.now(),
        )
        # The actual "7-day auto-remove" rule enforced on the live map
        # itself — see prune_stale_live_viral_pins's own docstring for why
        # this is new and prune_stale_viral_picks above was never this.
        _scheduler.add_job(
            prune_stale_live_viral_pins,
            trigger="interval",
            minutes=24 * 60,
            id="prune_stale_live_viral_pins",
            replace_existing=True,
            next_run_time=datetime.now(),
        )
    # A scheduled job errors independently of anything inside run_crawl_cycle
    # itself (that function already catches and logs its own per-item
    # failures) — this catches failures in the job dispatch mechanism itself,
    # plus EVENT_JOB_MISSED, which fires if a job's next run was skipped
    # entirely (e.g. still "running" under max_instances=1). Neither was
    # being observed before; the credit-balance outage that actually
    # explained the last stall was found by testing the API key directly,
    # not from anything the scheduler itself reported — this closes that gap.
    def _log_scheduler_event(event):
        job_id = getattr(event, "job_id", "?")
        if event.code == EVENT_JOB_MISSED:
            logger.warning("Scheduled job missed: %s (scheduled for %s)", job_id, event.scheduled_run_time)
        else:
            logger.error("Scheduled job errored: %s", job_id, exc_info=event.exception)
    _scheduler.add_listener(_log_scheduler_event, EVENT_JOB_ERROR | EVENT_JOB_MISSED)

    if not _scheduler.running:
        _scheduler.start()

    yield

    if _scheduler.running:
        _scheduler.shutdown(wait=False)


app = FastAPI(lifespan=lifespan)
# Locked to the real frontend: elara.uncoverroads.com (the real domain,
# confirmed resolving), the Vercel project's original production domain
# and its two stable account/branch aliases (kept as fallback — Vercel
# still serves them even now that the custom domain is primary), plus a
# regex covering every per-branch/PR preview URL Vercel generates for this
# same project (they all share the "-souravbis93-9101s-projects.vercel.app"
# suffix) OR any localhost/127.0.0.1 port. That last part matters even
# though prototype/index.html's own _isLocalHost check already routes a
# local frontend to a local :8000 backend — that assumption only holds
# when the frontend is ALSO served from :8000 (same-origin, no CORS
# involved at all). The moment the frontend is served from a separate
# static server on its own port (e.g. `python -m http.server` on :8913,
# this backend on :8000), that's a genuine cross-origin request and gets
# silently blocked without an explicit allowance here — exactly what
# broke local walkthrough testing.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://elara.uncoverroads.com",
        "https://elara-eosin.vercel.app",
        "https://elara-souravbis93-9101s-projects.vercel.app",
        "https://elara-git-main-souravbis93-9101s-projects.vercel.app",
        # The two native-app origins: Android's WebView sends this exact
        # origin (server.androidScheme:"https" in capacitor.config.json,
        # with NO port — unlike a local dev server, so the port-requiring
        # regex below never matched it), and iOS defaults to Capacitor's
        # own capacitor:// scheme since no ios.scheme override is set.
        # Both were being rejected as "Disallowed CORS origin" (a 400 on
        # every OPTIONS preflight) since the app first existed — /track
        # and /migrate have never actually worked from either shipped
        # native build until this fix.
        "https://localhost",
        "capacitor://localhost",
    ],
    allow_origin_regex=r"(https://elara-[a-z0-9]+-souravbis93-9101s-projects\.vercel\.app)|(https?://(localhost|127\.0\.0\.1)(:\d+)?)",
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


# An unhandled exception propagating past this point bypasses CORSMiddleware
# entirely — it wraps the app, but only gets a chance to attach headers to a
# response that actually comes back through it, not to an ASGI-level
# exception. That's exactly how a genuine backend failure (e.g. the
# HTTP/2-to-Supabase ConnectionTerminated error this was added after) ends
# up in the browser console as a confusing "blocked by CORS policy" message
# instead of the real 500 — the fetch fails before any CORS header was ever
# attached, and the browser can't tell the difference. Registering a
# catch-all handler converts any unhandled exception into a normal response
# BEFORE it leaves the routing layer, so CORSMiddleware sees a real response
# and attaches the header correctly regardless of what actually broke.
@app.exception_handler(Exception)
async def _unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled exception on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/debug/scheduler")
def debug_scheduler() -> dict:
    # Temporary introspection endpoint added while diagnosing the crawl
    # scheduler silently missing its second scheduled cycle after the
    # next_run_time=now fix made the first cycle fire correctly. Exposes
    # each job's next_run_time and pending state directly from the live
    # BackgroundScheduler instance so we don't have to guess from logs.
    return {
        "scheduler_running": _scheduler.running,
        "jobs": [
            {
                "id": job.id,
                "next_run_time": job.next_run_time.isoformat() if job.next_run_time else None,
                "pending": job.pending,
            }
            for job in _scheduler.get_jobs()
        ],
    }


_CITY_FEED_PAGE_SIZE = 200


@app.get("/city-feed")
def city_feed(city: str = Query(...), offset: int = Query(0, ge=0)) -> list[dict]:
    # Bangalore alone already has 475 rows — well past one page — so the
    # frontend needs real pagination (offset), not just a bigger limit.
    # It fetches page 0 on city load and pages in more once the user has
    # engaged with enough of what's already on screen (see openSheet's
    # interaction counter in prototype/index.html).
    supabase = get_supabase_client()
    if supabase is None:
        return []
    response = (
        supabase.table("city_events")
        .select("*")
        .eq("city", city)
        .order("fetched_at", desc=True)
        .range(offset, offset + _CITY_FEED_PAGE_SIZE - 1)
        .execute()
    )
    # Second, independent safeguard on top of prune_stale_events — a row
    # reaching users can't depend on that nightly delete job succeeding
    # (it's been silently failing in prod: 39% of rows are past the 2-day
    # cutoff right now despite the job showing as scheduled). This filters
    # at read time regardless of what's actually still sitting in the table.
    return [row for row in response.data if not is_stale_row(row)]


@app.get("/pattern-feed")
def pattern_feed(city: str = Query(...)) -> list[dict]:
    """Live-serving endpoint for pattern pins — replaces the old
    REAL_EXTRA_PINS/PATTERN_DATA static arrays baked into
    prototype/index.html. A pattern appears here the moment
    patterns/live_feed.py's publish_new_patterns sets its
    published_pin_id; it stops appearing the moment that row (or its
    published_pin_id) is cleared — no app update needed either way, same
    as /city-feed already works for regular news."""
    from patterns.live_feed import build_episode_dict
    from city.gazetteer import load_neighborhoods

    supabase = get_supabase_client()
    if supabase is None:
        return []
    patterns = (
        supabase.table("city_patterns").select("*")
        .eq("city", city)
        .not_.is_("published_pin_id", "null")
        .execute().data
    )
    if not patterns:
        return []
    try:
        nb_by_id = {nb.id: nb for nb in load_neighborhoods(city)}
    except ValueError:
        nb_by_id = {}

    pattern_ids = [p["id"] for p in patterns]
    all_episodes = (
        supabase.table("city_pattern_episodes").select("*")
        .in_("pattern_id", pattern_ids)
        .execute().data
    )
    episodes_by_pattern: dict[str, list[dict]] = {}
    for e in all_episodes:
        episodes_by_pattern.setdefault(e["pattern_id"], []).append(e)

    result = []
    for p in patterns:
        nb = nb_by_id.get(p.get("neighborhood"))
        if nb is None:
            continue  # same as the old populate script — can't place a pin with no coordinates
        result.append({
            "id": p["published_pin_id"], "category": "pattern", "city": p["city"],
            "neighborhood": nb.name, "lat": nb.lat, "lng": nb.lon,
            "headline": p["headline"], "subtitle": p["frame"], "source_name": "Multiple Sources",
            "tone": p.get("tone"), "categoryHint": p.get("category_hint"),
            "upvotes": p.get("upvotes", 0),
            "episodes": [build_episode_dict(e) for e in episodes_by_pattern.get(p["id"], [])],
        })
    return result


@app.get("/viral-feed")
def viral_feed(city: str = Query(...)) -> list[dict]:
    """Live-serving endpoint for viral-moment pins — see pattern_feed's
    docstring, same idea. Rows expire on their own via
    prune_stale_live_viral_pins (7 days), so a stale viral pin
    disappearing needs no app update either."""
    supabase = get_supabase_client()
    if supabase is None:
        return []
    rows = supabase.table("live_viral_pins").select("*").eq("city", city).execute().data
    return [
        {
            "id": r["id"], "category": "viral", "city": r["city"],
            "neighborhood": r.get("neighborhood"), "lat": r["lat"], "lng": r["lng"],
            "headline": r["headline"], "subtitle": r["subtitle"],
            "source_name": r["source_name"], "sources": r.get("sources") or [],
            "badgeTag": r.get("badge_tag"),
        }
        for r in rows
    ]


def _fetch_story(story_id: str) -> dict | None:
    supabase = get_supabase_client()
    if supabase is None:
        return None
    try:
        response = supabase.table("city_events").select("*").eq("id", story_id).limit(1).execute()
        return response.data[0] if response.data else None
    except Exception:
        # A malformed story_id (not a valid uuid) raises a Postgres type
        # error via PostgREST rather than just returning no rows — treat
        # that the same as "not found" instead of a 500.
        logger.warning("_fetch_story: lookup failed for story_id=%s", story_id, exc_info=True)
        return None


@app.get("/s/{story_id}", response_class=HTMLResponse)
def share_preview(story_id: str, request: Request) -> str:
    """Public, no-app-required preview a shared story link opens to —
    headline + partial body, then a straight-to-source "Read full story"
    button (no gate), with a quiet "open Elara" hook underneath. See
    share.py for the actual page; this route just fetches the row."""
    image_url = f"{str(request.base_url).rstrip('/')}/s/{story_id}/image.png"
    return render_share_page(_fetch_story(story_id), image_url)


@app.get("/s/{story_id}/image.png")
def share_preview_image(story_id: str) -> Response:
    """The branded card image share_preview's og:image/twitter:image point
    at — generated on the fly (Pillow, see share_image.py), not cached on
    disk. Falls back to a plain not-found card rather than a broken image
    if the story's gone, since link-preview scrapers won't render alt text."""
    item = _fetch_story(story_id)
    if item is None:
        item = {"headline": "This story isn't around anymore", "subtitle": "", "category": "news", "neighborhood": None}
    png_bytes = render_share_image(item)
    return Response(content=png_bytes, media_type="image/png")


def _fetch_pattern(pattern_id: str) -> dict | None:
    """Same shape _fetch_story returns (headline/subtitle/category/
    neighborhood/source_url), adapted from city_patterns' own column names
    so render_share_page/render_share_image can stay generic instead of
    growing a city_patterns-specific branch."""
    supabase = get_supabase_client()
    if supabase is None:
        return None
    try:
        response = supabase.table("city_patterns").select("*").eq("id", pattern_id).limit(1).execute()
        if not response.data:
            return None
        row = response.data[0]
        return {
            "headline": row.get("headline") or row.get("place_label"),
            "subtitle": row.get("frame") or "",
            "category": row.get("category_hint") or "civic",
            "neighborhood": row.get("place_label") or "",
            "source_url": None,  # a pattern has many sources, not one canonical link — falls back to APP_URL
        }
    except Exception:
        logger.warning("_fetch_pattern: lookup failed for pattern_id=%s", pattern_id, exc_info=True)
        return None


@app.get("/s/pattern/{pattern_id}", response_class=HTMLResponse)
def share_pattern_preview(pattern_id: str, request: Request) -> str:
    """Same public no-app-required preview as share_preview, for a pattern
    pin's "Known Issue" story instead of a single city_events article."""
    image_url = f"{str(request.base_url).rstrip('/')}/s/pattern/{pattern_id}/image.png"
    return render_share_page(_fetch_pattern(pattern_id), image_url)


@app.get("/s/pattern/{pattern_id}/image.png")
def share_pattern_preview_image(pattern_id: str) -> Response:
    item = _fetch_pattern(pattern_id)
    if item is None:
        item = {"headline": "This story isn't around anymore", "subtitle": "", "category": "civic", "neighborhood": None}
    png_bytes = render_share_image(item)
    return Response(content=png_bytes, media_type="image/png")


@app.get("/city/{city_id}/neighborhoods")
def city_neighborhoods(city_id: str) -> list[dict]:
    try:
        neighborhoods = load_neighborhoods(city_id)
    except ValueError:
        return []
    return [{"id": n.id, "name": n.name, "lat": n.lat, "lon": n.lon} for n in neighborhoods]


# Same ladder as COST_LADDER in prototype/index.html (search that file for
# this exact comment if you change either one — they must stay in sync).
# The frontend's copy only drives what the UI *shows* (labels, ready-glow);
# this copy is what actually gets charged, since the frontend can no longer
# be trusted to report its own points/unlocked_count.
COST_LADDER = [20, 200, 1000, 4000, 10000, 20000]

# Generous but bounded — a real person reading pins can't realistically
# exceed this; a script hammering /track can't get unlimited points by
# spamming point-granting events past this rate, since events earned beyond
# it are simply rejected rather than recorded. Applied to every event_type
# that awards points via /track (see _track_rate_limited and its call sites
# below) — this used to only guard point_earned, which left share_news,
# pattern_upvote, and share_pattern free to farm at any rate as long as
# each call used a fresh story_id/pattern_id to dodge the per-item unique
# index. A per-item dedup stops a device re-claiming the SAME item; this
# rate limit is what actually bounds how many DIFFERENT (real or fake)
# items one device can claim per minute.
MAX_POINT_EVENTS_PER_MINUTE = 20


def _track_rate_limited(supabase, device_id: str, event_type: str) -> bool:
    one_min_ago = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    recent = (
        supabase.table("app_events")
        .select("id", count="exact")
        .eq("device_id", device_id)
        .eq("event_type", event_type)
        .gte("created_at", one_min_ago)
        .execute()
    )
    return (recent.count or 0) >= MAX_POINT_EVENTS_PER_MINUTE


# In-memory, per-process sliding-window limiter for endpoints that aren't
# keyed by an app_events row (so _track_rate_limited's DB-backed approach
# doesn't apply) — /migrate and /referral. Fine for this single-instance
# deployment (see Procfile: one `uvicorn main:app` process); resets on
# restart/redeploy, which just means a fresh window, not an exploitable gap,
# since a redeploy isn't something an attacker controls.
_rate_limit_buckets: dict[str, list[float]] = {}


def _ip_rate_limited(key: str, max_per_window: int, window_seconds: int) -> bool:
    now = time.monotonic()
    bucket = _rate_limit_buckets.setdefault(key, [])
    cutoff = now - window_seconds
    while bucket and bucket[0] < cutoff:
        bucket.pop(0)
    if len(bucket) >= max_per_window:
        return True
    bucket.append(now)
    return False

_KNOWN_EVENT_TYPES = {
    "session_start", "point_earned", "city_unlock", "feedback_click", "about_us_click",
    "share_app_click", "share_news", "city_switch",
    # Broader interaction coverage — none of these award points or touch
    # points/unlocked_count, they're pure analytics rows (see the plain
    # else-branch at the bottom of track_event, which just inserts and
    # returns without touching the user row for any event_type not
    # explicitly handled above it).
    "story_open", "source_click", "topic_filter_toggle", "near_me_used",
    "points_panel_open", "unlock_cta_click", "menu_open",
    "copy_app_link_click", "privacy_click", "terms_click", "onboarding_city_selected",
    "delete_data_click",
    "pattern_upvote", "share_pattern",
    # Pattern-pin equivalents of story_open/source_click above — same pure
    # analytics coverage a regular news sheet already gets, just scoped to
    # a pattern_id instead of a story_id.
    "pattern_open", "pattern_source_click",
}

SHARE_NEWS_POINTS = 10
REFERRAL_POINTS = 50
PATTERN_UPVOTE_POINTS = 5


def _unlock_cost(unlocked_count: int) -> int:
    return COST_LADDER[min(unlocked_count, len(COST_LADDER) - 1)]


def _get_user_row(supabase, device_id: str) -> dict:
    existing = supabase.table("app_users").select("*").eq("device_id", device_id).execute()
    if existing.data:
        return existing.data[0]
    return {"device_id": device_id, "points": 0, "unlocked_count": 0}


class MigrateRequest(BaseModel):
    device_id: str
    points: int
    unlocked_count: int
    platform: str | None = None  # 'ios' | 'android' | 'web', from Capacitor.getPlatform()


def _referral_credits_count(supabase, device_id: str) -> int:
    """How many times this device has been credited as a REFERRER (not as
    the one who got referred) — used so a device can notice "someone new
    opened my invite link" on its next launch, since there's no real-time
    push to tell it the moment that happens elsewhere."""
    res = (
        supabase.table("app_events")
        .select("id", count="exact")
        .eq("device_id", device_id)
        .eq("event_type", "referral_credit")
        .execute()
    )
    return res.count or 0


@app.post("/migrate")
def migrate_local_state(req: MigrateRequest, request: Request) -> dict:
    """One-time import of a device's pre-existing localStorage points into
    the server record. Only works while the server has no row for this
    device yet — once it exists, this is a no-op, so calling it again can't
    be used to reset/inflate a device's balance. Also doubles as the
    "check in on launch" call every device already makes, so this is where
    referral_credits_count rides along too."""
    # device_id is entirely client-supplied with no identity proof behind
    # it — without this, a script could loop with a fresh random device_id
    # every call and mint unlimited brand-new accounts, each instantly
    # getting up to COST_LADDER[-1] points and every city unlocked for
    # free (the existing-device check below only stops re-running this for
    # the SAME device, not a flood of new ones). IP-based since there's
    # nothing else to key on here; generous enough for a real household
    # setting up several devices behind one NAT.
    if _ip_rate_limited(f"migrate:{request.client.host if request.client else 'unknown'}", max_per_window=10, window_seconds=3600):
        return {"status": "rejected", "reason": "rate_limited", "points": 0, "unlocked_count": 0, "referral_credits_count": 0}

    supabase = get_supabase_client()
    if supabase is None:
        return {"status": "skipped", "points": req.points, "unlocked_count": req.unlocked_count, "referral_credits_count": 0}

    existing = supabase.table("app_users").select("device_id").eq("device_id", req.device_id).execute()
    if existing.data:
        row = _get_user_row(supabase, req.device_id)
        return {
            "status": "already_exists", "points": row["points"], "unlocked_count": row["unlocked_count"],
            "referral_credits_count": _referral_credits_count(supabase, req.device_id),
        }

    points = max(0, min(req.points, COST_LADDER[-1]))  # sanity-clamp an implausible pre-existing value
    unlocked_count = max(0, min(req.unlocked_count, len(COST_LADDER)))
    try:
        insert_row = {
            "device_id": req.device_id,
            "points": points,
            "unlocked_count": unlocked_count,
            "last_seen": datetime.now(timezone.utc).isoformat(),
            "status": "active",  # a check-in is unambiguous proof of life; sync_user_status handles the reverse (active -> dormant) on a schedule
        }
        if req.platform:
            insert_row["platform"] = req.platform
        supabase.table("app_users").insert(insert_row).execute()
    except APIError as e:
        # Two /migrate calls for the same brand-new device landing close
        # enough together both pass the existence check above before
        # either has inserted — the loser hits a duplicate-key error on
        # app_users_pkey. That's not a real failure, just this same
        # request arriving twice; fall back to the now-real row instead
        # of surfacing a 500 (which also breaks CORS on the response,
        # since FastAPI's default 500 handler doesn't carry the
        # CORSMiddleware headers, so the browser reports a confusing
        # "CORS error" that's actually this exception).
        if e.code != "23505":
            raise
        row = _get_user_row(supabase, req.device_id)
        return {
            "status": "already_exists", "points": row["points"], "unlocked_count": row["unlocked_count"],
            "referral_credits_count": _referral_credits_count(supabase, req.device_id),
        }
    return {
        "status": "ok", "points": points, "unlocked_count": unlocked_count,
        "referral_credits_count": _referral_credits_count(supabase, req.device_id),
    }


@app.get("/state")
def get_state(device_id: str = Query(...)) -> dict:
    supabase = get_supabase_client()
    if supabase is None:
        return {"status": "skipped", "points": 0, "unlocked_count": 0}
    row = _get_user_row(supabase, device_id)
    return {"status": "ok", "points": row["points"], "unlocked_count": row["unlocked_count"]}


class TrackEvent(BaseModel):
    device_id: str
    event_type: str
    city: str | None = None
    platform: str | None = None  # 'ios' | 'android' | 'web', from Capacitor.getPlatform()
    metadata: dict = {}


@app.post("/track")
def track_event(event: TrackEvent) -> dict:
    supabase = get_supabase_client()
    if supabase is None:
        return {"status": "skipped"}  # local/dev without keys — no-op, not an error

    if event.event_type not in _KNOWN_EVENT_TYPES:
        return {"status": "rejected", "reason": "unknown_event_type"}

    row = _get_user_row(supabase, event.device_id)
    points = row["points"]
    unlocked_count = row["unlocked_count"]

    if event.event_type == "point_earned":
        if _track_rate_limited(supabase, event.device_id, "point_earned"):
            return {"status": "rejected", "reason": "rate_limited", "points": points, "unlocked_count": unlocked_count}
        points += 1

    elif event.event_type == "city_unlock":
        cost = _unlock_cost(unlocked_count)
        if points < cost:
            return {
                "status": "rejected", "reason": "insufficient_points",
                "points": points, "unlocked_count": unlocked_count,
            }
        points -= cost
        unlocked_count += 1

    elif event.event_type == "share_news":
        # +10 once per (device, story) — enforced atomically by a partial
        # unique index on (device_id, story_id) WHERE event_type=
        # 'share_news' (db/migrations/001_atomic_share_dedup.sql), not a
        # check-then-insert race. The old SELECT-then-conditionally-INSERT
        # pattern let concurrent/rapid-fire taps on Share all pass the
        # "already shared?" check before any of them finished writing —
        # confirmed via 10 truly concurrent requests all returning "ok"
        # instead of 9 being correctly rejected, i.e. an unlimited
        # points-farming exploit. Inserting the event row FIRST and
        # catching the unique-violation makes Postgres itself the single
        # source of truth: at most one concurrent request can ever win.
        story_id = event.metadata.get("story_id")
        if not story_id:
            return {"status": "rejected", "reason": "missing_story_id", "points": points, "unlocked_count": unlocked_count}
        # The per-(device, story) unique index below only stops a device
        # re-claiming the SAME story; nothing previously stopped a script
        # from looping with a fresh/fake story_id every call for unlimited
        # points. Two defenses: real-story check, plus a rate limit that
        # bounds how many DIFFERENT (real or fake) stories one device can
        # claim per minute even if it keeps inventing new ids.
        if _track_rate_limited(supabase, event.device_id, "share_news"):
            return {"status": "rejected", "reason": "rate_limited", "points": points, "unlocked_count": unlocked_count}
        if not _fetch_story(story_id):
            return {"status": "rejected", "reason": "unknown_story_id", "points": points, "unlocked_count": unlocked_count}
        try:
            supabase.table("app_events").insert({
                "device_id": event.device_id,
                "event_type": "share_news",
                "metadata": event.metadata,
                "story_id": story_id,
            }).execute()
        except APIError as e:
            if e.code == "23505":
                return {"status": "rejected", "reason": "already_shared", "points": points, "unlocked_count": unlocked_count}
            raise
        points += SHARE_NEWS_POINTS
        user_row = {
            "device_id": event.device_id,
            "points": points,
            "unlocked_count": unlocked_count,
            "last_seen": datetime.now(timezone.utc).isoformat(),
            "status": "active",
        }
        if event.city is not None:
            user_row["city"] = event.city
        if event.platform:
            user_row["platform"] = event.platform
        supabase.table("app_users").upsert(user_row, on_conflict="device_id").execute()
        return {"status": "ok", "points": points, "unlocked_count": unlocked_count}

    elif event.event_type == "pattern_upvote":
        # +5, once per (device, pattern) — same atomic insert-first pattern
        # as share_news (db/migrations/008_pattern_upvotes.sql). No human
        # review gate here: unlike a pattern's headline/episodes, "does a
        # real person relate to this" has no wrong answer for Claude to get
        # near, there's nothing to review.
        pattern_id = event.metadata.get("pattern_id")
        if not pattern_id:
            return {"status": "rejected", "reason": "missing_pattern_id", "points": points, "unlocked_count": unlocked_count}
        # Same reasoning as share_news above — bounds how many fake
        # pattern_ids one device can farm per minute even without the
        # unique index catching a repeat. NOTE: unlike share_news, there's
        # no real-pattern existence check here — the frontend's hand-copied
        # pattern pins use slug ids (e.g. 'pt-agara') that don't match
        # city_patterns' real UUID ids, so a strict check would reject
        # every legitimate upvote too. Flagged separately; needs an id
        # reconciliation before that check can be safely added.
        if _track_rate_limited(supabase, event.device_id, "pattern_upvote"):
            return {"status": "rejected", "reason": "rate_limited", "points": points, "unlocked_count": unlocked_count}
        try:
            supabase.table("app_events").insert({
                "device_id": event.device_id,
                "event_type": "pattern_upvote",
                "metadata": event.metadata,
                "pattern_id": pattern_id,
            }).execute()
        except APIError as e:
            if e.code == "23505":
                return {"status": "rejected", "reason": "already_upvoted", "points": points, "unlocked_count": unlocked_count}
            raise
        points += PATTERN_UPVOTE_POINTS
        # Not a single atomic increment (no DB function for it, and this
        # project's convention elsewhere is plain select/update, not rpc) —
        # a true race between two different devices upvoting the same
        # pattern in the same instant could drop one increment. The count
        # only drives a cosmetic pin fill-level, not anything security- or
        # money-critical, so that's an acceptable cosmetic risk; the actual
        # abuse vector (one device voting more than once) is what the
        # unique index above fully closes.
        pattern_row = supabase.table("city_patterns").select("upvotes").eq("id", pattern_id).limit(1).execute()
        new_upvotes = (pattern_row.data[0]["upvotes"] if pattern_row.data else 0) + 1
        supabase.table("city_patterns").update({"upvotes": new_upvotes}).eq("id", pattern_id).execute()
        user_row = {
            "device_id": event.device_id,
            "points": points,
            "unlocked_count": unlocked_count,
            "last_seen": datetime.now(timezone.utc).isoformat(),
            "status": "active",
        }
        if event.city is not None:
            user_row["city"] = event.city
        if event.platform:
            user_row["platform"] = event.platform
        supabase.table("app_users").upsert(user_row, on_conflict="device_id").execute()
        return {"status": "ok", "points": points, "unlocked_count": unlocked_count, "upvotes": new_upvotes}

    elif event.event_type == "share_pattern":
        # +10 once per (device, pattern) — identical shape to share_news,
        # just keyed by pattern_id instead of story_id (same migration as
        # pattern_upvote above).
        pattern_id = event.metadata.get("pattern_id")
        if not pattern_id:
            return {"status": "rejected", "reason": "missing_pattern_id", "points": points, "unlocked_count": unlocked_count}
        if _track_rate_limited(supabase, event.device_id, "share_pattern"):
            return {"status": "rejected", "reason": "rate_limited", "points": points, "unlocked_count": unlocked_count}
        try:
            supabase.table("app_events").insert({
                "device_id": event.device_id,
                "event_type": "share_pattern",
                "metadata": event.metadata,
                "pattern_id": pattern_id,
            }).execute()
        except APIError as e:
            if e.code == "23505":
                return {"status": "rejected", "reason": "already_shared", "points": points, "unlocked_count": unlocked_count}
            raise
        points += SHARE_NEWS_POINTS
        user_row = {
            "device_id": event.device_id,
            "points": points,
            "unlocked_count": unlocked_count,
            "last_seen": datetime.now(timezone.utc).isoformat(),
            "status": "active",
        }
        if event.city is not None:
            user_row["city"] = event.city
        if event.platform:
            user_row["platform"] = event.platform
        supabase.table("app_users").upsert(user_row, on_conflict="device_id").execute()
        return {"status": "ok", "points": points, "unlocked_count": unlocked_count}

    user_row = {
        "device_id": event.device_id,
        "points": points,
        "unlocked_count": unlocked_count,
        "last_seen": datetime.now(timezone.utc).isoformat(),
        "status": "active",
    }
    if event.city is not None:
        user_row["city"] = event.city
    if event.platform:
        user_row["platform"] = event.platform
    supabase.table("app_users").upsert(user_row, on_conflict="device_id").execute()

    supabase.table("app_events").insert({
        "device_id": event.device_id,
        "event_type": event.event_type,
        "metadata": event.metadata,
    }).execute()

    return {"status": "ok", "points": points, "unlocked_count": unlocked_count}


class ReferralRequest(BaseModel):
    referred_device_id: str
    referrer_device_id: str


@app.post("/referral")
def credit_referral(req: ReferralRequest, request: Request) -> dict:
    """Called once by a NEW visitor's device when it opens the app via
    someone else's share link (?ref=<referrer_device_id>) — credits BOTH
    the referrer AND the caller (mutual, +50 each), which is why this
    can't just be a /track event (those only ever credit event.device_id's
    own account, never a second, different account).

    De-duped per referred device: the frontend also guards this with a
    localStorage flag so it only ever calls this once, but the guard lives
    here too since a client-side flag alone isn't trustworthy — someone
    could clear localStorage and revisit the same link to farm more
    credits otherwise."""
    supabase = get_supabase_client()
    if supabase is None:
        return {"status": "skipped"}

    if req.referred_device_id == req.referrer_device_id:
        return {"status": "rejected", "reason": "self_referral"}

    # Both device_ids are entirely client-supplied — without rate limiting,
    # a script controlling both ends (its own referrer_device_id, plus a
    # fresh random referred_device_id every call) could loop this for
    # unbounded +50s, since the per-referred-device dedup below only stops
    # re-claiming the SAME fake id, not minting new ones. Two keys: IP
    # (catches bulk scripting from one source) and referrer_device_id
    # (catches the same target account being farmed from multiple IPs).
    client_ip = request.client.host if request.client else "unknown"
    if _ip_rate_limited(f"referral_ip:{client_ip}", max_per_window=20, window_seconds=3600):
        return {"status": "rejected", "reason": "rate_limited"}
    if _ip_rate_limited(f"referral_referrer:{req.referrer_device_id}", max_per_window=20, window_seconds=3600):
        return {"status": "rejected", "reason": "rate_limited"}

    # NOTE: deliberately NOT requiring the referred device to already have
    # an app_users row — checked the frontend's boot order first: the
    # referral-capture IIFE (prototype/index.html, "Capture ?ref=... on
    # load") fires immediately on script parse, before /migrate ever runs
    # for this device. A brand-new visitor arriving via a referral link
    # has NO prior footprint by definition, and _get_user_row below already
    # handles that correctly (defaults to 0/0, then upserts a fresh row) —
    # an existence check here would reject every real referral, not just
    # fake ones.
    already_credited = (
        supabase.table("app_events")
        .select("id", count="exact")
        .eq("event_type", "referral_credit")
        .contains("metadata", {"referred_device_id": req.referred_device_id})
        .execute()
    )
    if (already_credited.count or 0) > 0:
        return {"status": "rejected", "reason": "already_credited"}

    now = datetime.now(timezone.utc).isoformat()

    referrer_row = _get_user_row(supabase, req.referrer_device_id)
    supabase.table("app_users").upsert({
        "device_id": req.referrer_device_id,
        "points": referrer_row["points"] + REFERRAL_POINTS,
        "unlocked_count": referrer_row["unlocked_count"],
        "last_seen": now,
        "status": "active",  # matches the existing last_seen bump above — same pre-existing "credit counts as a sighting" call, kept consistent rather than introduced here
    }, on_conflict="device_id").execute()

    referred_row = _get_user_row(supabase, req.referred_device_id)
    referred_points = referred_row["points"] + REFERRAL_POINTS
    supabase.table("app_users").upsert({
        "device_id": req.referred_device_id,
        "points": referred_points,
        "unlocked_count": referred_row["unlocked_count"],
        "last_seen": now,
        "status": "active",
    }, on_conflict="device_id").execute()

    supabase.table("app_events").insert({
        "device_id": req.referrer_device_id,
        "event_type": "referral_credit",
        "metadata": {"referred_device_id": req.referred_device_id},
    }).execute()

    # The referred device is the one making this request and needs its own
    # new totals back to update its local UI immediately — it may have had
    # no prior state at all (brand new device).
    return {"status": "ok", "points": referred_points, "unlocked_count": referred_row["unlocked_count"]}

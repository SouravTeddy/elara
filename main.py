from __future__ import annotations
import logging
import os
from datetime import datetime, timedelta, timezone

import anthropic
from apscheduler.schedulers.background import BackgroundScheduler
from dotenv import load_dotenv
from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from city.gazetteer import load_neighborhoods
from crawler.scheduler import register_crawl_jobs
from db.supabase_client import get_supabase_client
from share import render_share_page

load_dotenv()

logger = logging.getLogger(__name__)

app = FastAPI()
# Dev-only: wide open for local prototyping. Tighten to the real frontend
# origin before this ever goes to production.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)
_scheduler = BackgroundScheduler()

# Bangalore is the flagship city with real usage — crawled every 4 hours
# (was hourly; standardized down alongside the other 6 cities to keep
# ongoing Serper/Anthropic spend predictable pre-launch). Bump this back up
# once there's enough traffic to justify fresher pins.
_MONITORED_CITIES = [("bangalore", "Bangalore")]

# The 6 newly-seeded cities have no real usage yet — crawled twice a day,
# standardized with Bangalore's cadence above rather than the old
# once-a-day/hourly split. Revisit once there's actual traction in them.
# APScheduler's interval trigger fires each job's first run immediately on
# registration (not after waiting a full interval), so these still get
# baseline content from the moment the server starts, not an empty window.
_DAILY_MONITORED_CITIES = [
    ("mumbai", "Mumbai"), ("delhi", "Delhi"), ("chennai", "Chennai"),
    ("hyderabad", "Hyderabad"), ("pune", "Pune"), ("kolkata", "Kolkata"),
]


@app.on_event("startup")
def start_crawl_scheduler() -> None:
    # Kill switch for local testing — set CRAWLER_ENABLED=false in .env to
    # skip scheduling entirely (no immediate first-run crawl on startup),
    # and work against whatever's already cached in Supabase instead.
    if os.environ.get("CRAWLER_ENABLED", "true").lower() == "false":
        logger.info("CRAWLER_ENABLED=false — crawl scheduler not started")
        return

    serper_api_key = os.environ.get("SERPER_API_KEY", "")
    anthropic_api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not serper_api_key or not anthropic_api_key:
        return  # local/dev without keys — skip scheduling, don't crash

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
        interval_minutes=4 * 60,
    )
    register_crawl_jobs(
        _scheduler,
        cities=_DAILY_MONITORED_CITIES,
        supabase_client=supabase_client,
        anthropic_client=anthropic_client,
        serper_api_key=serper_api_key,
        interval_minutes=12 * 60,
    )
    if not _scheduler.running:
        _scheduler.start()


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/city-feed")
def city_feed(city: str = Query(...)) -> list[dict]:
    supabase = get_supabase_client()
    if supabase is None:
        return []
    response = (
        supabase.table("city_events")
        .select("*")
        .eq("city", city)
        .order("fetched_at", desc=True)
        .limit(200)
        .execute()
    )
    return response.data


@app.get("/s/{story_id}", response_class=HTMLResponse)
def share_preview(story_id: str) -> str:
    """Public, no-app-required preview a shared story link opens to —
    headline + partial body, then a straight-to-source "Read full story"
    button (no gate), with a quiet "open Elara" hook underneath. See
    share.py for the actual page; this route just fetches the row."""
    supabase = get_supabase_client()
    item = None
    if supabase is not None:
        try:
            response = supabase.table("city_events").select("*").eq("id", story_id).limit(1).execute()
            if response.data:
                item = response.data[0]
        except Exception:
            # A malformed story_id (not a valid uuid) raises a Postgres type
            # error via PostgREST rather than just returning no rows —
            # treat that the same as "not found" instead of a 500.
            logger.warning("share_preview: lookup failed for story_id=%s", story_id, exc_info=True)
    return render_share_page(item)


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
# spamming point_earned events past this rate, since points earned beyond
# it are simply rejected rather than recorded.
MAX_POINT_EVENTS_PER_MINUTE = 20

_KNOWN_EVENT_TYPES = {
    "session_start", "point_earned", "city_unlock", "feedback_click", "about_us_click",
}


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


@app.post("/migrate")
def migrate_local_state(req: MigrateRequest) -> dict:
    """One-time import of a device's pre-existing localStorage points into
    the server record. Only works while the server has no row for this
    device yet — once it exists, this is a no-op, so calling it again can't
    be used to reset/inflate a device's balance."""
    supabase = get_supabase_client()
    if supabase is None:
        return {"status": "skipped", "points": req.points, "unlocked_count": req.unlocked_count}

    existing = supabase.table("app_users").select("device_id").eq("device_id", req.device_id).execute()
    if existing.data:
        row = _get_user_row(supabase, req.device_id)
        return {"status": "already_exists", "points": row["points"], "unlocked_count": row["unlocked_count"]}

    points = max(0, min(req.points, COST_LADDER[-1]))  # sanity-clamp an implausible pre-existing value
    unlocked_count = max(0, min(req.unlocked_count, len(COST_LADDER)))
    supabase.table("app_users").insert({
        "device_id": req.device_id,
        "points": points,
        "unlocked_count": unlocked_count,
        "last_seen": datetime.now(timezone.utc).isoformat(),
    }).execute()
    return {"status": "ok", "points": points, "unlocked_count": unlocked_count}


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
        one_min_ago = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
        recent = (
            supabase.table("app_events")
            .select("id", count="exact")
            .eq("device_id", event.device_id)
            .eq("event_type", "point_earned")
            .gte("created_at", one_min_ago)
            .execute()
        )
        if (recent.count or 0) >= MAX_POINT_EVENTS_PER_MINUTE:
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

    user_row = {
        "device_id": event.device_id,
        "points": points,
        "unlocked_count": unlocked_count,
        "last_seen": datetime.now(timezone.utc).isoformat(),
    }
    if event.city is not None:
        user_row["city"] = event.city
    supabase.table("app_users").upsert(user_row, on_conflict="device_id").execute()

    supabase.table("app_events").insert({
        "device_id": event.device_id,
        "event_type": event.event_type,
        "metadata": event.metadata,
    }).execute()

    return {"status": "ok", "points": points, "unlocked_count": unlocked_count}

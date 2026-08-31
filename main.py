from __future__ import annotations
import logging
import os

import anthropic
from apscheduler.schedulers.background import BackgroundScheduler
from dotenv import load_dotenv
from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware

from city.gazetteer import load_neighborhoods
from crawler.scheduler import register_crawl_jobs
from db.supabase_client import get_supabase_client

load_dotenv()

logger = logging.getLogger(__name__)

app = FastAPI()
# Dev-only: wide open for local prototyping. Tighten to the real frontend
# origin before this ever goes to production.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET"],
    allow_headers=["*"],
)
_scheduler = BackgroundScheduler()

_MONITORED_CITIES = [("bangalore", "Bangalore")]


@app.on_event("startup")
def start_crawl_scheduler() -> None:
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

    register_crawl_jobs(
        _scheduler,
        cities=_MONITORED_CITIES,
        supabase_client=supabase_client,
        anthropic_client=anthropic.Anthropic(api_key=anthropic_api_key),
        serper_api_key=serper_api_key,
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


@app.get("/city/{city_id}/neighborhoods")
def city_neighborhoods(city_id: str) -> list[dict]:
    try:
        neighborhoods = load_neighborhoods(city_id)
    except ValueError:
        return []
    return [{"id": n.id, "name": n.name, "lat": n.lat, "lon": n.lon} for n in neighborhoods]

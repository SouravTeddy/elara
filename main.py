from __future__ import annotations
import os

import anthropic
from apscheduler.schedulers.background import BackgroundScheduler
from dotenv import load_dotenv
from fastapi import FastAPI, Query

from crawler.scheduler import register_crawl_jobs
from db.supabase_client import get_supabase_client

load_dotenv()

app = FastAPI()
_scheduler = BackgroundScheduler()

_MONITORED_CITIES = [("bangalore", "Bangalore")]


@app.on_event("startup")
def start_crawl_scheduler() -> None:
    serper_api_key = os.environ.get("SERPER_API_KEY", "")
    anthropic_api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not serper_api_key or not anthropic_api_key:
        return  # local/dev without keys — skip scheduling, don't crash

    register_crawl_jobs(
        _scheduler,
        cities=_MONITORED_CITIES,
        supabase_client=get_supabase_client(),
        anthropic_client=anthropic.Anthropic(api_key=anthropic_api_key),
        serper_api_key=serper_api_key,
    )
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
        .execute()
    )
    return response.data

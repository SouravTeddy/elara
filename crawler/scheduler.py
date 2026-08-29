from __future__ import annotations
from apscheduler.schedulers.base import BaseScheduler

from crawler.pipeline import run_crawl_cycle


def register_crawl_jobs(
    scheduler: BaseScheduler,
    cities: list[tuple[str, str]],
    supabase_client,
    anthropic_client,
    serper_api_key: str,
    interval_minutes: int = 30,
) -> None:
    for city_id, city_name in cities:
        scheduler.add_job(
            run_crawl_cycle,
            trigger="interval",
            minutes=interval_minutes,
            id=f"crawl_{city_id}",
            kwargs={
                "city_id": city_id,
                "city_name": city_name,
                "supabase_client": supabase_client,
                "anthropic_client": anthropic_client,
                "serper_api_key": serper_api_key,
            },
            replace_existing=True,
        )

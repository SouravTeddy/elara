from __future__ import annotations
from datetime import datetime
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
            # A prior version of this file (and every comment referencing
            # it elsewhere) assumed IntervalTrigger fires its first run
            # immediately on registration — verified directly against this
            # project's actual apscheduler version that it does NOT: with
            # no next_run_time, the first execution only happens one full
            # interval after the scheduler starts. At interval_minutes=240
            # that meant zero crawls for up to 4 hours after every deploy,
            # which is exactly what was silently happening in production —
            # not a code error, no exception anywhere, just an empty
            # scheduler queue for the entire first interval. Forcing
            # next_run_time=now makes every job fire once immediately, then
            # fall back to its normal interval from there.
            next_run_time=datetime.now(),
        )

from unittest.mock import MagicMock
from apscheduler.schedulers.background import BackgroundScheduler
from crawler.scheduler import register_crawl_jobs


def test_register_crawl_jobs_adds_one_job_per_city():
    scheduler = BackgroundScheduler()

    register_crawl_jobs(
        scheduler,
        cities=[("bangalore", "Bangalore"), ("delhi", "Delhi")],
        supabase_client=MagicMock(),
        anthropic_client=MagicMock(),
        serper_api_key="fake-key",
        interval_minutes=30,
    )

    jobs = scheduler.get_jobs()
    assert len(jobs) == 2
    job_ids = {job.id for job in jobs}
    assert job_ids == {"crawl_bangalore", "crawl_delhi"}


def test_register_crawl_jobs_sets_correct_interval():
    scheduler = BackgroundScheduler()

    register_crawl_jobs(
        scheduler,
        cities=[("bangalore", "Bangalore")],
        supabase_client=MagicMock(),
        anthropic_client=MagicMock(),
        serper_api_key="fake-key",
        interval_minutes=30,
    )

    job = scheduler.get_job("crawl_bangalore")
    assert job.trigger.interval.total_seconds() == 30 * 60

"""One-off script: classify topics for existing city_events rows that
predate the topics column (topics = {}), using the real LLM classifier
instead of the frontend's keyword-heuristic fallback. Doesn't crawl or
search for anything new — only re-reads already-cached headline/subtitle
text and calls Claude once per row.

Run manually: python -m crawler.backfill_topics
"""
from __future__ import annotations
import logging
import os

import anthropic
from dotenv import load_dotenv

from crawler.classify_topics import classify_topics
from db.supabase_client import get_supabase_client

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger(__name__)


def run() -> None:
    supabase = get_supabase_client()
    if supabase is None:
        raise SystemExit("SUPABASE_URL/SUPABASE_SERVICE_KEY not set")

    anthropic_api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not anthropic_api_key:
        raise SystemExit("ANTHROPIC_API_KEY not set")
    client = anthropic.Anthropic(api_key=anthropic_api_key)

    rows = (
        supabase.table("city_events")
        .select("id, headline, subtitle, category, topics")
        .execute()
        .data
    )
    pending = [r for r in rows if not r.get("topics")]
    logger.info("%d/%d rows need topic classification", len(pending), len(rows))

    updated = 0
    for row in pending:
        topics = classify_topics(row["headline"], row["subtitle"], row["category"], client)
        if not topics:
            continue
        supabase.table("city_events").update({"topics": topics}).eq("id", row["id"]).execute()
        updated += 1
        logger.info("%s -> %s | %s", row["id"], topics, row["headline"][:60])

    logger.info("Done. %d/%d rows updated with non-empty topics.", updated, len(pending))


if __name__ == "__main__":
    run()

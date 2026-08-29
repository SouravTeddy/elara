from __future__ import annotations
import hashlib
from dataclasses import dataclass

from crawler.search import search_news, search_web
from crawler.fetch import fetch_article_text
from crawler.extract_news import extract_news_item
from crawler.extract_events import extract_events_list
from crawler.dedupe import is_duplicate, canonical_url
from city.gazetteer import neighborhood_names, find_neighborhood

_NEWS_QUERIES = ["{city}", "{city} protest", "{city} traffic"]
_EVENT_QUERIES = ["events in {city} today"]


@dataclass
class CrawlSummary:
    city_id: str
    searched: int
    fetched: int
    extracted: int
    written: int


def _dedupe_key(source_url: str, headline: str) -> str:
    raw = f"{canonical_url(source_url)}|{headline.strip().lower()}"
    return hashlib.sha256(raw.encode()).hexdigest()


def _resolve_neighborhood_id(city_id: str, extracted_name: str | None) -> str | None:
    """Normalize an LLM-extracted neighborhood name to its stable gazetteer
    id (e.g. "Lalbagh" -> "lalbagh"), so the frontend can look it up
    deterministically. If the name doesn't match anything in the gazetteer
    (e.g. a spelling variation the LLM produced), treat it as citywide
    (None) rather than storing an unmatchable free-text value."""
    if not extracted_name:
        return None
    match = find_neighborhood(city_id, extracted_name)
    return match.id if match else None


def _write_row(supabase_client, row: dict) -> None:
    supabase_client.table("city_events").upsert(row).execute()


def run_crawl_cycle(
    city_id: str,
    city_name: str,
    supabase_client,
    anthropic_client,
    serper_api_key: str,
) -> CrawlSummary:
    neighborhoods = neighborhood_names(city_id)

    searched = 0
    fetched = 0
    extracted = 0
    written = 0
    seen_urls: set[str] = set()
    seen_titles: list[str] = []

    # Path A: news / protest / traffic
    for template in _NEWS_QUERIES:
        results = search_news(template.format(city=city_name), api_key=serper_api_key)
        searched += len(results)
        for result in results:
            if is_duplicate(result.title, result.link, seen_urls, seen_titles):
                continue
            text = fetch_article_text(result.link)
            if not text:
                continue
            fetched += 1
            item = extract_news_item(text, neighborhoods, anthropic_client)
            if not item:
                continue
            extracted += 1
            seen_urls.add(canonical_url(result.link))
            seen_titles.append(result.title)

            row = {
                "city": city_id,
                "neighborhood": _resolve_neighborhood_id(city_id, item.neighborhood),
                "category": item.category,
                "headline": item.headline,
                "subtitle": item.subtitle,
                "source_url": result.link,
                "source_name": result.source,
                "event_time": item.event_time,
                "confidence": item.confidence,
                "source_language": item.source_language,
                "dedupe_key": _dedupe_key(result.link, item.headline),
            }
            if supabase_client is not None:
                _write_row(supabase_client, row)
                written += 1

    # Path B: events
    for template in _EVENT_QUERIES:
        results = search_web(template.format(city=city_name), api_key=serper_api_key)
        searched += len(results)
        for result in results:
            if is_duplicate(result.title, result.link, seen_urls, seen_titles):
                continue
            text = fetch_article_text(result.link)
            if not text:
                continue
            fetched += 1
            events = extract_events_list(text, neighborhoods, anthropic_client)
            if events:
                extracted += 1
            seen_urls.add(canonical_url(result.link))
            seen_titles.append(result.title)

            for event in events:
                row = {
                    "city": city_id,
                    "neighborhood": _resolve_neighborhood_id(city_id, event.neighborhood),
                    "category": "event",
                    "headline": event.headline,
                    "subtitle": event.subtitle,
                    "source_url": result.link,
                    "source_name": result.source,
                    "event_time": None,
                    "confidence": event.confidence,
                    "source_language": "English",
                    "dedupe_key": _dedupe_key(result.link, event.headline),
                }
                if supabase_client is not None:
                    _write_row(supabase_client, row)
                    written += 1

    return CrawlSummary(
        city_id=city_id, searched=searched, fetched=fetched,
        extracted=extracted, written=written,
    )

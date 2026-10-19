from __future__ import annotations
import hashlib
import logging
from datetime import datetime, timedelta, timezone
from dataclasses import dataclass
from urllib.parse import urlparse

from crawler.search import search_news, search_web, parse_result_date
from crawler.fetch import fetch_article_text
from crawler.extract_news import extract_news_item
from crawler.extract_events import extract_events_list
from crawler.dedupe import canonical_url, is_semantic_duplicate
from city.gazetteer import neighborhood_names, find_neighborhood

logger = logging.getLogger(__name__)

_NEWS_QUERIES = [
    "{city}", "{city} protest", "{city} traffic", "{city} business",
    "{city} civic issues", "{city} crime",
]
_EVENT_QUERIES = ["events in {city} today"]

# Ticketing/aggregator sites whose search-result page is a generic city-wide
# browse page (e.g. district.in's "<city>-activity-tickets" listing), not an
# article about one specific event. extract_events_list happily pulls several
# distinct events out of that one page's text, but every row then points its
# "Source" link at the same generic browse URL instead of anything about the
# actual headline — skip these domains entirely rather than crawl them.
_GENERIC_LISTING_DOMAINS = {"district.in", "www.district.in"}

# A single-event article describes one event. A page that yields MORE than
# this many distinct events at once (bookmyshow.com/explore/events-today-*,
# eventbrite.com/d/<region>/..., highape.com/<city>/dates/today,
# chennaievent.com's bare homepage — all observed producing multiple event
# rows that each pointed their "Source" link at that same generic page) is
# a browse/listing page in practice, same failure mode _GENERIC_LISTING_DOMAINS
# exists for, just on domains that aren't hardcoded above. This generalizes
# that fix instead of chasing one aggregator domain at a time.
_MAX_EVENTS_PER_LISTING_PAGE = 2

# A generic query like "{city} business" or "{city} civic issues" ranks by
# relevance on Google News, not recency — verified directly that this
# regularly surfaces articles weeks to months old for exactly these query
# shapes. fetched_at can't catch this (it's stamped at crawl time, always
# "now"), and extraction's event_time is only ever populated for a
# future-dated event (see extract_news.py's prompt), so an ordinary
# already-happened story has nothing else to catch it. This is checked
# against Serper's own per-result "date" display string, before paying for
# a fetch+extract — matches crawler/retention.py's 2-day prune cutoff, so
# nothing is ingested that would immediately qualify for pruning anyway.
_MAX_RESULT_AGE_DAYS = 2


def _is_generic_listing(url: str) -> bool:
    return urlparse(url).netloc.lower() in _GENERIC_LISTING_DOMAINS


def _is_result_too_old(result_date: str | None, now: datetime) -> bool:
    """True only when the result's date string both parses AND is older
    than the cutoff. An unparseable or missing date can't prove staleness,
    so it's let through rather than guessed at — same fallback philosophy
    as is_stale_row in crawler/retention.py."""
    parsed = parse_result_date(result_date, now=now)
    if parsed is None:
        return False
    return parsed < now - timedelta(days=_MAX_RESULT_AGE_DAYS)


@dataclass
class CrawlSummary:
    # NOTE: `extracted` semantics differ by path — on the news path (Path A)
    # it increments once per successfully-extracted article, but no longer
    # 1:1 with rows written: an extraction that's judged a semantic
    # duplicate of something already known (see is_semantic_duplicate) is
    # still counted as extracted — the Claude call happened and was paid
    # for — but is deliberately not written. On the events path (Path B) it
    # increments once per PAGE that yielded any non-empty events list, not
    # once per event; the same extracted-vs-written gap applies per-event.
    city_id: str
    searched: int
    fetched: int
    extracted: int
    written: int


def _dedupe_key(source_url: str, headline: str) -> str:
    raw = f"{canonical_url(source_url)}|{headline.strip().lower()}"
    return hashlib.sha256(raw.encode()).hexdigest()


def _news_dedupe_key(source_url: str) -> str:
    """News dedupe key is URL-only (unlike the event key, which includes
    the headline). A single news article always maps to the same story, but
    Claude rephrases the headline slightly on every re-extraction — keying
    on url+headline let the same article re-insert as a "new" row on every
    crawl cycle instead of upserting over the existing one."""
    return hashlib.sha256(canonical_url(source_url).encode()).hexdigest()


def _resolve_neighborhood_id(city_id: str, extracted_name: str | None) -> str | None:
    """Normalize an LLM-extracted neighborhood name to its stable gazetteer
    id (e.g. "Lalbagh" -> "lalbagh"), so the frontend can look it up
    deterministically. If the name doesn't match anything in the gazetteer
    (e.g. a spelling variation the LLM produced), treat it as citywide
    (None) rather than storing an unmatchable free-text value."""
    if not extracted_name:
        return None
    match = find_neighborhood(city_id, extracted_name)
    if match is None:
        logger.debug(
            "No gazetteer match for extracted neighborhood '%s' in %s",
            extracted_name, city_id,
        )
        return None
    return match.id


def _validate_event_time(event_time: str | None) -> str | None:
    """The LLM is prompted to return an ISO 8601 time string or null, but
    nothing enforces that — it will sometimes return non-ISO free text
    (e.g. "Aug 30, 6pm"). The `event_time` column is `timestamptz`, so
    writing unvalidated text would raise a Postgres type error. Parse it
    defensively and fall back to None (never raise) on anything that isn't
    a valid ISO 8601 datetime."""
    if not event_time:
        return None
    try:
        datetime.fromisoformat(event_time)
    except (ValueError, TypeError):
        return None
    return event_time


def _write_row(supabase_client, row: dict) -> None:
    supabase_client.table("city_events").upsert(row, on_conflict="dedupe_key").execute()


# is_semantic_duplicate needs something to compare against beyond what this
# one crawl cycle finds — without this, a story crawled yesterday has zero
# influence on today's dedup, since the in-memory list it used to check
# against (seen_urls/seen_titles) started empty on every single call to
# run_crawl_cycle. A real-world story covered by a second publisher a day
# later had nothing in memory to catch it against. One query per city per
# cycle (not per candidate) keeps this cheap.
_DEDUPE_LOOKBACK_HOURS = 48


def _recent_items_for_dedupe(supabase_client, city_id: str) -> list[dict]:
    if supabase_client is None:
        return []
    since = (datetime.now(timezone.utc) - timedelta(hours=_DEDUPE_LOOKBACK_HOURS)).isoformat()
    try:
        res = (
            supabase_client.table("city_events")
            .select("headline,neighborhood,category")
            .eq("city", city_id)
            .gte("fetched_at", since)
            .execute()
        )
        return [
            {"headline": r["headline"], "neighborhood": r.get("neighborhood"), "category": r.get("category")}
            for r in res.data
        ]
    except Exception:
        # A failed lookup shouldn't block the whole crawl — worst case,
        # dedup falls back to in-cycle-only memory for this run, same as
        # before this change existed.
        logger.exception("Failed to load recent items for dedupe (city=%s)", city_id)
        return []


def run_crawl_cycle(
    city_id: str,
    city_name: str,
    supabase_client,
    anthropic_client,
    serper_api_key: str,
) -> CrawlSummary:
    neighborhoods = neighborhood_names(city_id)

    if supabase_client is None:
        logger.warning(
            "supabase_client is None (Supabase env vars missing) — crawl "
            "results for %s will be extracted but not persisted",
            city_id,
        )

    searched = 0
    fetched = 0
    extracted = 0
    written = 0
    seen_urls: set[str] = set()
    # Seeded from recent DB history, then grown as this cycle extracts its
    # own items — is_semantic_duplicate checks each new item against the
    # whole thing, so within-cycle and cross-cycle duplicates go through
    # the exact same neighborhood/category-aware comparison.
    existing_items = _recent_items_for_dedupe(supabase_client, city_id)

    # Path A: news / protest / traffic
    for template in _NEWS_QUERIES:
        query = template.format(city=city_name)
        try:
            results = search_news(query, api_key=serper_api_key)
        except Exception:
            logger.exception("search_news failed for query '%s'", query)
            continue
        searched += len(results)
        for result in results:
            try:
                # URL-only pre-filter — cheap and unambiguous (the exact
                # same link can genuinely repeat across different query
                # templates in one cycle), so it's still worth skipping
                # before paying for a fetch+extract. The old title-based
                # pre-filter is gone: it ran before the neighborhood was
                # known, which is exactly what let it misfire on
                # same-wording-different-place stories (see
                # is_semantic_duplicate's comment). Real duplicate
                # detection now happens after extraction, below.
                if canonical_url(result.link) in seen_urls:
                    continue
                seen_urls.add(canonical_url(result.link))

                if _is_result_too_old(result.date, now=datetime.now(timezone.utc)):
                    continue

                text = fetch_article_text(result.link)
                if not text:
                    continue
                fetched += 1
                item = extract_news_item(text, neighborhoods, anthropic_client, city_name)
                if not item:
                    continue
                extracted += 1

                resolved_neighborhood = _resolve_neighborhood_id(city_id, item.neighborhood)
                if is_semantic_duplicate(item.headline, resolved_neighborhood, item.category, existing_items):
                    continue
                existing_items.append({
                    "headline": item.headline,
                    "neighborhood": resolved_neighborhood,
                    "category": item.category,
                })

                row = {
                    "city": city_id,
                    "neighborhood": resolved_neighborhood,
                    "category": item.category,
                    "headline": item.headline,
                    "subtitle": item.subtitle,
                    "source_url": result.link,
                    "source_name": result.source,
                    "event_time": _validate_event_time(item.event_time),
                    "confidence": item.confidence,
                    "source_language": item.source_language,
                    "dedupe_key": _news_dedupe_key(result.link),
                    "topics": item.topics,
                    # Explicit, not left to a DB default — a default only
                    # applies on INSERT, so upserting an already-seen
                    # dedupe_key (search keeps resurfacing the same URL
                    # across cycles) silently left fetched_at frozen at
                    # whenever the story was FIRST discovered, sometimes
                    # over a week earlier. That made a story the crawler is
                    # actively re-confirming as current news display as
                    # stale, and made it a target for the 2-day retention
                    # prune (crawler/retention.py) even while still live.
                    "fetched_at": datetime.now(timezone.utc).isoformat(),
                }
                if supabase_client is not None:
                    _write_row(supabase_client, row)
                    written += 1
            except Exception:
                logger.exception("Failed to process news result '%s'", result.link)
                continue

    # Path B: events
    for template in _EVENT_QUERIES:
        query = template.format(city=city_name)
        try:
            results = search_web(query, api_key=serper_api_key)
        except Exception:
            logger.exception("search_web failed for query '%s'", query)
            continue
        searched += len(results)
        for result in results:
            try:
                if _is_generic_listing(result.link):
                    continue
                if canonical_url(result.link) in seen_urls:
                    continue
                seen_urls.add(canonical_url(result.link))

                text = fetch_article_text(result.link)
                if not text:
                    continue
                fetched += 1
                events = extract_events_list(text, neighborhoods, anthropic_client, city_name)
                if len(events) > _MAX_EVENTS_PER_LISTING_PAGE:
                    continue
                if events:
                    extracted += 1

                for event in events:
                    resolved_neighborhood = _resolve_neighborhood_id(city_id, event.neighborhood)
                    if is_semantic_duplicate(event.headline, resolved_neighborhood, "event", existing_items):
                        continue
                    existing_items.append({
                        "headline": event.headline,
                        "neighborhood": resolved_neighborhood,
                        "category": "event",
                    })
                    row = {
                        "city": city_id,
                        "neighborhood": resolved_neighborhood,
                        "category": "event",
                        "headline": event.headline,
                        "subtitle": event.subtitle,
                        "source_url": result.link,
                        "source_name": result.source,
                        "event_time": None,
                        "confidence": event.confidence,
                        "source_language": "English",
                        "dedupe_key": _dedupe_key(result.link, event.headline),
                        "topics": event.topics,
                        # See the matching comment on the news-path row —
                        # explicit fetched_at so a re-upserted dedupe_key
                        # doesn't freeze at its first-discovery date.
                        "fetched_at": datetime.now(timezone.utc).isoformat(),
                    }
                    if supabase_client is not None:
                        _write_row(supabase_client, row)
                        written += 1
            except Exception:
                logger.exception("Failed to process event result '%s'", result.link)
                continue

    summary = CrawlSummary(
        city_id=city_id, searched=searched, fetched=fetched,
        extracted=extracted, written=written,
    )
    logger.info("Crawl complete for %s: %s", city_id, summary)
    return summary

from __future__ import annotations
from dataclasses import dataclass
from urllib.parse import urlparse

import requests

_SEARCH_URL = "https://google.serper.dev/search"

# Fixed pool, always run in full — not adaptive. Tested directly (see
# scratch/stress_test_query_yield.py) against 3 real places: unique results
# kept growing meaningfully through all 10 queries (e.g. Andheri Subway went
# 35 -> 57 between query 5 and 10), so there's no reliable "diminishing
# returns" point to stop early at. Cost stays cheap either way
# (~$0.01/place), so running the full pool is the honest choice, not a
# guessed shortcut.
QUERY_TEMPLATES = [
    "{place} problem",
    "{place} complaint",
    "why does {place}",
    "site:reddit.com {place} {city}",
    "{place} {city} always",
    "{place} news",
    "{place} issue",
    "{place} residents",
    "{place} latest",
    "{place} {city} report",
]


@dataclass
class Snippet:
    title: str
    link: str
    snippet: str
    domain: str
    query: str
    date: str | None = None  # Serper's own display string, e.g. "30 May 2024" or "1 month ago" — was being silently dropped before


def _search_one(query: str, api_key: str) -> list[dict]:
    response = requests.post(
        _SEARCH_URL,
        headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
        json={"q": query, "gl": "in", "num": 10},
        timeout=15,
    )
    response.raise_for_status()
    return response.json().get("organic", [])


def run_queries(queries: list[str], api_key: str) -> list[Snippet]:
    """Runs each given query string as-is (no template substitution — the
    caller builds the query text), returns deduped snippets (by link)
    across all of them, in first-seen order. Shared by collect_snippets
    (place-specific templates) and discover.py (broad per-city queries)
    so the actual Serper call logic only lives in one place."""
    seen_links: set[str] = set()
    results: list[Snippet] = []
    for query in queries:
        try:
            raw = _search_one(query, api_key)
        except requests.RequestException:
            continue
        for r in raw:
            link = r.get("link")
            if not link or link in seen_links:
                continue
            seen_links.add(link)
            results.append(Snippet(
                title=r.get("title", ""),
                link=link,
                snippet=r.get("snippet", ""),
                domain=urlparse(link).netloc.replace("www.", ""),
                query=query,
                date=r.get("date"),
            ))
    return results


def collect_snippets(place: str, city: str, api_key: str) -> list[Snippet]:
    """Runs the full query pool for one place, returns deduped snippets
    (by link) across all of them, in first-seen order."""
    queries = [t.format(place=place, city=city) for t in QUERY_TEMPLATES]
    return run_queries(queries, api_key)

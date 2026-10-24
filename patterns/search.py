from __future__ import annotations
from dataclasses import dataclass
from urllib.parse import urlparse

import requests

_SEARCH_URL = "https://google.serper.dev/search"

# Originally 10 templates, run in full regardless of result-count
# diminishing returns (see scratch/stress_test_query_yield.py — unique
# RESULT count kept growing through all 10 for 3 test places). That
# measured the wrong thing: result count, not whether those results were
# ever going to be useful evidence. Real gloss-tag data from a 94-pattern,
# 4,975-snippet Bangalore run told a different story — three templates
# were consistently low-yield (checked per-pattern, not just pooled, to
# rule out a few outliers dragging the average down):
#   "why does {place}"        0.28 mean useful-rate across 87 patterns
#   "{place} {city} report"   0.22 mean useful-rate across 50 patterns
#   "{place} latest"          0.24 mean useful-rate across 38 patterns
# vs. "site:reddit.com {place} {city}" at 0.63 (the clear best performer)
# and "{place} problem" at 0.49. Dropping the three weakest cuts glossed
# snippet volume ~20% (1,000 of 4,975 in that run) without reducing
# geographic coverage — every place still gets searched, just with 7
# angles instead of 10 instead of the 3 proven weakest, not fewer places.
QUERY_TEMPLATES = [
    "{place} problem",
    "{place} complaint",
    "site:reddit.com {place} {city}",
    "{place} {city} always",
    "{place} news",
    "{place} issue",
    "{place} residents",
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


def _run_one_safe(query: str, api_key: str) -> list[dict]:
    try:
        return _search_one(query, api_key)
    except requests.RequestException:
        return []


def run_queries(queries: list[str], api_key: str) -> list[Snippet]:
    """Runs each given query string as-is (no template substitution — the
    caller builds the query text), returns deduped snippets (by link)
    across all of them, in first-seen order. Shared by collect_snippets
    (place-specific templates) and discover.py (broad per-city queries)
    so the actual Serper call logic only lives in one place.

    The queries are independent Serper calls, fired concurrently — fixes
    were sequential for no reason (7x15s worst case per group). Results
    are still reduced in QUERY order (not completion order) via
    executor.map, so dedup-by-first-seen-link stays deterministic."""
    seen_links: set[str] = set()
    results: list[Snippet] = []
    import concurrent.futures
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(queries) or 1) as pool:
        raw_results = pool.map(lambda q: _run_one_safe(q, api_key), queries)
    for query, raw in zip(queries, raw_results):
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

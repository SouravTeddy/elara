from __future__ import annotations
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import requests

_NEWS_URL = "https://google.serper.dev/news"
_SEARCH_URL = "https://google.serper.dev/search"

# Serper's news "date" field is a display string, not a timestamp, in two
# observed shapes: relative ("2 hours ago", "3 weeks ago", "Yesterday") for
# anything recent, and absolute ("20 Aug 2026") once an article ages past
# whatever window Google stops showing relative dates for. Both need
# parsing to get a real cutoff check — see parse_result_date.
_RELATIVE_UNITS = {
    "minute": timedelta(minutes=1),
    "hour": timedelta(hours=1),
    "day": timedelta(days=1),
    "week": timedelta(weeks=1),
    # Approximate — Serper never gives a more precise unit than this for
    # month/year-scale results, and the only use of this parser is a
    # coarse few-day freshness cutoff where the difference doesn't matter.
    "month": timedelta(days=30),
    "year": timedelta(days=365),
}
_RELATIVE_RE = re.compile(
    r"^(\d+)\s+(minute|hour|day|week|month|year)s?\s+ago$", re.IGNORECASE
)


@dataclass
class SearchResult:
    title: str
    link: str
    snippet: str
    date: str | None = None
    source: str | None = None


def parse_result_date(date_str: str | None, now: datetime | None = None) -> datetime | None:
    """Best-effort parse of Serper's news "date" display string into a real
    datetime. Returns None on anything unrecognized — deliberately a parse
    failure, not an assumed age, so callers can't mistake "couldn't parse"
    for "definitely old" (or "definitely fresh")."""
    if not date_str:
        return None
    now = now or datetime.now(timezone.utc)
    text = date_str.strip().lower()

    if text in ("just now", "moments ago"):
        return now
    if text == "yesterday":
        return now - timedelta(days=1)

    relative = _RELATIVE_RE.match(text)
    if relative:
        amount, unit = relative.groups()
        return now - int(amount) * _RELATIVE_UNITS[unit]

    for fmt in ("%d %b %Y", "%b %d, %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(date_str.strip(), fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def _post(url: str, query: str, api_key: str) -> dict:
    response = requests.post(
        url,
        headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
        json={"q": query, "gl": "in", "num": 10},
        timeout=15,
    )
    response.raise_for_status()
    return response.json()


def search_news(query: str, api_key: str) -> list[SearchResult]:
    data = _post(_NEWS_URL, query, api_key)
    return [
        SearchResult(
            title=r.get("title", ""),
            link=r.get("link", ""),
            snippet=r.get("snippet", ""),
            date=r.get("date"),
            source=r.get("source"),
        )
        for r in data.get("news", [])
    ]


def search_web(query: str, api_key: str) -> list[SearchResult]:
    data = _post(_SEARCH_URL, query, api_key)
    return [
        SearchResult(
            title=r.get("title", ""),
            link=r.get("link", ""),
            snippet=r.get("snippet", ""),
        )
        for r in data.get("organic", [])
    ]

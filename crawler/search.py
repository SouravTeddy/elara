from __future__ import annotations
from dataclasses import dataclass

import requests

_NEWS_URL = "https://google.serper.dev/news"
_SEARCH_URL = "https://google.serper.dev/search"


@dataclass
class SearchResult:
    title: str
    link: str
    snippet: str
    date: str | None = None
    source: str | None = None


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

"""Throwaway POC #2 — testing Serper's Google News endpoint instead of
general web search, to see if it surfaces individual articles rather than
hub/index pages.

Run: python3 poc_news.py
"""
from __future__ import annotations
import json
import os

import requests
from dotenv import load_dotenv

load_dotenv()
SERPER_API_KEY = os.environ["SERPER_API_KEY"]

QUERIES = [
    "Bangalore",
    "Bangalore protest",
    "Bangalore traffic",
]


def search_news(query: str) -> list[dict]:
    resp = requests.post(
        "https://google.serper.dev/news",
        headers={"X-API-KEY": SERPER_API_KEY, "Content-Type": "application/json"},
        json={"q": query, "gl": "in", "num": 10},
        timeout=15,
    )
    resp.raise_for_status()
    return resp.json().get("news", [])


def main() -> None:
    for query in QUERIES:
        print(f"\n{'=' * 70}\nNEWS QUERY: {query}\n{'=' * 70}")
        results = search_news(query)
        print(f"  {len(results)} results\n")
        for r in results:
            print(f"  [{r.get('date', '?')}] {r.get('source', '?')}")
            print(f"    {r.get('title', '')}")
            print(f"    {r.get('link', '')}")
            print()


if __name__ == "__main__":
    main()

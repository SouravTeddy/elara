"""Throwaway POC #4 — plain Google search for events, as suggested.
Testing whether a simple "events in Bangalore today" search query gives
usable results without needing the /news endpoint or a two-stage approach.
"""
from __future__ import annotations
import json
import os
import re

import requests
from dotenv import load_dotenv
import anthropic

load_dotenv()
SERPER_API_KEY = os.environ["SERPER_API_KEY"]
ANTHROPIC_API_KEY = os.environ["ANTHROPIC_API_KEY"]

QUERY = "events in Bangalore today"

NEIGHBORHOODS = [
    "Koramangala", "HSR Layout", "Indiranagar", "Whitefield", "Jayanagar",
    "JP Nagar", "Electronic City", "Marathahalli", "Malleswaram", "MG Road",
    "Hebbal", "Yelahanka", "BTM Layout", "Rajajinagar", "Bannerghatta Road",
]


def search(query: str) -> list[dict]:
    resp = requests.post(
        "https://google.serper.dev/search",
        headers={"X-API-KEY": SERPER_API_KEY, "Content-Type": "application/json"},
        json={"q": query, "gl": "in", "num": 10},
        timeout=15,
    )
    resp.raise_for_status()
    return resp.json().get("organic", [])


def fetch_article_text(url: str) -> str | None:
    try:
        resp = requests.get(
            url,
            headers={"User-Agent": "Mozilla/5.0 (compatible; ElaraPOC/0.1)"},
            timeout=10,
        )
        resp.raise_for_status()
    except requests.RequestException as e:
        print(f"    [fetch failed] {e}")
        return None
    text = re.sub(r"<script.*?</script>", " ", resp.text, flags=re.DOTALL)
    text = re.sub(r"<style.*?</style>", " ", text, flags=re.DOTALL)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:8000]


def extract_events(client: anthropic.Anthropic, page_text: str) -> list[dict] | None:
    """Different from the news extractor: this page may list MULTIPLE
    distinct events, so ask for a list rather than a single object."""
    prompt = f"""You are extracting individual events from a Bangalore, India events-listing web page.

Known neighborhoods (pick one per event if mentioned, or null if unclear):
{", ".join(NEIGHBORHOODS)}

Page text:
{page_text}

Return ONLY a valid JSON array, each item shaped like:
{{"headline": "<event name, max 12 words>", "subtitle": "<what/when/where, max 25 words>", "neighborhood": "<one of the known neighborhoods, or null>", "confidence": "high|low"}}

List up to 5 distinct events actually named on the page. If the page doesn't list distinct named events (e.g. it's just a generic homepage), return an empty array []."""
    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=800,
        messages=[{"role": "user", "content": prompt}],
    )
    text = response.content[0].text.strip()
    if text.startswith("```"):
        text = text.split("```")[1]
        if text.startswith("json"):
            text = text[4:]
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        print(f"    [extract parse failed] raw: {text[:200]}")
        return None


def main() -> None:
    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    print(f"QUERY: {QUERY}\n{'=' * 70}")
    results = search(QUERY)
    print(f"{len(results)} results\n")

    for r in results[:5]:
        title = r.get("title", "")
        link = r.get("link", "")
        print(f"--- {title}\n    {link}")
        text = fetch_article_text(link)
        if not text or len(text) < 200:
            print("    [skipped]")
            continue
        events = extract_events(client, text)
        if events:
            print(f"    -> {len(events)} events found:")
            for e in events:
                print(f"       {json.dumps(e)}")
        else:
            print("    -> no distinct events extracted")
        print()


if __name__ == "__main__":
    main()

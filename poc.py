"""Throwaway POC — not part of the real app. Validates three assumptions:

1. Does Serper.dev + these query templates surface real, useful Bangalore
   events/news (not stale listicles)?
2. Does fetching full article HTML from real Indian news sites work with a
   plain requests call (no paywall/bot-block issues)?
3. Does Claude Haiku reliably extract {category, neighborhood, headline,
   subtitle} from real article text?

Run: python3 poc.py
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

QUERIES = [
    "Bangalore events today",
    "Bangalore news today",
    "Bangalore traffic today",
]

# Small starter gazetteer — real Bangalore neighborhoods, just enough for
# the LLM prompt to have something concrete to match against.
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
    data = resp.json()
    return data.get("organic", [])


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

    # Crude text extraction — strip tags, collapse whitespace. Good enough
    # for a POC; the real pipeline would use trafilatura or similar.
    text = re.sub(r"<script.*?</script>", " ", resp.text, flags=re.DOTALL)
    text = re.sub(r"<style.*?</style>", " ", text, flags=re.DOTALL)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:6000]  # cap for prompt size


def extract(client: anthropic.Anthropic, article_text: str) -> dict | None:
    prompt = f"""You are extracting structured data from a news/events article about Bangalore, India.

Known neighborhoods (pick one if the article mentions it, or null if it's citywide/unclear):
{", ".join(NEIGHBORHOODS)}

Article text:
{article_text}

Return ONLY valid JSON with this exact shape, nothing else:
{{"category": "event|news|protest|traffic", "neighborhood": "<one of the known neighborhoods, or null>", "headline": "<short, clean title, max 12 words>", "subtitle": "<one-line summary, max 25 words, enough to convey the full story alone>", "confidence": "high|low"}}"""

    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=300,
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
    total_results = 0
    total_extracted = 0

    for query in QUERIES:
        print(f"\n{'=' * 70}\nQUERY: {query}\n{'=' * 70}")
        results = search(query)
        print(f"  {len(results)} results returned")
        total_results += len(results)

        for r in results[:3]:  # only process a few per query to conserve credits
            title = r.get("title", "")
            link = r.get("link", "")
            print(f"\n  --- {title}\n      {link}")

            article_text = fetch_article_text(link)
            if not article_text or len(article_text) < 200:
                print("    [skipped — fetch too short/failed]")
                continue

            extracted = extract(client, article_text)
            if extracted:
                total_extracted += 1
                print(f"    -> {json.dumps(extracted, indent=6)}")
            else:
                print("    [extraction failed]")

    print(f"\n\n{'=' * 70}")
    print(f"SUMMARY: {total_results} search results, {total_extracted} successfully extracted")
    print(f"{'=' * 70}")


if __name__ == "__main__":
    main()

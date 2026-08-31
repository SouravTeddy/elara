"""Throwaway POC #3 — full pipeline (fetch + extract) on real individual
articles surfaced by the /news endpoint, to validate neighborhood detection
on genuinely good input (unlike POC #1's hub pages).
"""
from __future__ import annotations
import json
import os
import re

import requests
from dotenv import load_dotenv
import anthropic

load_dotenv()
ANTHROPIC_API_KEY = os.environ["ANTHROPIC_API_KEY"]

NEIGHBORHOODS = [
    "Koramangala", "HSR Layout", "Indiranagar", "Whitefield", "Jayanagar",
    "JP Nagar", "Electronic City", "Marathahalli", "Malleswaram", "MG Road",
    "Hebbal", "Yelahanka", "BTM Layout", "Rajajinagar", "Bannerghatta Road",
    "Lalbagh",
]

ARTICLES = [
    "https://thesouthfirst.com/karnataka/not-5-not-one-inch-bengaluru-citizens-rally-at-lalbagh-against-shivakumar-govts-amendment-to-parks-act/",
    "https://www.deccanherald.com/india/karnataka/bengaluru/bengalurus-hebbal-tunnel-could-be-six-times-costlier-per-passenger-than-metro-4125450",
]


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
    return text[:6000]


def extract(client: anthropic.Anthropic, article_text: str) -> dict | None:
    prompt = f"""You are extracting structured data from a news article about Bangalore, India.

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
    for url in ARTICLES:
        print(f"\n{'=' * 70}\n{url}\n{'=' * 70}")
        text = fetch_article_text(url)
        if not text or len(text) < 200:
            print("  [skipped — fetch too short/failed]")
            continue
        print(f"  fetched {len(text)} chars")
        result = extract(client, text)
        print(f"  -> {json.dumps(result, indent=4)}")


if __name__ == "__main__":
    main()

"""Throwaway POC #5 — can Haiku extract clean English output from a
non-English (Kannada) source article? Uses a real result from the earlier
/news POC run."""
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
]

# Kannada-language article from the earlier /news POC run
URL = "https://www.kannadaprabha.com/karnataka/2026/Aug/26/be-a-cop-for-a-day-bengaluru-traffic-police-invites-citizens-to-join-special-drive"


def fetch_article_text(url: str) -> str | None:
    try:
        resp = requests.get(
            url,
            headers={"User-Agent": "Mozilla/5.0 (compatible; SthanPOC/0.1)"},
            timeout=10,
        )
        resp.raise_for_status()
    except requests.RequestException as e:
        print(f"[fetch failed] {e}")
        return None
    text = re.sub(r"<script.*?</script>", " ", resp.text, flags=re.DOTALL)
    text = re.sub(r"<style.*?</style>", " ", text, flags=re.DOTALL)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:6000]


def extract(client: anthropic.Anthropic, article_text: str) -> dict | None:
    prompt = f"""You are extracting structured data from a news article about Bangalore, India. The article may be written in Kannada, Hindi, or English.

Known neighborhoods (pick one if mentioned, or null if unclear):
{", ".join(NEIGHBORHOODS)}

Article text:
{article_text}

Regardless of the source article's language, write the headline and subtitle in clear English.

Return ONLY valid JSON with this exact shape:
{{"category": "event|news|protest|traffic", "neighborhood": "<one of the known neighborhoods, or null>", "headline": "<short, clean English title, max 12 words>", "subtitle": "<one-line English summary, max 25 words>", "confidence": "high|low", "source_language": "<detected language of the original article>"}}"""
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
        print(f"[extract parse failed] raw: {text[:300]}")
        return None


def main() -> None:
    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    text = fetch_article_text(URL)
    if not text:
        return
    print(f"fetched {len(text)} chars — first 200: {text[:200]}\n")
    result = extract(client, text)
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

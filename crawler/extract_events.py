from __future__ import annotations
import json
from dataclasses import dataclass


@dataclass
class ExtractedEvent:
    headline: str
    subtitle: str
    neighborhood: str | None
    confidence: str


def _build_prompt(page_text: str, neighborhoods: list[str], city_name: str) -> str:
    return f"""You are extracting individual events from an events-listing web page, filtering specifically for events happening in {city_name}, India.

Known neighborhoods (pick one per event if mentioned, or null if unclear):
{", ".join(neighborhoods)}

Page text:
{page_text[:8000]}

Return ONLY a valid JSON array, each item shaped like:
{{"headline": "<event name, max 12 words>", "subtitle": "<a fuller 2-sentence summary covering what it is, who's involved, and when/where, 30-45 words>", "neighborhood": "<one of the known neighborhoods, or null>", "confidence": "high|low"}}

List up to 5 distinct events actually named on the page AND actually taking
place in {city_name} — skip any event listed for a different city. If the
page doesn't list distinct named {city_name} events, return an empty array []."""


def _strip_code_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("```")[1]
        if text.startswith("json"):
            text = text[4:]
    return text.strip()


def extract_events_list(
    page_text: str, neighborhoods: list[str], client, city_name: str
) -> list[ExtractedEvent]:
    try:
        response = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=800,
            messages=[{"role": "user", "content": _build_prompt(page_text, neighborhoods, city_name)}],
        )
        text = _strip_code_fences(response.content[0].text)
        data = json.loads(text)
        return [
            ExtractedEvent(
                headline=item["headline"],
                subtitle=item["subtitle"],
                neighborhood=item.get("neighborhood"),
                confidence=item["confidence"],
            )
            for item in data
        ]
    except Exception:
        return []

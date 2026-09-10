from __future__ import annotations
import json
import logging
from dataclasses import dataclass

logger = logging.getLogger(__name__)

# Map topic-filter tags — independent of `category`. Keep this list in sync
# with the filter pills in prototype/index.html (data-topic attributes).
TOPICS = ["art", "food", "money", "tech", "sports", "festivals", "politics"]


@dataclass
class ExtractedEvent:
    headline: str
    subtitle: str
    neighborhood: str | None
    confidence: str
    topics: list[str]


def _build_prompt(page_text: str, neighborhoods: list[str], city_name: str) -> str:
    return f"""You are extracting individual events from an events-listing web page, filtering specifically for events happening in {city_name}, India.

Known neighborhoods (pick one per event if mentioned, or null if unclear):
{", ".join(neighborhoods)}

Page text:
{page_text[:8000]}

For each event, also tag it with zero or more of these topics, based only on
what the event is actually about — an event can have several tags, or none
if nothing fits: {", ".join(TOPICS)}.

Return ONLY a valid JSON array, each item shaped like:
{{"headline": "<event name, max 12 words>", "subtitle": "<a fuller 2-sentence summary covering what it is, who's involved, and when/where, 30-45 words>", "neighborhood": "<one of the known neighborhoods, or null>", "confidence": "high|low", "topics": ["<zero or more of: {", ".join(TOPICS)}>"]}}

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
                topics=[t for t in item.get("topics", []) if t in TOPICS],
            )
            for item in data
        ]
    except Exception:
        # See the matching comment in extract_news.py — this used to be a
        # fully silent except-and-drop, which is exactly what hid the
        # Anthropic account running out of credit balance for a full day.
        logger.exception("extract_events_list failed")
        return []

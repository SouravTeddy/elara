from __future__ import annotations
import json
import logging
from dataclasses import dataclass

from crawler.extract_events import TOPICS

logger = logging.getLogger(__name__)


@dataclass
class ExtractedNewsItem:
    category: str
    neighborhood: str | None
    headline: str
    subtitle: str
    confidence: str
    source_language: str
    event_time: str | None
    topics: list[str]


def _build_prompt(article_text: str, neighborhoods: list[str], city_name: str) -> str:
    return f"""You are extracting structured data from a news article, filtering specifically for stories about {city_name}, India. The article may be written in Kannada, Hindi, or English.

Known neighborhoods (pick one if mentioned, or null if unclear):
{", ".join(neighborhoods)}

Article text:
{article_text[:6000]}

First check relevance: is this article specifically about {city_name} — a real
local event, story, or development happening in or directly affecting
{city_name}? A story about a different Indian city, generic national news
with no {city_name}-specific angle, or an article that only mentions
{city_name} in passing does NOT count. If it isn't genuinely about
{city_name}, respond with exactly {{"relevant": false}} and nothing else.

Regardless of the source article's language, write the headline and subtitle in clear English.

Use these category rules to pick the closest fit — pick exactly one, even if
a story touches more than one theme:
- "business": company/startup/market/real-estate/economy stories (funding
  rounds, layoffs, IPOs, new offices, RBI/market moves)
- "civic": local infrastructure and municipal-services stories (potholes,
  BBMP/BWSSB work, water supply, power cuts, garbage collection, road/park
  maintenance) — factual reporting on city upkeep, not a safety warning
- "crime": reported crimes, arrests, or investigations (theft, assault,
  fraud, police action) — report only what the article states, don't imply
  an ongoing danger
- "protest": rallies, strikes, demonstrations
- "traffic": accidents, closures, congestion reported as a news story
- "news": anything else — general/political/civic-policy stories that don't
  fit the categories above

Separately from category, also tag the story with zero or more of these
topics, based only on what it's actually about — a story can have several
tags, or none if nothing fits: {", ".join(TOPICS)}.

Return ONLY valid JSON with this exact shape:
{{"category": "news|protest|traffic|business|civic|crime", "neighborhood": "<one of the known neighborhoods, or null>", "headline": "<short, clean English title, max 12 words>", "subtitle": "<a fuller 2-sentence English summary covering what happened and why it matters, 30-45 words>", "confidence": "high|low", "source_language": "<detected language of the original article>", "event_time": "<ISO time if a specific future event time is mentioned, else null>", "topics": ["<zero or more of: {", ".join(TOPICS)}>"]}}"""


def _strip_code_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("```")[1]
        if text.startswith("json"):
            text = text[4:]
    return text.strip()


def extract_news_item(
    article_text: str, neighborhoods: list[str], client, city_name: str
) -> ExtractedNewsItem | None:
    try:
        response = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=300,
            messages=[{"role": "user", "content": _build_prompt(article_text, neighborhoods, city_name)}],
        )
        text = _strip_code_fences(response.content[0].text)
        data = json.loads(text)
        if data.get("relevant") is False:
            return None
        return ExtractedNewsItem(
            category=data["category"],
            neighborhood=data.get("neighborhood"),
            headline=data["headline"],
            subtitle=data["subtitle"],
            confidence=data["confidence"],
            source_language=data.get("source_language", "English"),
            event_time=data.get("event_time"),
            topics=[t for t in data.get("topics", []) if t in TOPICS],
        )
    except Exception:
        # Bare except-and-drop here used to be completely silent (no logger
        # call at all) — that's exactly how a full day of the Anthropic
        # account running out of credit balance went undetected: every
        # extraction failed the same way, every cycle still "completed"
        # with zero rows written, and nothing ever appeared in the logs to
        # explain why. logger.exception ensures a failure mode like that
        # (auth revoked, quota exhausted, schema drift) is always visible.
        logger.exception("extract_news_item failed")
        return None

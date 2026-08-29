from __future__ import annotations
import json
from dataclasses import dataclass


@dataclass
class ExtractedNewsItem:
    category: str
    neighborhood: str | None
    headline: str
    subtitle: str
    confidence: str
    source_language: str
    event_time: str | None


def _build_prompt(article_text: str, neighborhoods: list[str]) -> str:
    return f"""You are extracting structured data from a news article about a city in India. The article may be written in Kannada, Hindi, or English.

Known neighborhoods (pick one if mentioned, or null if unclear):
{", ".join(neighborhoods)}

Article text:
{article_text[:6000]}

Regardless of the source article's language, write the headline and subtitle in clear English.

Return ONLY valid JSON with this exact shape:
{{"category": "news|protest|traffic", "neighborhood": "<one of the known neighborhoods, or null>", "headline": "<short, clean English title, max 12 words>", "subtitle": "<one-line English summary, max 25 words>", "confidence": "high|low", "source_language": "<detected language of the original article>", "event_time": "<ISO time if a specific future event time is mentioned, else null>"}}"""


def _strip_code_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("```")[1]
        if text.startswith("json"):
            text = text[4:]
    return text.strip()


def extract_news_item(
    article_text: str, neighborhoods: list[str], client
) -> ExtractedNewsItem | None:
    try:
        response = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=300,
            messages=[{"role": "user", "content": _build_prompt(article_text, neighborhoods)}],
        )
        text = _strip_code_fences(response.content[0].text)
        data = json.loads(text)
        return ExtractedNewsItem(
            category=data["category"],
            neighborhood=data.get("neighborhood"),
            headline=data["headline"],
            subtitle=data["subtitle"],
            confidence=data["confidence"],
            source_language=data.get("source_language", "English"),
            event_time=data.get("event_time"),
        )
    except Exception:
        return None

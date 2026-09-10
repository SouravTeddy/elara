from __future__ import annotations
import json

from crawler.extract_events import TOPICS
from crawler.extract_events import _strip_code_fences


def _build_prompt(headline: str, subtitle: str, category: str) -> str:
    return f"""Tag this local news/event item with zero or more of these topics,
based only on what it's actually about — it can have several tags, or none
if nothing fits: {", ".join(TOPICS)}.

Category: {category}
Headline: {headline}
Subtitle: {subtitle}

Return ONLY a valid JSON array of zero or more topic strings from the list
above, e.g. ["politics"] or [] — nothing else."""


def classify_topics(headline: str, subtitle: str, category: str, client) -> list[str]:
    """Real (LLM-based) topic classification for a single already-extracted
    item — the permanent replacement for the frontend's keyword heuristic,
    which false-positived on substrings (e.g. "app" inside "kidnapping").
    Used both to backfill existing rows and, going forward, could be called
    from the crawler pipeline directly instead of duplicating this logic in
    extract_news.py / extract_events.py's own prompts."""
    try:
        response = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=60,
            messages=[{"role": "user", "content": _build_prompt(headline, subtitle, category)}],
        )
        text = _strip_code_fences(response.content[0].text)
        data = json.loads(text)
        if not isinstance(data, list):
            return []
        return [t for t in data if t in TOPICS]
    except Exception:
        return []

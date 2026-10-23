"""Per-snippet classification to help a human reviewer scan quickly — NOT
a judgment on whether the overall story is a real pattern. Classifies the
NATURE of each individual snippet (is this a dated incident, background
description, a future/planned project, an opinion) so the reviewer can see
at a glance which snippets are real evidence vs. noise, without reading
every raw snippet cold. The human still makes the actual approve/discard
call; this never decides that.
"""
from __future__ import annotations
import json

import anthropic

_VALID_TAGS = {"incident", "background", "future", "opinion", "unrelated"}

_SYSTEM_PROMPT = """You're helping a human reviewer quickly scan search-result snippets about a specific place, to find a recurring local pattern (e.g. a place that floods, a road that jams — repeatedly).

For EACH snippet given, classify it with exactly one tag and a short one-line note describing what it actually is — do NOT judge whether a pattern exists overall, only describe what this individual snippet is:

- "incident": describes a specific dated (or roughly dated) past/current occurrence — this is the real evidence a pattern would be built from.
- "background": general description of the place itself (what it is, its history, its location) — not a dated event.
- "future": describes a planned/upcoming project or change — not something that has already recurred.
- "opinion": a community reaction, complaint, or joke (e.g. a Reddit/social post) — real local voice, but not an independently-confirmed fact.
- "unrelated": doesn't actually seem to be about this recurring issue at all.

Return ONLY valid JSON: a list of {"link": "<the exact link given>", "tag": "incident|background|future|opinion|unrelated", "note": "<one short factual sentence, under 15 words>"}, one entry per snippet, in the same order given."""


def _build_user_prompt(place_label: str, city: str, snippets: list[dict]) -> str:
    lines = [f"Place: {place_label}, {city}\n\nSnippets:\n"]
    for i, s in enumerate(snippets, 1):
        lines.append(f"{i}. [{s.get('domain','')}] {s.get('title','')}\n   {s.get('snippet','')}\n   link: {s.get('link','')}\n")
    return "\n".join(lines)


def generate_glosses(place_label: str, city: str, snippets: list[dict], client: anthropic.Anthropic | None = None) -> dict[str, dict]:
    """Returns {link: {"tag": ..., "note": ...}} for the given snippets.
    Matches primarily by POSITION (the prompt requires the model return
    items in the same order given, which is far more reliable than
    exact-string matching a long URL the model might subtly retype) —
    falls back to link-matching only to sanity-check, never to exclude a
    gloss just because a link was retyped slightly. A snippet the model
    skipped entirely still gets no gloss — the review page shows it
    ungevaluated rather than guessing."""
    if not snippets:
        return {}
    client = client or anthropic.Anthropic()
    # ~130 tokens/snippet covers link+tag+note comfortably even for the
    # longest real URLs seen so far; floor of 4096 for small batches.
    max_tokens = max(4096, len(snippets) * 130)
    # Tried prompt caching on this system prompt — verified live it never
    # activates (cache_creation/cache_read both 0 across repeat calls):
    # the prompt is ~300 tokens, under the minimum cacheable prefix size.
    # Not worth the dead cache_control annotation; reverted rather than
    # leave code implying a saving that isn't real.
    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=max_tokens,
        system=_SYSTEM_PROMPT,
        messages=[{"role": "user", "content": _build_user_prompt(place_label, city, snippets)}],
    )
    print(
        f"[gloss-usage] {place_label!r}: input={response.usage.input_tokens} output={response.usage.output_tokens}",
        file=__import__("sys").stderr,
    )
    text = response.content[0].text.strip()
    if text.startswith("```"):
        text = text.split("```")[1]
        if text.startswith("json"):
            text = text[4:]
    try:
        items = json.loads(text)
    except json.JSONDecodeError:
        if response.stop_reason == "max_tokens":
            print(f"[gloss] truncated at max_tokens={max_tokens} for {len(snippets)} snippets — glosses skipped for this place", file=__import__("sys").stderr)
        return {}  # glosses are an aid, not load-bearing — fail soft, review page still works without them

    result = {}
    if len(items) == len(snippets):
        # Trust position — this is the common case and the most reliable one.
        for snip, item in zip(snippets, items):
            tag = item.get("tag")
            if tag in _VALID_TAGS:
                result[snip["link"]] = {"tag": tag, "note": item.get("note", "")}
    else:
        # Counts don't match (model skipped or added an entry) — fall
        # back to exact-link matching for whatever can still be matched.
        for item in items:
            link = item.get("link")
            tag = item.get("tag")
            if link and tag in _VALID_TAGS:
                result[link] = {"tag": tag, "note": item.get("note", "")}
    return result

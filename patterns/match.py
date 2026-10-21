from __future__ import annotations
import re

from patterns.search import Snippet

_STOPWORDS = {"the", "a", "an", "of", "near"}


def normalize_place_label(place: str) -> str:
    """Lowercase, strip stopwords, collapse whitespace — deterministic,
    no LLM involved. Doesn't need to be perfect, just stable enough that
    the same real place collapses to the same key run after run."""
    words = re.findall(r"[a-z0-9]+", place.lower())
    words = [w for w in words if w not in _STOPWORDS]
    return " ".join(words)


def compute_match_key(city: str, place_label: str) -> str:
    return f"{city.strip().lower()}|{normalize_place_label(place_label)}"


def find_existing_pattern(supabase_client, city: str, place_label: str) -> dict | None:
    """Deterministic lookup only — same is_semantic_duplicate-style
    matching the real crawler already uses for within-cycle dedup
    (crawler/dedupe.py), extended here to match against a PERSISTENT
    table instead of just the last few days. No Claude call: this either
    finds the same real place again or it doesn't."""
    key = compute_match_key(city, place_label)
    res = (
        supabase_client.table("city_patterns")
        .select("*")
        .eq("match_key", key)
        .limit(1)
        .execute()
    )
    return res.data[0] if res.data else None


def has_new_snippets(existing_pattern: dict, new_snippets: list[Snippet]) -> bool:
    """True if any newly collected snippet link wasn't already stored on
    this pattern — the trigger for needs_rereview on a discarded pattern,
    and for has_new_episode on an approved one."""
    old_links = {s.get("link") for s in (existing_pattern.get("raw_snippets") or [])}
    return any(s.link not in old_links for s in new_snippets)

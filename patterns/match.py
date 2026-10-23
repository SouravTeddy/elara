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


def group_duplicate_themes(themes: list[dict], threshold: float = 0.5) -> list[list[dict]]:
    """Groups picked discovery themes scoped to the same (city,
    neighborhood) whose theme_label overlaps by >= threshold (word-set
    Jaccard on normalize_place_label — same metric and threshold already
    used in patterns/live_viral.py and patterns/news_overlap.py, for
    consistency rather than a new guessed number) — e.g. "Garbage dumping
    and waste management issues" vs "Garbage and waste management
    failures" scores 0.57. For within-batch merging before seeding, so two
    differently-worded discovery runs of the same real issue don't become
    two separate city_patterns rows. Most groups will be size 1 (no
    duplicate found). Not a full transitive clustering — fine at the
    handful-of-themes-per-batch scale this runs at."""
    groups: list[list[dict]] = []
    used: set[int] = set()
    for i, t in enumerate(themes):
        if i in used:
            continue
        words_i = set(normalize_place_label(t["theme_label"]).split())
        group = [t]
        used.add(i)
        for j in range(i + 1, len(themes)):
            if j in used:
                continue
            u = themes[j]
            if u["city"] != t["city"] or u.get("neighborhood") != t.get("neighborhood"):
                continue
            words_j = set(normalize_place_label(u["theme_label"]).split())
            if not words_i or not words_j:
                continue
            overlap = len(words_i & words_j) / len(words_i | words_j)
            if overlap >= threshold:
                group.append(u)
                used.add(j)
        groups.append(group)
    return groups


def has_new_snippets(existing_pattern: dict, new_snippets: list[Snippet]) -> bool:
    """True if any newly collected snippet link wasn't already stored on
    this pattern — the trigger for needs_rereview on a discarded pattern,
    and for has_new_episode on an approved one."""
    old_links = {s.get("link") for s in (existing_pattern.get("raw_snippets") or [])}
    return any(s.link not in old_links for s in new_snippets)

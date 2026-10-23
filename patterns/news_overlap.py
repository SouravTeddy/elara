"""Finds regular-category city_events rows that cover the same real-world
event as a picked viral-moment theme — see patterns/CONTENT_RULES.md rule
3: when a viral moment is picked, the matching news pin(s) should be
removed automatically (the pick itself stays a manual human decision;
only the resulting news-pin removal is automatic).
"""
from __future__ import annotations

from crawler.dedupe import canonical_url
from patterns.match import normalize_place_label

_WORD_OVERLAP_THRESHOLD = 0.5
# Lower bar than _WORD_OVERLAP_THRESHOLD — only guarding against the
# multi-topic-source false positive found in CONTENT_RULES.md #6, not
# meant to be a second real match condition. A city_events row's
# source_url is one specific article, not a broad discussion thread, so
# this is lower-risk than the other three link-overlap checks to begin
# with, but kept here anyway for consistency now that the failure mode
# is known.
_LINK_MATCH_WORD_FLOOR = 0.2


def find_overlapping_news_events(supabase, city: str, neighborhood_id: str | None, theme_label: str, source_links: set[str]) -> list[dict]:
    query = supabase.table("city_events").select("*").eq("city", city)
    if neighborhood_id:
        query = query.eq("neighborhood", neighborhood_id)
    rows = query.execute().data or []

    canon_links = {canonical_url(l) for l in source_links}
    theme_words = set(normalize_place_label(theme_label).split())
    matches = []
    for row in rows:
        source_url = row.get("source_url")
        if source_url and canonical_url(source_url) in canon_links:
            row_words = set(normalize_place_label(row.get("headline", "")).split())
            ratio = len(theme_words & row_words) / len(theme_words | row_words) if (theme_words or row_words) else 0
            if ratio >= _LINK_MATCH_WORD_FLOOR:
                matches.append(row)
            continue
        # Same-neighborhood headline word-overlap fallback — different
        # outlets covering the same incident rarely share a source_url,
        # and rarely phrase the headline in the same word order either
        # (character-sequence similarity undercounts a reworded headline
        # of the same event), so this compares word sets, not sequences.
        # Citywide (no neighborhood on the theme) skips this fallback:
        # comparing one label against every city_events headline in the
        # city is too loose to trust without the neighborhood narrowing it.
        if not neighborhood_id or not theme_words:
            continue
        row_words = set(normalize_place_label(row.get("headline", "")).split())
        if not row_words:
            continue
        overlap = len(theme_words & row_words) / len(theme_words | row_words)
        if overlap >= _WORD_OVERLAP_THRESHOLD:
            matches.append(row)
    return matches

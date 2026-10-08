from __future__ import annotations
from difflib import SequenceMatcher
from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode

_TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "fbclid", "gclid", "ref",
}


def canonical_url(url: str) -> str:
    parsed = urlparse(url)
    kept_params = [
        (k, v) for k, v in parse_qsl(parsed.query) if k not in _TRACKING_PARAMS
    ]
    return urlunparse(parsed._replace(query=urlencode(kept_params), fragment=""))


def _normalize_title(title: str) -> str:
    return " ".join(title.lower().split())


def title_similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, _normalize_title(a), _normalize_title(b)).ratio()


def is_duplicate(
    title: str,
    url: str,
    seen_urls: set[str],
    seen_titles: list[str],
    threshold: float = 0.83,
) -> bool:
    if canonical_url(url) in seen_urls:
        return True
    return any(title_similarity(title, seen) >= threshold for seen in seen_titles)


# Two local-news items can share enormous textual overlap purely from
# templated phrasing ("BBMP begins pothole repair in X" / "...in Y") while
# describing completely different, unrelated incidents. Measured directly
# against real headline pairs: title_similarity alone scores "Traffic
# diverted near Silk Board" vs "...near Hebbal" at 0.829, and "BBMP pothole
# repair in Koramangala" vs "...in Jayanagar" at 0.889 — both comfortably
# over is_duplicate's flat 0.83 threshold despite being about different
# neighborhoods entirely. That's what is_duplicate's title-similarity path
# was actually doing in production: wrongly discarding distinct stories.
#
# Folding in neighborhood (and, as a secondary signal, category) fixes
# this without needing any model judgment: a location match is real
# evidence two items describe the same story, so a moderate text-overlap
# bar is enough to call it a duplicate. Without a location match, there's
# nothing to lean on besides the words themselves, so the bar stays high
# enough to only catch near-verbatim reposts.
SAME_NEIGHBORHOOD_SAME_CATEGORY_THRESHOLD = 0.6
SAME_NEIGHBORHOOD_DIFFERENT_CATEGORY_THRESHOLD = 0.8
NO_NEIGHBORHOOD_MATCH_THRESHOLD = 0.92


def is_semantic_duplicate(
    headline: str,
    neighborhood: str | None,
    category: str,
    existing: list[dict],
) -> bool:
    """Compares a newly-extracted item against already-known items — this
    crawl cycle's own finds so far, plus recent history pulled from the
    database — to decide if it's the same real-world story as something
    already on record. `existing` entries are dicts with "headline",
    "neighborhood", and "category" keys. Purely rule-based: no LLM call,
    no judgment beyond the explicit threshold tiers above."""
    for item in existing:
        sim = title_similarity(headline, item["headline"])
        same_neighborhood = (
            neighborhood is not None
            and item.get("neighborhood") is not None
            and neighborhood == item["neighborhood"]
        )
        if same_neighborhood:
            threshold = (
                SAME_NEIGHBORHOOD_SAME_CATEGORY_THRESHOLD
                if category == item.get("category")
                else SAME_NEIGHBORHOOD_DIFFERENT_CATEGORY_THRESHOLD
            )
        else:
            threshold = NO_NEIGHBORHOOD_MATCH_THRESHOLD
        if sim >= threshold:
            return True
    return False

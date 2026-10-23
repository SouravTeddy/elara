"""Reads the viral-moment items already hand-populated into
prototype/index.html — there's no production table for viral content yet
(see db/migrations/010's comment), so the live app's own JS array is the
only source of truth for what's already on the map. Used by
review_server.py to flag newly discovered viral themes that look like
something already live, before a human picks them.
"""
from __future__ import annotations
import re
from pathlib import Path

from patterns.match import normalize_place_label

_INDEX_HTML = Path(__file__).resolve().parent.parent / "prototype" / "index.html"


def load_live_viral_items(html_path: Path = _INDEX_HTML) -> list[dict]:
    items = []
    for line in html_path.read_text().splitlines():
        if "category: 'viral'" not in line:
            continue
        nb = re.search(r'neighborhood:\s*"([^"]*)"', line)
        hl = re.search(r'headline:\s*"([^"]*)"', line)
        if not hl:
            continue
        items.append({
            "neighborhood": nb.group(1) if nb else None,
            "headline": hl.group(1),
            "links": re.findall(r'url:\s*"([^"]+)"', line),
        })
    return items


def find_live_duplicate(theme_label: str, neighborhood_name: str | None, source_links: set[str], live_items: list[dict]) -> str | None:
    """Returns the matching live headline, or None. Advisory only — a
    human decides skip/merge, so this favors catching likely matches
    over being exact: link overlap first (strongest signal, ignores
    neighborhood in case a theme got re-scoped), then a loose word-overlap
    match on the label gated by same neighborhood."""
    theme_words = set(normalize_place_label(theme_label).split())
    for live in live_items:
        if source_links and live["links"] and source_links & set(live["links"]):
            return live["headline"]
    if not neighborhood_name:
        return None
    for live in live_items:
        if not live["neighborhood"] or live["neighborhood"].lower() != neighborhood_name.lower():
            continue
        live_words = set(normalize_place_label(live["headline"]).split())
        if not theme_words or not live_words:
            continue
        overlap = len(theme_words & live_words) / len(theme_words | live_words)
        if overlap >= 0.5:
            return live["headline"]
    return None

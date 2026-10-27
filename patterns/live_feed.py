"""Publishes finalized pattern/viral content to the live-serving tables
(city_patterns.published_pin_id, live_viral_pins) that main.py's
/pattern-feed and /viral-feed endpoints read from — the automatic
replacement for the old populate_patterns.py/populate_viral.py scripts,
which wrote JS literals into prototype/index.html (meaning every content
update needed a new mobile app store release). Same human-reviewed
pipeline feeds this (discover -> pick -> seed -> approve -> synthesize) —
only the LAST step changed, from a file edit to a database write.

Dedup logic (word-overlap on headline, scoped to the same city) is the
same approach the old scripts used, just checking against rows ALREADY
published in the live tables instead of regex-parsing prototype/index.html.
"""
from __future__ import annotations
import re
import secrets
import sys
from datetime import date

from city.gazetteer import load_neighborhoods
from patterns.match import normalize_place_label

_MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
_DUPLICATE_WORD_OVERLAP_THRESHOLD = 0.3


def format_episode_when(occurred_at: str | None, precision: str | None) -> tuple[str | None, str | None]:
    """Returns (when_display_string, year) for one episode. Trusts the
    ACTUAL string shape over the stored precision label — real synthesis
    output has had precision say "day" while occurred_at was only
    "YYYY-MM", so shape-based fallback avoids a crash either way."""
    if not occurred_at or precision == 'unknown':
        return None, (occurred_at[:4] if occurred_at else None)
    parts = occurred_at[:10].split('-')
    if precision == 'year' or len(parts) == 1:
        return None, parts[0]
    if precision == 'month' or len(parts) == 2:
        y, m = parts[0], parts[1]
        return f'{_MONTHS[int(m) - 1]} {y}', y
    y, m, d = parts[0], parts[1], parts[2]
    return f'{int(d)} {_MONTHS[int(m) - 1]} {y}', y


def build_episode_dict(e: dict) -> dict:
    when, year = format_episode_when(e.get('occurred_at'), e.get('occurred_precision'))
    return {
        'year': year, 'label': e.get('label'), 'when': when,
        'cat': e['category'], 'isOpinion': e.get('is_opinion', False),
        'headline': e['headline'], 'desc': e['description'],
        'src': e['source_name'], 'url': e.get('source_url'),
    }


def _neighborhood_info(city: str, neighborhood_id: str | None) -> tuple[str | None, float | None, float | None]:
    if not neighborhood_id:
        return None, None, None
    try:
        nbs = load_neighborhoods(city)
    except ValueError:
        return None, None, None
    for nb in nbs:
        if nb.id == neighborhood_id:
            return nb.name, nb.lat, nb.lon
    return None, None, None


def _is_duplicate(headline: str, city: str, existing_headlines_by_city: dict[str, list[set]]) -> bool:
    words = set(normalize_place_label(headline).split())
    if not words:
        return False
    for other_words in existing_headlines_by_city.get(city, []):
        if not other_words:
            continue
        overlap = len(words & other_words) / len(words | other_words)
        if overlap >= _DUPLICATE_WORD_OVERLAP_THRESHOLD:
            return True
    return False


def _slugify(label: str, maxlen: int = 44) -> str:
    return re.sub(r'[^a-z0-9]+', '-', label.lower()).strip('-')[:maxlen].rstrip('-')


def publish_new_patterns(supabase) -> dict:
    """Publishes every approved+synthesized pattern that hasn't been
    published yet (published_pin_id IS NULL) and isn't a content-duplicate
    of one already live. Returns {"published": [...], "skipped_duplicate":
    [...], "skipped_no_neighborhood": [...]}."""
    candidates = (
        supabase.table("city_patterns").select("*")
        .eq("status", "approved")
        .not_.is_("headline", "null")
        .is_("published_pin_id", "null")
        .execute().data
    )
    already_live = (
        supabase.table("city_patterns").select("city,headline")
        .not_.is_("published_pin_id", "null")
        .execute().data
    )
    existing_by_city: dict[str, list[set]] = {}
    for row in already_live:
        existing_by_city.setdefault(row["city"], []).append(set(normalize_place_label(row["headline"]).split()))

    published, skipped_dup, skipped_no_nb = [], [], []
    used_ids = set()
    for p in candidates:
        nb_name, lat, lon = _neighborhood_info(p["city"], p.get("neighborhood"))
        if nb_name is None:
            skipped_no_nb.append(p["place_label"])
            continue
        if _is_duplicate(p["headline"], p["city"], existing_by_city):
            skipped_dup.append(p["place_label"])
            continue

        slug = _slugify(p["place_label"])
        pin_id = f"pt-{slug}"
        while pin_id in used_ids:
            pin_id = f"pt-{slug}-{secrets.token_hex(2)}"
        used_ids.add(pin_id)

        episodes = supabase.table("city_pattern_episodes").select("*").eq("pattern_id", p["id"]).execute().data
        if not episodes:
            continue

        supabase.table("city_patterns").update({"published_pin_id": pin_id}).eq("id", p["id"]).execute()
        existing_by_city.setdefault(p["city"], []).append(set(normalize_place_label(p["headline"]).split()))
        published.append({"pin_id": pin_id, "place_label": p["place_label"], "city": p["city"]})

    return {"published": published, "skipped_duplicate": skipped_dup, "skipped_no_neighborhood": skipped_no_nb}


def publish_new_viral(supabase) -> dict:
    """Publishes every picked viral_moment theme not already in
    live_viral_pins (checked by source_theme_id) and not a content-
    duplicate of an already-live one."""
    picked = (
        supabase.table("city_discovery_themes").select("*")
        .eq("theme_type", "viral_moment").eq("status", "picked")
        .execute().data
    )
    already_published_theme_ids = {
        row["source_theme_id"] for row in
        supabase.table("live_viral_pins").select("source_theme_id").execute().data
        if row.get("source_theme_id")
    }
    already_live = supabase.table("live_viral_pins").select("city,headline").execute().data
    existing_by_city: dict[str, list[set]] = {}
    for row in already_live:
        existing_by_city.setdefault(row["city"], []).append(set(normalize_place_label(row["headline"]).split()))

    platform_names = {'facebook.com': 'Facebook', 'youtube.com': 'YouTube', 'instagram.com': 'Instagram',
                       'reddit.com': 'Reddit', 'twitter.com': 'X', 'x.com': 'X'}

    def friendly_name(domain):
        domain = (domain or '').lower().lstrip('www.')
        if domain in platform_names:
            return platform_names[domain]
        return (domain.split('.')[0].replace('-', ' ').title() or 'Source') if domain else 'Source'

    published, skipped_dup, skipped_no_nb = [], [], []
    used_ids = set()
    for t in picked:
        if t["id"] in already_published_theme_ids:
            # Already has a live pin (published by an earlier call) but
            # never got its own status flipped — the same gap as the
            # other two skip paths, just for the "normal" fast case where
            # source_theme_id already links it. Without this, a theme
            # published in an earlier run would sit at 'picked' forever.
            supabase.table("city_discovery_themes").update({"status": "published"}).eq("id", t["id"]).execute()
            continue
        nb_name, lat, lon = _neighborhood_info(t["city"], t.get("neighborhood"))
        if nb_name is None:
            skipped_no_nb.append(t["theme_label"])
            continue
        if _is_duplicate(t["theme_label"], t["city"], existing_by_city):
            skipped_dup.append(t["theme_label"])
            # Same real story as something already live, just reworded —
            # resolved, not pending. Without this, a duplicate pick sat at
            # 'picked' forever since it never reaches the insert below
            # (the one place that used to set 'published'), permanently
            # inflating the review queue's "All" count the same way the
            # missing status-update bug did before this fix.
            supabase.table("city_discovery_themes").update({"status": "published"}).eq("id", t["id"]).execute()
            continue

        seen_links, sources = set(), []
        for s in (t.get("source_results") or []):
            link = s.get("link")
            if not link or link in seen_links:
                continue
            seen_links.add(link)
            sources.append({"name": friendly_name(s.get("domain")), "url": link})
        if not sources:
            continue

        pin_id = f"vm-{secrets.token_hex(4)}"
        while pin_id in used_ids:
            pin_id = f"vm-{secrets.token_hex(4)}"
        used_ids.add(pin_id)

        supabase.table("live_viral_pins").insert({
            "id": pin_id, "city": t["city"], "neighborhood": nb_name,
            "lat": lat, "lng": lon, "headline": t["theme_label"],
            "subtitle": t.get("theme_summary") or t["theme_label"],
            "source_name": sources[0]["name"], "sources": sources,
            "badge_tag": None, "source_theme_id": t["id"],
        }).execute()
        existing_by_city.setdefault(t["city"], []).append(set(normalize_place_label(t["theme_label"]).split()))
        # The actual bug fix: previously only live_viral_pins got written,
        # leaving the source theme stuck at 'picked' forever — which is
        # exactly what made the review page's "All" tab count grow stale
        # over time (reported live: 224 shown when only 118 were real).
        supabase.table("city_discovery_themes").update({"status": "published"}).eq("id", t["id"]).execute()
        published.append({"pin_id": pin_id, "theme_label": t["theme_label"], "city": t["city"]})

    return {"published": published, "skipped_duplicate": skipped_dup, "skipped_no_neighborhood": skipped_no_nb}

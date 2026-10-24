"""Search -> match -> write candidates to city_patterns for human review.
No Claude judgment call anywhere in this file — glosses describe snippets,
never whether a pattern is real; that stays with the reviewer.

Two ways a place ends up here:
1. PLACES below — explicit, manually researched landmarks, refreshed every
   time run() is called (the original weekly job; keeps existing patterns'
   episode data current even if nothing new was ever discovered for them).
2. A discovery theme the reviewer picked (see patterns/discover.py +
   review_server.py's "Run Seeder on Picked Themes") — calls
   collect_for_place() directly with the theme's label, same function,
   same logic, just not from the PLACES loop.
"""
from __future__ import annotations
import os
import sys

from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))

from datetime import datetime, timezone

import anthropic

from patterns.search import collect_snippets
from patterns.match import compute_match_key, find_existing_pattern, has_new_snippets
from patterns.gloss import generate_glosses
from crawler.search import parse_result_date
from db.supabase_client import get_supabase_client

PLACES = [
    {"city": "mumbai", "neighborhood": "andheri", "place_label": "Andheri Subway"},
    {"city": "delhi", "neighborhood": None, "place_label": "Yamuna river near Kalindi Kunj"},  # "kalindi_kunj" isn't in city/seed/delhi.json's gazetteer — left null rather than inventing an id
    {"city": "pune", "neighborhood": "katraj", "place_label": "Katraj Tunnel"},
    {"city": "bangalore", "neighborhood": "hsr_layout", "place_label": "Agara Lake"},  # Agara Lake has no own gazetteer entry; it sits directly adjacent to HSR Layout, a real existing entry, not an invented coordinate
]


def collect_for_place(supabase, claude, api_key: str, city: str, neighborhood: str | None, label: str, extra_source_results: list[dict] | None = None) -> dict:
    """Runs the full search+gloss+match+write cycle for one place. Returns
    a small log entry describing what happened, same shape whether called
    from the PLACES loop or from a picked discovery theme.

    extra_source_results: discovery-stage source_results (patterns/discover.py's
    shape — title/link/snippet/domain/query/date) to fold in alongside this
    call's own fresh search, deduped by link. Used when the review-server
    seeder merges two near-duplicate discovery themes into one seed call —
    without this, the discovery stage's own evidence would otherwise be
    thrown away entirely at seed time, and Claude would only see whatever
    the fresh confirm-search happens to re-find on its own."""
    entry = {"place_label": label, "city": city}
    snippets = collect_snippets(label, city, api_key)
    entry["snippet_count"] = len(snippets)

    now = datetime.now(timezone.utc)
    raw_snippets_payload = []
    seen_links = set()
    for s in snippets:
        # Pre-parsed into a real date here, in Python, rather than handed
        # to Claude as a raw "1 month ago" string — relative-date
        # arithmetic is exactly the kind of thing deterministic code does
        # more reliably than an LLM, and this is the same parser already
        # validated for the news crawler's own freshness check
        # (crawler/search.py).
        parsed = parse_result_date(s.date, now=now)
        raw_snippets_payload.append({
            "title": s.title, "link": s.link, "snippet": s.snippet,
            "domain": s.domain, "query": s.query,
            "search_date": s.date,  # raw display string, kept for audit/review
            "parsed_date": parsed.date().isoformat() if parsed else None,
        })
        seen_links.add(s.link)
    merged_extra_count = 0
    for s in (extra_source_results or []):
        link = s.get("link")
        if not link or link in seen_links:
            continue
        parsed = parse_result_date(s.get("date"), now=now)
        raw_snippets_payload.append({
            "title": s.get("title"), "link": link, "snippet": s.get("snippet"),
            "domain": s.get("domain"), "query": s.get("query"),
            "search_date": s.get("date"),
            "parsed_date": parsed.date().isoformat() if parsed else None,
        })
        seen_links.add(link)
        merged_extra_count += 1
    entry["merged_extra_count"] = merged_extra_count
    # Per-snippet classification for the reviewer (incident/background/
    # future/opinion/unrelated) — an aid, not a judgment on the pattern
    # itself; merged onto each snippet dict as "gloss".
    glosses = generate_glosses(label, city, raw_snippets_payload, client=claude)
    for s in raw_snippets_payload:
        if s["link"] in glosses:
            s["gloss"] = glosses[s["link"]]
    entry["glossed_count"] = len(glosses)

    existing = find_existing_pattern(supabase, city, label)

    if existing is None:
        inserted = supabase.table("city_patterns").insert({
            "city": city,
            "neighborhood": neighborhood,
            "place_label": label,
            "match_key": compute_match_key(city, label),
            "status": "pending",
            "raw_snippets": raw_snippets_payload,
        }).execute()
        entry["action"] = "new_candidate"
        entry["pattern_id"] = inserted.data[0]["id"]
        return entry

    new_evidence = has_new_snippets(existing, snippets)
    update = {"raw_snippets": raw_snippets_payload}
    if existing["status"] == "discarded" and new_evidence:
        update["needs_rereview"] = True
        entry["action"] = "flagged_for_rereview"
    elif existing["status"] == "approved" and new_evidence:
        update["has_new_episode"] = True
        entry["action"] = "flagged_new_episode"
    elif existing["status"] == "pending":
        entry["action"] = "refreshed_pending"
    else:
        entry["action"] = "no_change"
    entry["pattern_id"] = existing["id"]
    supabase.table("city_patterns").update(update).eq("id", existing["id"]).execute()
    return entry


def run():
    supabase = get_supabase_client()
    if supabase is None:
        print("No Supabase client — check .env", file=sys.stderr)
        sys.exit(1)

    api_key = os.environ["SERPER_API_KEY"]
    claude = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

    for place in PLACES:
        city, neighborhood, label = place["city"], place["neighborhood"], place["place_label"]
        print(f"\n=== {label}, {city} ===")
        entry = collect_for_place(supabase, claude, api_key, city, neighborhood, label)
        print(f"Collected {entry['snippet_count']} unique snippets, glossed {entry['glossed_count']}")
        print(f"-> {entry['action']}")


if __name__ == "__main__":
    run()

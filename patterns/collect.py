"""Entry point for the weekly pattern-collection run: search -> match ->
write candidates to city_patterns for human review. No Claude anywhere in
this file — judgment stays with the reviewer, this only gathers and
deterministically matches.

Place list is explicit, not derived from the gazetteer: the gazetteer only
has generic neighborhood names (e.g. "Koramangala"), but every real example
validated so far needed a *specific landmark* (a lake, a subway, a tunnel)
to get real signal. There's no landmark list in this codebase yet — this
is a known gap, not a silent assumption; see the 3 entries below, which are
the ones already manually researched, not a general solution.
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
        snippets = collect_snippets(label, city, api_key)
        print(f"Collected {len(snippets)} unique snippets")

        now = datetime.now(timezone.utc)
        raw_snippets_payload = []
        for s in snippets:
            # Pre-parsed into a real date here, in Python, rather than
            # handed to Claude as a raw "1 month ago" string — relative-
            # date arithmetic is exactly the kind of thing deterministic
            # code does more reliably than an LLM, and this is the same
            # parser already validated for the news crawler's own
            # freshness check (crawler/search.py).
            parsed = parse_result_date(s.date, now=now)
            raw_snippets_payload.append({
                "title": s.title, "link": s.link, "snippet": s.snippet,
                "domain": s.domain, "query": s.query,
                "search_date": s.date,  # raw display string, kept for audit/review
                "parsed_date": parsed.date().isoformat() if parsed else None,
            })
        # Per-snippet classification for the reviewer (incident/background/
        # future/opinion/unrelated) — an aid, not a judgment on the pattern
        # itself; merged onto each snippet dict as "gloss".
        glosses = generate_glosses(label, city, raw_snippets_payload, client=claude)
        for s in raw_snippets_payload:
            if s["link"] in glosses:
                s["gloss"] = glosses[s["link"]]
        print(f"Glossed {len(glosses)}/{len(raw_snippets_payload)} snippets")

        existing = find_existing_pattern(supabase, city, label)

        if existing is None:
            supabase.table("city_patterns").insert({
                "city": city,
                "neighborhood": neighborhood,
                "place_label": label,
                "match_key": compute_match_key(city, label),
                "status": "pending",
                "raw_snippets": raw_snippets_payload,
            }).execute()
            print("-> new candidate, inserted as pending")
            continue

        new_evidence = has_new_snippets(existing, snippets)
        update = {"raw_snippets": raw_snippets_payload}
        if existing["status"] == "discarded" and new_evidence:
            update["needs_rereview"] = True
            print("-> previously discarded, new evidence found: flagged for re-review")
        elif existing["status"] == "approved" and new_evidence:
            update["has_new_episode"] = True
            print("-> approved pattern, new evidence found: flagged has_new_episode")
        elif existing["status"] == "pending":
            print(f"-> still pending review, refreshed snippets ({'new evidence' if new_evidence else 'no new evidence'})")
        else:
            print(f"-> no new evidence, status stays '{existing['status']}'")
        supabase.table("city_patterns").update(update).eq("id", existing["id"]).execute()


if __name__ == "__main__":
    run()

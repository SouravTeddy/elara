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
from patterns.gloss import generate_glosses, generate_glosses_batch
from crawler.search import parse_result_date
from db.supabase_client import get_supabase_client

PLACES = [
    {"city": "mumbai", "neighborhood": "andheri", "place_label": "Andheri Subway"},
    {"city": "delhi", "neighborhood": None, "place_label": "Yamuna river near Kalindi Kunj"},  # "kalindi_kunj" isn't in city/seed/delhi.json's gazetteer — left null rather than inventing an id
    {"city": "pune", "neighborhood": "katraj", "place_label": "Katraj Tunnel"},
    {"city": "bangalore", "neighborhood": "hsr_layout", "place_label": "Agara Lake"},  # Agara Lake has no own gazetteer entry; it sits directly adjacent to HSR Layout, a real existing entry, not an invented coordinate
]


def _prepare_place(api_key: str, city: str, label: str, extra_source_results: list[dict] | None = None):
    """Search phase only — everything collect_for_place used to do before
    the gloss call. Split out so the real-volume seeding path
    (collect_for_places_batched) can run this for every group first, bundle
    ALL of their gloss calls into one Anthropic batch, then finish each
    group separately — instead of one group paying for its own isolated
    synchronous gloss call. Returns (raw_snippets_payload, snippets,
    merged_extra_count)."""
    snippets = collect_snippets(label, city, api_key)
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
    return raw_snippets_payload, snippets, merged_extra_count


def _finish_place(supabase, city: str, neighborhood: str | None, label: str,
                   raw_snippets_payload: list[dict], snippets, glosses: dict[str, dict], entry: dict) -> dict:
    """Match + write phase — everything collect_for_place used to do
    after the gloss call, now shared with the batched path."""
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


def collect_for_place(supabase, claude, api_key: str, city: str, neighborhood: str | None, label: str, extra_source_results: list[dict] | None = None) -> dict:
    """Runs the full search+gloss+match+write cycle for ONE place via a
    synchronous gloss call. Used by the legacy hand-picked PLACES refresh
    (run(), below) — low volume, run weekly, latency matters more than the
    batch discount there. The real-volume seeding path
    (review_server.py's run_seeder_on_picked) uses
    collect_for_places_batched instead, for the cost/throughput reasons
    documented on generate_glosses_batch.

    extra_source_results: discovery-stage source_results (patterns/discover.py's
    shape — title/link/snippet/domain/query/date) to fold in alongside this
    call's own fresh search, deduped by link. Used when the review-server
    seeder merges two near-duplicate discovery themes into one seed call —
    without this, the discovery stage's own evidence would otherwise be
    thrown away entirely at seed time, and Claude would only see whatever
    the fresh confirm-search happens to re-find on its own."""
    entry = {"place_label": label, "city": city}
    raw_snippets_payload, snippets, merged_extra_count = _prepare_place(api_key, city, label, extra_source_results)
    entry["snippet_count"] = len(snippets)
    entry["merged_extra_count"] = merged_extra_count
    # Per-snippet classification for the reviewer (incident/background/
    # future/opinion/unrelated) — an aid, not a judgment on the pattern
    # itself; merged onto each snippet dict as "gloss".
    glosses = generate_glosses(label, city, raw_snippets_payload, client=claude)
    return _finish_place(supabase, city, neighborhood, label, raw_snippets_payload, snippets, glosses, entry)


def collect_for_places_batched(supabase, claude, api_key: str, groups: list[dict]) -> list[dict]:
    """The real-volume seeding path. groups: list of {city, neighborhood,
    label, extra_source_results}. Runs every group's SEARCH phase
    concurrently (proven safe at this concurrency during the Mumbai/5-city
    seeding runs — Claude and Serper both scale ~linearly up to 4 workers,
    confirmed by direct benchmark), bundles every group's gloss call into
    ONE Anthropic Message Batch (50% cheaper, see generate_glosses_batch),
    then finishes each group's match+write once the batch returns.

    One group's search failure doesn't take down the batch — logged as
    'failed' and left out of the batch request, same per-group resilience
    contract run_seeder_on_picked already relies on. A group with zero
    search results still gets a chance to match/write (e.g. to flag
    rereview on an existing discarded pattern) even though there's nothing
    to gloss."""
    import concurrent.futures

    def _search_one(i, group):
        try:
            raw_snippets_payload, snippets, merged_extra_count = _prepare_place(
                api_key, group["city"], group["label"], group.get("extra_source_results"),
            )
            return i, group, raw_snippets_payload, snippets, merged_extra_count, None
        except Exception as e:
            return i, group, None, None, None, e

    prepared = [None] * len(groups)
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for i, group, raw_snippets_payload, snippets, merged_extra_count, err in pool.map(
            lambda args: _search_one(*args), enumerate(groups)
        ):
            prepared[i] = (group, raw_snippets_payload, snippets, merged_extra_count, err)

    batch_items = []  # (custom_id, place_label, city, snippets) for generate_glosses_batch
    for i, (group, raw_snippets_payload, snippets, merged_extra_count, err) in enumerate(prepared):
        if err is None and raw_snippets_payload:
            batch_items.append((str(i), group["label"], group["city"], raw_snippets_payload))

    all_glosses = generate_glosses_batch(batch_items, client=claude) if batch_items else {}

    log = []
    for i, (group, raw_snippets_payload, snippets, merged_extra_count, err) in enumerate(prepared):
        entry = {"place_label": group["label"], "city": group["city"]}
        if err is not None:
            entry["action"] = "failed"
            entry["error"] = f"{type(err).__name__}: {err}"
            log.append(entry)
            continue
        entry["snippet_count"] = len(snippets)
        entry["merged_extra_count"] = merged_extra_count
        glosses = all_glosses.get(str(i), {})
        try:
            log.append(_finish_place(
                supabase, group["city"], group.get("neighborhood"), group["label"],
                raw_snippets_payload, snippets, glosses, entry,
            ))
        except Exception as e:
            entry["action"] = "failed"
            entry["error"] = f"{type(e).__name__}: {e}"
            log.append(entry)
    return log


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

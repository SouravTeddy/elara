"""Runs Claude synthesis over every status='approved' pattern and writes
the result: headline/frame/category_hint onto city_patterns, and replaces
city_pattern_episodes for that pattern. Never touches a pattern's status —
approval stays a human decision made elsewhere (the review server)."""
from __future__ import annotations
import os
import sys

from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))

import anthropic

from patterns.synthesize import synthesize, synthesize_batch
from db.supabase_client import get_supabase_client


def run_synthesis_for_approved(supabase, client) -> list[dict]:
    """Shared by the CLI entrypoint and the review page's button. Returns
    one log entry per approved pattern: {place_label, city, status, ...}.

    Skips a pattern that's already been synthesized (last_synthesized_at
    set) UNLESS has_new_episode is true — found live before this existed:
    running this over all 92 approved Bangalore patterns would have
    silently re-synthesized the 2 that were already done (Agara Lake, the
    HSR garbage pattern), wasting tokens and — since synthesis is
    non-deterministic — risking different output than what's already
    manually copied into the live app, with nothing surfacing that drift."""
    approved = supabase.table("city_patterns").select("*").eq("status", "approved").execute().data
    log = []

    for pattern in approved:
        entry = {"place_label": pattern["place_label"], "city": pattern["city"]}
        if pattern.get("last_synthesized_at") and not pattern.get("has_new_episode"):
            entry["status"] = "skipped"
            entry["detail"] = "already synthesized, no new evidence since"
            log.append(entry)
            continue
        try:
            result = synthesize(pattern["place_label"], pattern["city"], pattern["raw_snippets"], client=client)
        except Exception as e:
            entry["status"] = "failed"
            entry["detail"] = str(e)
            log.append(entry)
            continue

        if result.get("insufficient"):
            # Mark as attempted (last_synthesized_at) even though nothing
            # was written — without this, the skip logic above never
            # triggers for an insufficient pattern, so every future
            # synthesis run would silently re-pay to re-ask Claude the
            # same question forever. headline/frame/episodes stay null,
            # which is the real signal something needs a human decision
            # (discard it, or move its snippets to a more specific place
            # via the review page) — this never happens automatically.
            supabase.table("city_patterns").update({"last_synthesized_at": "now()"}).eq("id", pattern["id"]).execute()
            entry["status"] = "insufficient"
            entry["detail"] = result["reason"]
            log.append(entry)
            continue

        _write_synthesis_ok(supabase, pattern, result, entry)
        log.append(entry)

    # See run_synthesis_for_approved_batched's identical comment — this is
    # the automatic replacement for the old manual populate_patterns.py step.
    from patterns.live_feed import publish_new_patterns
    publish_new_patterns(supabase)

    return log


def _write_synthesis_ok(supabase, pattern: dict, result: dict, entry: dict) -> None:
    """Shared by the synchronous and batched paths — writes a successful
    synthesize()/synthesize_batch() result onto city_patterns +
    city_pattern_episodes, and fills in entry["status"/"headline"/
    "episode_count"]."""
    supabase.table("city_patterns").update({
        "headline": result["headline"],
        "frame": result["frame"],
        "category_hint": result["category_hint"],
        "tone": result["tone"],
        "last_synthesized_at": "now()",
        "has_new_episode": False,  # this write IS the new baseline
    }).eq("id", pattern["id"]).execute()

    supabase.table("city_pattern_episodes").delete().eq("pattern_id", pattern["id"]).execute()
    episode_rows = [
        {
            "pattern_id": pattern["id"],
            "label": e.get("label"),
            "occurred_at": e.get("occurred_at"),
            "occurred_precision": e["occurred_precision"],
            "category": e["category"],
            "headline": e["headline"],
            "description": e["description"],
            "is_opinion": e.get("is_opinion", False),
            "source_name": e["source_name"],
            "source_url": e.get("source_url"),
        }
        for e in result["episodes"]
    ]
    supabase.table("city_pattern_episodes").insert(episode_rows).execute()

    entry["status"] = "ok"
    entry["headline"] = result["headline"]
    entry["episode_count"] = len(episode_rows)


def run_synthesis_for_approved_batched(supabase, client) -> list[dict]:
    """Real-volume counterpart to run_synthesis_for_approved — same skip
    logic (already-synthesized-and-unchanged patterns never re-pay), but
    every pattern needing synthesis goes through ONE Anthropic Message
    Batch (synthesize_batch) instead of one call per pattern. 50% cheaper
    per Anthropic's own batch pricing; this workload is a textbook fit
    since nothing here needs a real-time answer."""
    approved = supabase.table("city_patterns").select("*").eq("status", "approved").execute().data
    log = []
    by_id = {}
    items = []
    for pattern in approved:
        entry = {"place_label": pattern["place_label"], "city": pattern["city"]}
        if pattern.get("last_synthesized_at") and not pattern.get("has_new_episode"):
            entry["status"] = "skipped"
            entry["detail"] = "already synthesized, no new evidence since"
            log.append(entry)
            continue
        by_id[pattern["id"]] = (pattern, entry)
        items.append((pattern["id"], pattern["place_label"], pattern["city"], pattern["raw_snippets"]))

    if not items:
        return log

    results = synthesize_batch(items, client=client)

    for pattern_id, (pattern, entry) in by_id.items():
        result = results.get(pattern_id, {"_error": "failed", "detail": "missing from batch results"})
        if result.get("_error"):
            entry["status"] = "failed"
            entry["detail"] = result["detail"]
        elif result.get("insufficient"):
            # Same reasoning as the synchronous path: mark attempted so
            # this doesn't silently re-pay forever.
            supabase.table("city_patterns").update({"last_synthesized_at": "now()"}).eq("id", pattern_id).execute()
            entry["status"] = "insufficient"
            entry["detail"] = result["reason"]
        else:
            _write_synthesis_ok(supabase, pattern, result, entry)
        log.append(entry)

    # Publishing to the live map is the automatic replacement for the old
    # manual populate_patterns.py step — happens right here regardless of
    # whether this function was called via the review-server endpoint or
    # a direct script (both paths land here), so there's no separate
    # "don't forget to publish" step to remember anymore.
    from patterns.live_feed import publish_new_patterns
    publish_new_patterns(supabase)

    return log


def run():
    supabase = get_supabase_client()
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    log = run_synthesis_for_approved(supabase, client)
    print(f"{len(log)} approved patterns processed\n")
    for entry in log:
        print(f"=== {entry['place_label']}, {entry['city']} ===")
        if entry["status"] == "ok":
            print(f"  Headline: {entry['headline']}")
            print(f"  {entry['episode_count']} episodes written\n")
        elif entry["status"] == "insufficient":
            print(f"  INSUFFICIENT per Claude: {entry['detail'][:200]}")
            print("  (You approved this as a human — leaving existing headline/episodes untouched.)\n")
        elif entry["status"] == "skipped":
            print(f"  SKIPPED: {entry['detail']}\n")
        else:
            print(f"  FAILED: {entry['detail']} — leaving existing headline/episodes untouched\n")


if __name__ == "__main__":
    run()

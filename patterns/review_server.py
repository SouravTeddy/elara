"""Local-only review tool. Lists pending/needs_rereview patterns from
city_patterns and lets you approve or discard them. Never exposes the
Supabase service key to the browser — it stays server-side; the page talks
to this server's own small API instead.

Run with: .venv/bin/python3 -m patterns.review_server
Then open http://127.0.0.1:8777
"""
from __future__ import annotations
import os
import sys

from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
import uvicorn

from pydantic import BaseModel

import anthropic

from db.supabase_client import get_supabase_client
from patterns.match import (
    compute_match_key, group_duplicate_themes, find_cross_type_duplicate, find_live_pattern_duplicate,
    score_pattern_confidence, PATTERN_CONFIDENCE_MIN_INCIDENTS, PATTERN_CONFIDENCE_MIN_SOURCES, PATTERN_CONFIDENCE_MIN_MONTHS,
)
from patterns.run_synthesis import run_synthesis_for_approved
from patterns.collect import collect_for_place
from patterns.discover import load_city_neighborhoods
from patterns.live_viral import load_live_viral_items, find_live_duplicate
from patterns.news_overlap import find_overlapping_news_events

app = FastAPI()
supabase = get_supabase_client()
_claude_client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY", ""))


class MoveSnippetRequest(BaseModel):
    link: str
    new_place_label: str


class ExcludeSnippetRequest(BaseModel):
    link: str


@app.get("/api/patterns")
def list_patterns():
    if supabase is None:
        raise HTTPException(500, "No Supabase client configured")
    res = (
        supabase.table("city_patterns")
        .select("*")
        .in_("status", ["pending"])
        .order("created_at", desc=True)
        .execute()
    )
    rereview = (
        supabase.table("city_patterns")
        .select("*")
        .eq("needs_rereview", True)
        .execute()
    )
    return {"pending": res.data, "needs_rereview": rereview.data}


@app.get("/api/patterns/synthesized")
def list_synthesized_patterns():
    """Approved patterns Claude has already written a headline for —
    once approved, a pattern drops out of /api/patterns entirely (that
    endpoint only returns 'pending'/needs_rereview), so there was no way
    to see real synthesis output on this page at all short of querying
    Supabase directly. Read-only: this is a preview of what's ready to
    manually populate into the live app, not a review/action step."""
    if supabase is None:
        raise HTTPException(500, "No Supabase client configured")
    patterns = (
        supabase.table("city_patterns")
        .select("*")
        .eq("status", "approved")
        .not_.is_("headline", "null")
        .order("last_synthesized_at", desc=True)
        .execute()
        .data
    )
    insufficient = (
        supabase.table("city_patterns")
        .select("id,place_label,city,neighborhood,last_synthesized_at")
        .eq("status", "approved")
        .is_("headline", "null")
        .not_.is_("last_synthesized_at", "null")
        .order("last_synthesized_at", desc=True)
        .execute()
        .data
    )
    episodes_by_pattern = {}
    if patterns:
        ep_rows = (
            supabase.table("city_pattern_episodes")
            .select("*")
            .in_("pattern_id", [p["id"] for p in patterns])
            .order("occurred_at", desc=True)
            .execute()
            .data
        )
        for e in ep_rows:
            episodes_by_pattern.setdefault(e["pattern_id"], []).append(e)
    for p in patterns:
        p["episodes"] = episodes_by_pattern.get(p["id"], [])
    return {"synthesized": patterns, "insufficient": insufficient}


@app.post("/api/patterns/{pattern_id}/approve")
def approve(pattern_id: str):
    supabase.table("city_patterns").update({
        "status": "approved", "needs_rereview": False, "reviewed_at": "now()",
    }).eq("id", pattern_id).execute()
    return {"ok": True}


@app.post("/api/patterns/auto-approve")
def auto_approve_patterns():
    """Free — pure DB read + scoring + update, no Serper/Claude calls, so
    unlike run-seeder/run-synthesis this never needs a spend confirmation.
    Only ever approves; a pattern that doesn't qualify is left exactly as
    it was (status unchanged, still 'pending' for a human) — see
    patterns/match.py's score_pattern_confidence for the rule itself and
    why it's one-directional."""
    if supabase is None:
        raise HTTPException(500, "No Supabase client configured")
    pending = supabase.table("city_patterns").select("*").eq("status", "pending").execute().data
    approved, needs_review = [], []
    for p in pending:
        score = score_pattern_confidence(p)
        entry = {"place_label": p["place_label"], "id": p["id"], **score}
        if score["qualifies"]:
            supabase.table("city_patterns").update({
                "status": "approved", "needs_rereview": False, "reviewed_at": "now()",
                "reviewed_by": (
                    f"auto-approved: incidents>={PATTERN_CONFIDENCE_MIN_INCIDENTS}, "
                    f"sources>={PATTERN_CONFIDENCE_MIN_SOURCES}, months>={PATTERN_CONFIDENCE_MIN_MONTHS}"
                ),
            }).eq("id", p["id"]).execute()
            approved.append(entry)
        else:
            needs_review.append(entry)
    return {"approved": approved, "needs_review": needs_review}


@app.post("/api/patterns/{pattern_id}/discard")
def discard(pattern_id: str):
    supabase.table("city_patterns").update({
        "status": "discarded", "needs_rereview": False, "reviewed_at": "now()",
    }).eq("id", pattern_id).execute()
    return {"ok": True}


def _remove_snippet(pattern: dict, link: str) -> list[dict]:
    return [s for s in (pattern.get("raw_snippets") or []) if s.get("link") != link]


@app.post("/api/patterns/{pattern_id}/snippets/exclude")
def exclude_snippet(pattern_id: str, body: ExcludeSnippetRequest):
    """Reviewer decided this one snippet is just noise — drop it from
    this pattern entirely, don't move it anywhere."""
    pattern = supabase.table("city_patterns").select("*").eq("id", pattern_id).limit(1).execute().data
    if not pattern:
        raise HTTPException(404, "pattern not found")
    remaining = _remove_snippet(pattern[0], body.link)
    supabase.table("city_patterns").update({"raw_snippets": remaining}).eq("id", pattern_id).execute()
    return {"ok": True, "remaining": len(remaining)}


@app.post("/api/patterns/{pattern_id}/snippets/move")
def move_snippet(pattern_id: str, body: MoveSnippetRequest):
    """Reviewer decided this snippet actually belongs to a different (or
    brand-new) storyline — moves it there, creating the destination
    pattern as a new pending candidate if it doesn't already exist."""
    source = supabase.table("city_patterns").select("*").eq("id", pattern_id).limit(1).execute().data
    if not source:
        raise HTTPException(404, "pattern not found")
    source = source[0]
    moved_snippet = next((s for s in (source.get("raw_snippets") or []) if s.get("link") == body.link), None)
    if moved_snippet is None:
        raise HTTPException(404, "snippet not found on this pattern")

    remaining = _remove_snippet(source, body.link)
    supabase.table("city_patterns").update({"raw_snippets": remaining}).eq("id", pattern_id).execute()

    city = source["city"]
    match_key = compute_match_key(city, body.new_place_label)
    dest = supabase.table("city_patterns").select("*").eq("match_key", match_key).limit(1).execute().data
    if dest:
        dest = dest[0]
        dest_snippets = dest.get("raw_snippets") or []
        if not any(s.get("link") == body.link for s in dest_snippets):
            dest_snippets = dest_snippets + [moved_snippet]
        supabase.table("city_patterns").update({"raw_snippets": dest_snippets}).eq("id", dest["id"]).execute()
        return {"ok": True, "destination": "existing", "destination_id": dest["id"]}
    else:
        new_row = supabase.table("city_patterns").insert({
            "city": city,
            "neighborhood": source.get("neighborhood"),
            "place_label": body.new_place_label,
            "match_key": match_key,
            "status": "pending",
            "raw_snippets": [moved_snippet],
        }).execute()
        return {"ok": True, "destination": "new", "destination_id": new_row.data[0]["id"]}


@app.get("/api/discovery")
def list_discovery_themes():
    """'new' and 'picked' only — 'skipped'/'seeded' themes are done with,
    no need to keep re-fetching them on every page load."""
    if supabase is None:
        raise HTTPException(500, "No Supabase client configured")
    res = (
        supabase.table("city_discovery_themes")
        .select("*")
        .in_("status", ["new", "picked"])
        .order("created_at", desc=True)
        .execute()
    )
    themes = res.data
    live_viral = load_live_viral_items()
    patterns_batch = [t for t in themes if t["theme_type"] != "viral_moment"]
    viral_batch = [t for t in themes if t["theme_type"] == "viral_moment"]
    cities = {t["city"] for t in themes if t["theme_type"] != "viral_moment"}
    city_patterns_rows = []
    for city in cities:
        city_patterns_rows += supabase.table("city_patterns").select("*").eq("city", city).execute().data
    for t in themes:
        if t["theme_type"] == "viral_moment":
            neighborhood_name = _neighborhood_name(t["city"], t["neighborhood"]) if t.get("neighborhood") else None
            source_links = {s.get("link") for s in (t.get("source_results") or []) if s.get("link")}
            t["possible_duplicate"] = find_live_duplicate(t["theme_label"], neighborhood_name, source_links, live_viral)
        else:
            # Rule 6 (CONTENT_RULES.md): a later discovery run can reword a
            # theme enough that neither _find_existing_theme's exact match
            # nor its fuzzy fallback (which excludes 'seeded' rows) catches
            # that it's already a live city_patterns row — picking this
            # would create a second row for the same real story instead of
            # updating the live one's evidence.
            live_match = find_live_pattern_duplicate(t, city_patterns_rows)
            t["live_pattern_duplicate"] = live_match["place_label"] if live_match else None
        # Cross-type check (CONTENT_RULES.md #5): a story discovery
        # surfaced on both sides — once because it recurs, once because
        # a clip of it went viral — with nothing catching the overlap
        # before this. Checked against the OTHER type's current batch,
        # regardless of which type this theme is.
        other_batch = viral_batch if t["theme_type"] != "viral_moment" else patterns_batch
        cross = find_cross_type_duplicate(t, other_batch)
        t["cross_type_duplicate"] = cross["theme_label"] if cross else None
    return {"themes": themes}


@app.post("/api/discovery/{theme_id}/pick")
def pick_theme(theme_id: str):
    """Free — just marks interest. The actual (costed) search happens
    only when 'Run Seeder on Picked Themes' is clicked.

    Picking itself is the one manual decision in this flow (CONTENT_RULES.md
    rule 3) — but once a viral moment is picked, any regular-category
    city_events pin covering the same event is removed automatically, no
    separate confirmation, since a viral pin always wins for the same story.
    """
    theme = supabase.table("city_discovery_themes").select("*").eq("id", theme_id).limit(1).execute().data
    if not theme:
        raise HTTPException(404, "Theme not found")
    theme = theme[0]
    supabase.table("city_discovery_themes").update({"status": "picked", "updated_at": "now()"}).eq("id", theme_id).execute()

    removed_news_pins = []
    if theme["theme_type"] == "viral_moment":
        source_links = {s.get("link") for s in (theme.get("source_results") or []) if s.get("link")}
        overlaps = find_overlapping_news_events(supabase, theme["city"], theme.get("neighborhood"), theme["theme_label"], source_links)
        for row in overlaps:
            supabase.table("city_events").delete().eq("id", row["id"]).execute()
            removed_news_pins.append({"id": row["id"], "headline": row.get("headline")})

    return {"ok": True, "removed_news_pins": removed_news_pins}


@app.post("/api/discovery/{theme_id}/skip")
def skip_theme(theme_id: str):
    supabase.table("city_discovery_themes").update({"status": "skipped", "updated_at": "now()"}).eq("id", theme_id).execute()
    return {"ok": True}


_neighborhood_name_cache: dict[str, dict[str, str]] = {}


def _neighborhood_name(city_id: str, neighborhood_id: str) -> str | None:
    if city_id not in _neighborhood_name_cache:
        try:
            nbs = load_city_neighborhoods(city_id)
        except FileNotFoundError:
            nbs = []
        _neighborhood_name_cache[city_id] = {nb["neighborhood_id"]: nb["neighborhood_name"] for nb in nbs}
    return _neighborhood_name_cache[city_id].get(neighborhood_id)


@app.post("/api/discovery/run-seeder")
def run_seeder_on_picked():
    """The real Claude+Serper-token-cost step for discovery themes — runs
    the exact same collect_for_place() confirmation search the hand-picked
    PLACES list already uses, just driven by a picked theme's label
    instead. Only runs when you click it, same convention as
    /api/run-synthesis.

    A theme discovered at the NEIGHBORHOOD level only carries the
    neighborhood as a separate column (theme["neighborhood"]) — the
    theme_label itself is just the topic ("High rental and property
    costs"), with no place name in it at all. Passing that label straight
    into collect_for_place() as-is would search for "High rental and
    property costs problem" city-wide, silently losing the neighborhood
    specificity that made the theme worth discovering in the first place
    (caught before ever actually running it: a city-level discovery entry
    needs no fix here, but a neighborhood one does). Folding the
    neighborhood name into the search label — and passing the real
    neighborhood id through instead of a hardcoded None — fixes both the
    search scope and the resulting city_patterns row's own metadata.

    Hard blocker (CONTENT_RULES.md): viral-moment themes must never reach
    this — they have no seeder step by design, and running the confirm
    search + Claude gloss against a one-off viral headline is pure wasted
    spend. Scoped at the query itself (theme_type filter below) *and*
    re-checked inside the loop — if that filter is ever changed or
    bypassed, this fails loudly instead of silently burning tokens.

    Within-batch duplicate merge (CONTENT_RULES.md): two picked themes in
    the same neighborhood that are really the same underlying issue,
    reworded (patterns.match.group_duplicate_themes), get seeded once
    under the better-evidenced theme's label, with both themes' discovery-
    stage source_results combined and fed into collect_for_place — so
    Claude's gloss sees the combined evidence instead of each theme's
    evidence being seeded (and reviewed) as if it were a separate pattern.
    """
    if supabase is None:
        raise HTTPException(500, "No Supabase client configured")
    picked = (
        supabase.table("city_discovery_themes")
        .select("*")
        .eq("status", "picked")
        .eq("theme_type", "recurring_pattern")
        .order("created_at")
        .execute()
        .data
    )
    api_key = os.environ["SERPER_API_KEY"]
    log = []
    for group in group_duplicate_themes(picked):
        for t in group:
            if t["theme_type"] != "recurring_pattern":
                raise RuntimeError(
                    f"Hard blocker tripped: non-pattern theme {t['id']} ({t['theme_type']}) "
                    "reached run_seeder_on_picked — this must never happen."
                )

        primary, *others = sorted(
            group,
            key=lambda t: (-len(t.get("source_results") or []), t["created_at"]),
        )

        neighborhood_id = primary.get("neighborhood")
        neighborhood_name = _neighborhood_name(primary["city"], neighborhood_id) if neighborhood_id else None
        search_label = f"{primary['theme_label']}, {neighborhood_name}" if neighborhood_name else primary["theme_label"]

        seen_links = {s.get("link") for s in (primary.get("source_results") or [])}
        combined_extra = list(primary.get("source_results") or [])
        for other in others:
            for s in (other.get("source_results") or []):
                if s.get("link") and s["link"] not in seen_links:
                    combined_extra.append(s)
                    seen_links.add(s["link"])

        # One group's failure (a Serper/Claude timeout, confirmed to
        # actually happen at real batch scale — 93 picks, one
        # httpcore.ReadTimeout killed the whole request and left 54
        # already-picked themes permanently stuck at status='picked' with
        # the other ~39 groups silently never attempted) must not abort
        # every group after it. Each group gets its own try/except so a
        # transient failure costs one group, not the whole batch — logged
        # as a failed entry (never silently dropped) and left at
        # status='picked' so it's picked up again on the next seeder run,
        # same recovery path as simply re-clicking the button.
        try:
            entry = collect_for_place(
                supabase, _claude_client, api_key, primary["city"], neighborhood_id, search_label,
                extra_source_results=combined_extra,
            )
        except Exception as e:
            log.append({
                "place_label": search_label, "city": primary["city"],
                "action": "failed", "error": f"{type(e).__name__}: {e}",
            })
            continue
        if others:
            entry["merged_with"] = [o["theme_label"] for o in others]

        for t in group:
            supabase.table("city_discovery_themes").update({
                "status": "seeded", "seeded_pattern_id": entry["pattern_id"], "updated_at": "now()",
            }).eq("id", t["id"]).execute()
        log.append(entry)
    return {"log": log}


@app.post("/api/run-synthesis")
def run_synthesis_endpoint():
    """Triggered by the 'Run Synthesis' button — processes every currently
    approved pattern in one batch. This is the real Claude-token-cost step;
    it only runs when you click it, never automatically."""
    log = run_synthesis_for_approved(supabase, _claude_client)
    return {"log": log}


@app.get("/", response_class=HTMLResponse)
def index():
    return """
<!doctype html><html><head><meta charset="utf-8">
<title>Pattern Review</title>
<style>
  body { font-family: -apple-system, sans-serif; background: #ece3d6; color: #4a3222; padding: 24px; max-width: 760px; margin: 0 auto; }
  h1 { color: #5c3a20; font-size: 20px; }
  .card { background: #fffdf8; border: 1.5px solid #c9b8a3; border-radius: 10px; padding: 16px 18px; margin-bottom: 14px; }
  .card.rereview { border-color: #a34a1f; }
  .place { font-weight: 600; font-size: 15px; color: #5c3a20; }
  .meta { font-family: monospace; font-size: 11px; color: #8a6a4e; margin: 2px 0 10px; }
  .snippet { font-size: 12.5px; color: #4a3222; border-left: 2px solid #ece3d6; padding: 6px 0 6px 10px; margin-bottom: 6px; }
  .snippet-head { display: flex; align-items: baseline; gap: 8px; margin-bottom: 2px; }
  .snippet-date { font-family: monospace; font-weight: 700; font-size: 11.5px; color: #1c5a3d; flex: none; }
  .snippet-date.unknown { color: #a3a39a; font-weight: 400; font-style: italic; }
  .snippet-domain { color: #5c3a20; }
  .snippet-title { font-weight: 600; }
  .snippet-text { color: #6b5540; }
  .gloss-tag {
    font-family: monospace; font-size: 9px; text-transform: uppercase; padding: 1px 5px; border-radius: 3px;
    background: #ece3d6; color: #8a6a4e; flex: none;
  }
  .gloss-tag.opinion { background: #fdeee5; color: #a34a1f; }
  .snippet-actions { margin-top: 4px; display: flex; gap: 6px; align-items: center; }
  .snippet-actions button { font-size: 10px; padding: 3px 8px; margin: 0; }
  .snippet-actions input { font-size: 10px; padding: 3px 6px; border: 1px solid #c9b8a3; border-radius: 3px; width: 140px; }
  .snippets { max-height: 320px; overflow-y: auto; margin-bottom: 12px; }
  button { font-family: monospace; font-size: 12px; padding: 7px 14px; border-radius: 4px; cursor: pointer; margin-right: 8px; border: 1.5px solid #c9b8a3; background: #fffdf8; color: #4a3222; }
  .approve { background: #e6f2ea; border: 1.5px solid #1c5a3d; color: #1c5a3d; }
  .discard { background: #fdeee5; border: 1.5px solid #a34a1f; color: #a34a1f; }
  .exclude-btn { background: #fdeee5; border-color: #c9b8a3; color: #a34a1f; }
  .move-btn { background: #ece3d6; border-color: #c9b8a3; color: #5c3a20; }
  .rereview-tag { font-family: monospace; font-size: 10px; color: #a34a1f; text-transform: uppercase; }
  .empty { color: #8a6a4e; font-style: italic; }
  .legend { font-size: 11px; color: #8a6a4e; margin-bottom: 16px; line-height: 1.6; }
  .synth-section { margin-top: 24px; padding-top: 16px; border-top: 2px solid #c9b8a3; }
  .synth-btn { background: #5c3a20; border-color: #5c3a20; color: #fffdf8; font-size: 13px; padding: 10px 18px; }
  .synth-btn:disabled { opacity: 0.5; cursor: wait; }
  .synth-log { margin-top: 12px; font-size: 12px; }
  .synth-log .entry { padding: 6px 0; border-bottom: 1px dashed #ece3d6; }
  .synth-log .ok { color: #1c5a3d; }
  .synth-log .insufficient, .synth-log .failed { color: #a34a1f; }
  .howto {
    background: #fffdf8; border: 1.5px solid #c9b8a3; border-radius: 8px; padding: 12px 16px;
    margin-bottom: 20px; font-size: 12px; line-height: 1.7;
  }
  .howto .step { margin-bottom: 4px; }
  .howto code {
    background: #ece3d6; padding: 2px 6px; border-radius: 3px; font-family: monospace; font-size: 11.5px;
  }
  .discovery-section { margin-bottom: 28px; padding-bottom: 20px; border-bottom: 2px solid #c9b8a3; }
  .tabbar { display: flex; gap: 6px; margin-bottom: 18px; border-bottom: 2px solid #c9b8a3; }
  .tab-btn {
    font-family: 'IBM Plex Mono', monospace; font-size: 13px; font-weight: 600; color: #8a6a4e;
    background: none; border: none; border-bottom: 3px solid transparent; padding: 8px 14px; margin-bottom: -2px;
    cursor: pointer;
  }
  .tab-btn.active { color: #5c3a20; border-bottom-color: #5c3a20; }
  .tab-btn:hover { color: #5c3a20; }
  .theme-card { background: #fffdf8; border: 1.5px solid #c9b8a3; border-radius: 10px; padding: 14px 16px; margin-bottom: 10px; }
  .theme-card.picked { border-color: #1c5a3d; }
  .theme-city { font-family: monospace; font-size: 10px; text-transform: uppercase; color: #8a6a4e; letter-spacing: 0.05em; }
  .type-tag { display: inline-block; font-size: 9px; padding: 1px 6px; border-radius: 3px; margin-left: 6px; text-transform: none; letter-spacing: 0; }
  .type-tag.viral { background: #fdece7; color: #a3341f; }
  .type-tag.flavor { background: #ece3d6; color: #5c3a20; }
  .type-tag.pattern { background: #e6f2ea; color: #1c5a3d; }
  .theme-label { font-weight: 600; font-size: 14.5px; color: #5c3a20; margin: 2px 0 6px; }
  .theme-summary { font-size: 12.5px; color: #4a3222; line-height: 1.5; margin-bottom: 8px; }
  .source-count { font-family: monospace; font-weight: 700; font-size: 13px; color: #5c3a20; margin: 4px 0 8px; }
  .theme-sources { margin-bottom: 10px; }
  .source-row { display: flex; justify-content: space-between; align-items: baseline; gap: 10px; font-size: 11px; padding: 3px 0; border-bottom: 1px dashed #ece3d6; }
  .source-row a { color: #8a6a4e; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .source-when { font-family: monospace; color: #a3a39a; flex: none; }
  .theme-sources a { color: #8a6a4e; }
  .picked-tag { font-family: monospace; font-size: 10px; color: #1c5a3d; text-transform: uppercase; margin-left: 8px; }
  .dupe-flag { font-size: 11px; font-weight: 700; color: #9a3b12; background: #fbe8d9; border: 1px solid #e8b88a; border-radius: 4px; padding: 4px 7px; margin: 6px 0; }
  .dupe-flag.cross-type { color: #7a2d8a; background: #f1e3f7; border-color: #cda3dd; }
  .dupe-flag.live-pattern { color: #1c5a3d; background: #e6f2ea; border-color: #a9d4bb; }
  .pick-btn { background: #e6f2ea; border: 1.5px solid #1c5a3d; color: #1c5a3d; }
  .skip-btn { background: #fdeee5; border-color: #c9b8a3; color: #a34a1f; }
</style></head>
<body>
<h1>Pattern review</h1>

<div class="tabbar">
  <button class="tab-btn active" id="tabBtnStory" onclick="switchTab('story')">📖 Story News</button>
  <button class="tab-btn" id="tabBtnViral" onclick="switchTab('viral')">🔥 Viral Posts</button>
  <button class="tab-btn" id="tabBtnSynth" onclick="switchTab('synth')">✅ Synthesized</button>
</div>

<div id="tabStory" class="tab-panel">
  <div class="discovery-section">
    <h1 style="font-size:16px;">Discovery &mdash; what's being talked about</h1>
    <div class="howto">
      <div class="step"><b>To find new candidate themes</b> (run weekly, not daily):</div>
      <div class="step">1. Open a terminal, go to <code>/Users/souravbiswas/Downloads/elara</code></div>
      <div class="step">2. Run: <code>.venv/bin/python3 -m patterns.discover patterns [city_id]</code></div>
      <div class="step">3. Come back and reload this page</div>
      <div class="step">4. Pick the themes worth looking into (free, no cost), skip the rest</div>
      <div class="step">5. Click "Run Seeder on Picked Themes" below &mdash; this is the step that spends Serper+Claude tokens, only runs what you picked</div>
    </div>
    <div id="patternDiscoveryList" class="empty">Loading...</div>
    <button class="synth-btn" id="seederBtn" onclick="runSeeder()">Run Seeder on Picked Themes (spends tokens)</button>
    <div class="synth-log" id="seederLog"></div>
  </div>
  <div class="legend">
    <span class="gloss-tag incident">incident</span> a dated occurrence — real evidence &nbsp;
    <span class="gloss-tag">background</span> describes the place, not an event &nbsp;
    <span class="gloss-tag future">future</span> a planned project, not something that recurred &nbsp;
    <span class="gloss-tag">opinion</span> a community reaction, not confirmed fact &nbsp;
    <span class="gloss-tag unrelated">unrelated</span> probably noise<br>
    These are Claude's read of what each snippet <i>is</i>, not a verdict on the story — you decide that.
    Use Exclude to drop a snippet as noise, or Move to send it to a different/new storyline.
  </div>
  <div class="synth-section">
    <button class="synth-btn" id="autoApproveBtn" onclick="runAutoApprove()">Auto-Approve High-Confidence Patterns (free — no tokens spent)</button>
    <div class="synth-log" id="autoApproveLog"></div>
  </div>
  <div id="list" class="empty">Loading...</div>
  <div class="synth-section">
    <button class="synth-btn" id="synthBtn" onclick="runSynthesis()">Run Synthesis (approved patterns only — spends Claude tokens)</button>
    <div class="synth-log" id="synthLog"></div>
  </div>
</div>

<div id="tabViral" class="tab-panel" hidden>
  <div class="discovery-section">
    <h1 style="font-size:16px;">Viral moments &mdash; what's going viral right now</h1>
    <div class="howto">
      <div class="step"><b>To find new viral candidates</b> (run 2x/week, not daily):</div>
      <div class="step">1. Open a terminal, go to <code>/Users/souravbiswas/Downloads/elara</code></div>
      <div class="step">2. Run: <code>.venv/bin/python3 -m patterns.discover viral [city_id]</code></div>
      <div class="step">3. Come back and reload this page</div>
      <div class="step">4. Pick what's worth featuring (free, no cost), skip the rest</div>
      <div class="step">5. No seeder/synthesis for viral &mdash; a picked theme gets populated into the app by hand (see CONTENT_RULES.md). Picked items older than 7 days auto-remove themselves.</div>
    </div>
    <div id="viralDiscoveryList" class="empty">Loading...</div>
  </div>
</div>

<div id="tabSynth" class="tab-panel" hidden>
  <div class="discovery-section">
    <h1 style="font-size:16px;">Synthesized &mdash; headline/episodes already written</h1>
    <div class="howto">
      <div class="step">Read-only preview, not a review step &mdash; these already passed Approve (human or auto-approve rule) and Synthesis.</div>
      <div class="step">This is what's ready to manually populate into prototype/index.html's PATTERN_DATA &mdash; nothing here is live on the map until that copy step happens.</div>
    </div>
  </div>
  <div id="synthesizedList" class="empty">Loading...</div>
</div>

<script>
function escAttr(s) { return (s||'').replace(/'/g, "&#39;").replace(/"/g, "&quot;"); }

function switchTab(name) {
  document.getElementById('tabStory').hidden = name !== 'story';
  document.getElementById('tabViral').hidden = name !== 'viral';
  document.getElementById('tabSynth').hidden = name !== 'synth';
  document.getElementById('tabBtnStory').classList.toggle('active', name === 'story');
  document.getElementById('tabBtnViral').classList.toggle('active', name === 'viral');
  document.getElementById('tabBtnSynth').classList.toggle('active', name === 'synth');
  try { localStorage.setItem('patternReviewTab', name); } catch {}
  if (name === 'synth') loadSynthesized();
}
(function restoreTab() {
  let saved = 'story';
  try { saved = localStorage.getItem('patternReviewTab') || 'story'; } catch {}
  if (saved !== 'story') switchTab(saved);
})();

async function loadSynthesized() {
  const el = document.getElementById('synthesizedList');
  el.innerHTML = 'Loading...';
  const res = await fetch('/api/patterns/synthesized');
  const data = await res.json();
  if (data.synthesized.length === 0 && data.insufficient.length === 0) {
    el.innerHTML = '<p class="empty">Nothing synthesized yet &mdash; run Synthesis on approved patterns.</p>';
    return;
  }
  const cards = data.synthesized.map(p => {
    const badge = p.tone === 'serious' ? '⚠️ Documented Concern' : '🌶️ Spicy';
    const episodesHtml = (p.episodes || []).map(e => `
      <div class="source-row">
        <span>${e.occurred_at || 'undated'} &mdash; ${e.headline}${e.is_opinion ? ' <i>(opinion)</i>' : ''}</span>
        <a href="${e.source_url || '#'}" target="_blank">${e.source_name}</a>
      </div>`).join('');
    return `
    <div class="theme-card">
      <div class="theme-city">${p.city}${p.neighborhood ? ' &middot; ' + p.neighborhood : ''} &middot; ${badge} &middot; ${p.category_hint || ''}</div>
      <div class="theme-label">${p.headline}</div>
      <div class="theme-summary">${p.frame}</div>
      <div class="source-count">${(p.episodes||[]).length} episode${(p.episodes||[]).length===1?'':'s'}</div>
      <div class="theme-sources">${episodesHtml}</div>
    </div>`;
  }).join('');
  const insufficientHtml = data.insufficient.length > 0 ? `
    <h2 style="font-size:13px; color:#5c3a20; margin:22px 0 6px;">Insufficient per Claude (approved, but no coherent pattern — needs a human decision: discard, or move snippets elsewhere)</h2>
    ${data.insufficient.map(p => `<div class="theme-card"><div class="theme-city">${p.city}${p.neighborhood ? ' &middot; ' + p.neighborhood : ''}</div><div class="theme-label">${p.place_label}</div></div>`).join('')}
  ` : '';
  el.innerHTML = cards + insufficientHtml;
}

function renderThemeCard(t) {
  const place = t.neighborhood ? `${t.neighborhood.replace(/_/g,' ')}, ${t.city}` : t.city;
  const typeTag = t.theme_type === 'viral_moment' ? '<span class="type-tag viral">viral moment</span>'
    : t.theme_type === 'local_flavor' ? '<span class="type-tag flavor">local flavor</span>'
    : '<span class="type-tag pattern">recurring pattern</span>';
  const sourceList = t.source_results || [];
  // Scan-first, not read-first: title/theme, how many independent
  // sources (the actual pick-confidence signal — see the discussion
  // this replaced "read the paragraph" with), and each one's real link
  // + date, nothing else. theme_summary is still stored (synthesis
  // still needs it) but deliberately not rendered here.
  const sourceRows = sourceList.map(s => {
    const when = typeof s.age_days === 'number' ? `${s.age_days}d ago` : (s.date || 'date unknown');
    return `<div class="source-row"><a href="${s.link}" target="_blank">${s.domain}</a><span class="source-when">${when}</span></div>`;
  }).join('');
  const dupeFlag = t.possible_duplicate
    ? `<div class="dupe-flag">⚠ Possible duplicate of live pin: "${t.possible_duplicate}"</div>`
    : '';
  const crossTypeFlag = t.cross_type_duplicate
    ? `<div class="dupe-flag cross-type">⚠ Also surfaced as ${t.theme_type === 'viral_moment' ? 'a recurring pattern' : 'a viral moment'}: "${t.cross_type_duplicate}"</div>`
    : '';
  const liveFlag = t.live_pattern_duplicate
    ? `<div class="dupe-flag live-pattern">⚠ Looks like new evidence for the live pattern: "${t.live_pattern_duplicate}" — re-seed that one instead of picking this as new</div>`
    : '';
  return `
  <div class="theme-card ${t.status === 'picked' ? 'picked' : ''}">
    <div class="theme-city">${place} ${typeTag}</div>
    <div class="theme-label">${t.theme_label}${t.status === 'picked' ? '<span class="picked-tag">Picked</span>' : ''}</div>
    ${dupeFlag}
    ${crossTypeFlag}
    ${liveFlag}
    <div class="source-count">${sourceList.length} source${sourceList.length === 1 ? '' : 's'}</div>
    <div class="theme-sources">${sourceRows}</div>
    ${t.status === 'picked'
      ? `<button class="skip-btn" onclick="skipTheme('${t.id}')">Unpick</button>`
      : `<button class="pick-btn" onclick="pickTheme('${t.id}')">Pick</button><button class="skip-btn" onclick="skipTheme('${t.id}')">Skip</button>`}
  </div>
`;
}

async function loadDiscovery() {
  const res = await fetch('/api/discovery');
  const data = await res.json();
  const patternEl = document.getElementById('patternDiscoveryList');
  const viralEl = document.getElementById('viralDiscoveryList');
  const patternThemes = data.themes.filter(t => t.theme_type !== 'viral_moment');
  const viralThemes = data.themes.filter(t => t.theme_type === 'viral_moment');
  patternEl.innerHTML = patternThemes.length === 0
    ? '<p class="empty">No recurring-pattern themes yet &mdash; run patterns.discover.</p>'
    : patternThemes.map(renderThemeCard).join('');
  viralEl.innerHTML = viralThemes.length === 0
    ? '<p class="empty">No viral-moment themes yet &mdash; run patterns.discover viral.</p>'
    : viralThemes.map(renderThemeCard).join('');
}
async function pickTheme(id) {
  const res = await fetch(`/api/discovery/${id}/pick`, { method: 'POST' });
  const data = await res.json();
  if (data.removed_news_pins && data.removed_news_pins.length > 0) {
    const names = data.removed_news_pins.map(p => `"${p.headline}"`).join(', ');
    alert(`Picked. Removed ${data.removed_news_pins.length} live news pin(s) covering the same event: ${names}`);
  }
  loadDiscovery();
}
async function skipTheme(id) { await fetch(`/api/discovery/${id}/skip`, { method: 'POST' }); loadDiscovery(); }
async function runSeeder() {
  const btn = document.getElementById('seederBtn');
  const logEl = document.getElementById('seederLog');
  btn.disabled = true; btn.textContent = 'Running...';
  logEl.innerHTML = '';
  try {
    const res = await fetch('/api/discovery/run-seeder', { method: 'POST' });
    const data = await res.json();
    if (data.log.length === 0) {
      logEl.innerHTML = '<div class="entry">No picked themes to seed.</div>';
    } else {
      logEl.innerHTML = data.log.map(e => e.action === 'failed'
        ? `<div class="entry failed">${e.place_label}, ${e.city}: FAILED &mdash; ${e.error} (still picked, will retry next run)</div>`
        : `<div class="entry ok">${e.place_label}, ${e.city}: ${e.snippet_count} snippets collected &mdash; ${e.action}</div>`
      ).join('');
    }
  } catch (err) {
    logEl.innerHTML = `<div class="entry failed">Request failed: ${err}</div>`;
  }
  btn.disabled = false; btn.textContent = 'Run Seeder on Picked Themes (spends tokens)';
  loadDiscovery();
  load();
}

function formatSnippetDate(s) {
  if (s.parsed_date) {
    const d = new Date(s.parsed_date + 'T00:00:00Z');
    return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
  }
  return null;
}

async function load() {
  const res = await fetch('/api/patterns');
  const data = await res.json();
  const all = [...data.needs_rereview.map(p => ({...p, _rereview: true})), ...data.pending];
  const list = document.getElementById('list');
  if (all.length === 0) { list.innerHTML = '<p class="empty">Nothing to review.</p>'; return; }
  list.innerHTML = all.map(p => {
    // What decides keep/discard here is the source and the date, not
    // Claude's gloss category — "unrelated" is the one tag worth hiding
    // outright (never useful to review), everything else shows, newest
    // first, undated snippets pushed to the bottom since they can't be
    // placed on the timeline at all.
    const visible = (p.raw_snippets || []).filter(s => (s.gloss?.tag) !== 'unrelated');
    const hiddenCount = (p.raw_snippets || []).length - visible.length;
    const sorted = [...visible].sort((a, b) => {
      if (!a.parsed_date && !b.parsed_date) return 0;
      if (!a.parsed_date) return 1;
      if (!b.parsed_date) return -1;
      return b.parsed_date.localeCompare(a.parsed_date);
    });
    return `
    <div class="card ${p._rereview ? 'rereview' : ''}">
      ${p._rereview ? '<div class="rereview-tag">Previously discarded — new evidence found</div>' : ''}
      <div class="place">${p.place_label} &middot; ${p.city}</div>
      <div class="meta">${sorted.length} snippets${hiddenCount > 0 ? ` &middot; ${hiddenCount} unrelated hidden` : ''}</div>
      <div class="snippets">${sorted.map(s => {
        const isOpinion = s.gloss?.tag === 'opinion';
        const dateLabel = formatSnippetDate(s);
        return `<div class="snippet">
          <div class="snippet-head">
            <span class="snippet-date ${dateLabel ? '' : 'unknown'}">${dateLabel || 'date unknown'}</span>
            <b class="snippet-domain">${s.domain}</b>
            ${isOpinion ? '<span class="gloss-tag opinion">opinion</span>' : ''}
          </div>
          <div class="snippet-title">${s.title}</div>
          <div class="snippet-text">${s.snippet||''}</div>
          <div class="snippet-actions">
            <button class="exclude-btn" onclick="excludeSnippet('${p.id}', '${escAttr(s.link)}')">Exclude</button>
            <input type="text" placeholder="move to place..." id="move-${p.id}-${escAttr(s.link).replace(/[^a-zA-Z0-9]/g,'')}">
            <button class="move-btn" onclick="moveSnippet('${p.id}', '${escAttr(s.link)}', this.previousElementSibling.value)">Move</button>
          </div>
        </div>`;
      }).join('')}</div>
      <button class="approve" onclick="act('${p.id}','approve')">Approve</button>
      <button class="discard" onclick="act('${p.id}','discard')">Discard</button>
    </div>
  `;
  }).join('');
}
async function act(id, action) {
  await fetch(`/api/patterns/${id}/${action}`, { method: 'POST' });
  load();
}
async function excludeSnippet(patternId, link) {
  await fetch(`/api/patterns/${patternId}/snippets/exclude`, {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ link }),
  });
  load();
}
async function moveSnippet(patternId, link, newPlaceLabel) {
  if (!newPlaceLabel) { alert('Type a place name to move this snippet to.'); return; }
  await fetch(`/api/patterns/${patternId}/snippets/move`, {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ link, new_place_label: newPlaceLabel }),
  });
  load();
}
async function runSynthesis() {
  const btn = document.getElementById('synthBtn');
  const logEl = document.getElementById('synthLog');
  btn.disabled = true; btn.textContent = 'Running...';
  logEl.innerHTML = '';
  try {
    const res = await fetch('/api/run-synthesis', { method: 'POST' });
    const data = await res.json();
    if (data.log.length === 0) {
      logEl.innerHTML = '<div class="entry">No approved patterns to synthesize.</div>';
    } else {
      logEl.innerHTML = data.log.map(e => {
        if (e.status === 'ok') return `<div class="entry ok">${e.place_label}, ${e.city}: "${e.headline}" — ${e.episode_count} episodes written</div>`;
        if (e.status === 'insufficient') return `<div class="entry insufficient">${e.place_label}, ${e.city}: insufficient — ${e.detail}</div>`;
        if (e.status === 'skipped') return `<div class="entry">${e.place_label}, ${e.city}: skipped — ${e.detail}</div>`;
        return `<div class="entry failed">${e.place_label}, ${e.city}: failed — ${e.detail}</div>`;
      }).join('');
    }
  } catch (err) {
    logEl.innerHTML = `<div class="entry failed">Request failed: ${err}</div>`;
  }
  btn.disabled = false; btn.textContent = 'Run Synthesis (approved patterns only — spends Claude tokens)';
  load();
}
async function runAutoApprove() {
  const btn = document.getElementById('autoApproveBtn');
  const logEl = document.getElementById('autoApproveLog');
  btn.disabled = true; btn.textContent = 'Running...';
  logEl.innerHTML = '';
  try {
    const res = await fetch('/api/patterns/auto-approve', { method: 'POST' });
    const data = await res.json();
    logEl.innerHTML = `
      <div class="entry ok">Auto-approved ${data.approved.length} pattern(s)</div>
      ${data.approved.map(e => `<div class="entry ok">&check; ${e.place_label} (incidents=${e.incident_count}, sources=${e.distinct_sources}, months=${e.distinct_months})</div>`).join('')}
      ${data.needs_review.length > 0 ? `<div class="entry">Left ${data.needs_review.length} for manual review:</div>` : ''}
      ${data.needs_review.map(e => `<div class="entry">&mdash; ${e.place_label} (incidents=${e.incident_count}, sources=${e.distinct_sources}, months=${e.distinct_months})</div>`).join('')}
    `;
  } catch (err) {
    logEl.innerHTML = `<div class="entry failed">Request failed: ${err}</div>`;
  }
  btn.disabled = false; btn.textContent = 'Auto-Approve High-Confidence Patterns (free — no tokens spent)';
  load();
}
loadDiscovery();
load();
</script>
</body></html>
"""


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8777)

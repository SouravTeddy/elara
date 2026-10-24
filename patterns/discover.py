"""Discovery stage, upstream of collect.py. collect.py assumes a human
already named a specific place worth tracking (e.g. "Agara Lake") and only
ever confirms/builds a timeline for it — it has no way to find out what's
actually worth tracking in the first place. This is that missing step: a
few broad searches per city (not restricted to any one platform — a broad
enough query already surfaces news, forums, Reddit, YouTube, blogs, same
mix a generic Google search naturally returns), clustered by Claude into a
handful of named candidate themes for a human to sort through.

Claude's ONLY job here is grouping and naming what it's given — same
guardrail as gloss.py's per-snippet classification: it never judges
whether a theme is a "real" recurring pattern. That judgment is the
reviewer's, made by picking or skipping a theme in review_server.py.
Picking a theme is what (via "Run Seeder on Picked Themes") turns it into
an actual city_patterns row, through the exact same collect_for_place()
confirmation step the hand-picked PLACES list already uses.

Run with: .venv/bin/python3 -m patterns.discover
"""
from __future__ import annotations
import json
import os
import sys
from datetime import datetime, timezone

from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))

import anthropic

from patterns.search import run_queries
from patterns.match import compute_match_key
from crawler.search import parse_result_date
from db.supabase_client import get_supabase_client

# Canonical city ids match CITY_ID_FOR_NAME in prototype/index.html.
CITIES = [
    {"id": "bangalore", "name": "Bangalore"},
    {"id": "mumbai", "name": "Mumbai"},
    {"id": "delhi", "name": "Delhi"},
    {"id": "chennai", "name": "Chennai"},
    {"id": "hyderabad", "name": "Hyderabad"},
    {"id": "pune", "name": "Pune"},
    {"id": "kolkata", "name": "Kolkata"},
]

# Deliberately few and broad — this step is meant to stay cheap (a handful
# of queries x 7 cities, once a week) and a broad query already surfaces a
# real mix of source types on its own (verified against a real example: one
# broad search pulled in news sites, YouTube, Meetup listings, and a
# cultural-forum blog without ever restricting to a specific platform).
# The one site:-restricted query is kept narrow (just Reddit) as a single
# deliberate nudge toward community discussion, not a whole separate
# per-platform query fan-out.
DISCOVERY_QUERY_TEMPLATES = [
    "{city} local issues people are talking about",
    "{city} residents complain about",
    "site:reddit.com {city}",
]

# Neighborhood-level, not city-level — "what's hot about HSR Layout" is a
# different question than "what's Bangalore talking about", and verified
# live that a plain "{place} viral"-style query already surfaces real
# Instagram Reel and Facebook post links directly in organic results, no
# site:instagram.com/site:facebook.com targeting needed. The one
# site:-restricted queries are a deliberate nudge toward Reddit/X
# specifically, not a full per-platform fan-out.
#
# The last two templates don't say "viral" at all, on purpose — searching
# only for the literal word biases results toward content that LABELS
# itself viral (trivially gamed by any shop tagging a promo video
# #viral #reels), not content that's actually spreading. Multiple
# independent sources converging on the same specific thing is itself
# real evidence of buzz, with or without anyone using the word — see
# _VIRAL_SYSTEM_PROMPT.
VIRAL_QUERY_TEMPLATES = [
    "{place} viral video",
    "{place} viral",
    "{place} goes viral",
    "{place} internet reacts",
    "site:reddit.com {place}",
    "site:x.com {place}",
    "{place} news",
    "{place} today",
]

# Starting scope: one neighborhood, as agreed — same reasoning as the
# original hand-picked PLACES list in collect.py (review workload needs
# testing at small scale before expanding to all 396 neighborhoods).
VIRAL_PILOT_NEIGHBORHOODS = [
    {"city_id": "bangalore", "city_name": "Bangalore", "neighborhood_id": "hsr_layout", "neighborhood_name": "HSR Layout"},
]

# A real test run against "viral tea stall in bangalore" turned up results
# from 2020, 4 years ago, 1 year ago, alongside genuinely current ones —
# a plain "viral" query pulls in old evergreen "best of" content just as
# readily as something actually trending right now. Viral-moment discovery
# is explicitly about current buzz, so unlike the rest of this pipeline
# (which lets an unparseable date through rather than guess — see
# collect.py), a result with NO confirmed recent date is excluded here,
# not let through. Deliberately stricter in this one spot, not a general
# policy change.
#
# Tied directly to the run cadence (2x/week, ~every 3-4 days), not picked
# independently — the window only needs to cover the gap since the last
# run. The first real run used 45 days and surfaced a 3-week-old incident
# as if it were current, exactly the "old news" this constant exists to
# prevent — it was disconnected from the actual cadence, not just loose.
VIRAL_MAX_AGE_DAYS = 4

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_city_neighborhoods(city_id: str) -> list[dict]:
    """Full neighborhood list for one city from city/seed/<city_id>.json
    (the same real, city-scaled gazetteer the app itself uses — see
    db/migrations' neighbor expansion), in the shape run_viral expects."""
    with open(os.path.join(_PROJECT_ROOT, "city", "seed", f"{city_id}.json")) as f:
        data = json.load(f)
    return [
        {"city_id": city_id, "city_name": data["name"], "neighborhood_id": nb["id"], "neighborhood_name": nb["name"]}
        for nb in data["neighborhoods"]
    ]


_MAX_THEMES = 8

_SYSTEM_PROMPT = """You're helping a human scan what's currently being discussed about an Indian city, from a batch of raw search results (news articles, forum posts, social threads, blogs — whatever a broad web search returned).

Group these results into a SHORT list of distinct themes — what topics/issues keep coming up. For each theme, write a short label (3-6 words, like a section heading) and a one-paragraph summary a human can read in a few seconds to decide if it's worth looking into further.

Hard rules:
- Group and name only. Never judge whether a theme is a "real" recurring pattern worth tracking — that decision belongs to the human reading your output, not you.
- At most {max_themes} themes. Merge anything that's really the same topic rather than listing near-duplicates.
- Every theme must cite which given results it's based on, by their exact index number(s) — never invent a source that wasn't given to you.
- Skip a result entirely if it doesn't meaningfully fit any theme — don't force it in just to use every result.
- Do not include crime, tragedy, or any content that could read as mocking a specific person — this app never treats those as "patterns" to track.

Return ONLY valid JSON: a list of {{"label": "...", "summary": "...", "source_indices": [1, 2, ...]}}."""


def _build_user_prompt(city_name: str, results: list[dict]) -> str:
    lines = [f"City: {city_name}\n\nResults:\n"]
    for i, r in enumerate(results, 1):
        lines.append(f"{i}. [{r.get('domain','')}] {r.get('title','')}\n   {r.get('snippet','')}\n   link: {r.get('link','')}\n")
    return "\n".join(lines)


def discover_city(city_name: str, api_key: str) -> list[dict]:
    """Raw, deduped search results for one city/place — title/link/snippet/
    domain, no interpretation yet. Captures date/age_days (same as
    discover_viral_for_place) but does NOT filter on it — unlike a viral
    moment, a recurring pattern can legitimately still be true years
    later, so old evidence isn't wrong to surface. What WAS wrong: never
    capturing the date at all meant a reviewer had no way to tell a theme
    was backed by 4-year-old evidence without clicking through to the
    source themselves — found live (a "High rental costs" theme for HSR
    Layout turned out to rest on a single old Reddit post, invisible until
    someone manually checked). This makes staleness visible, the human
    still decides whether old-but-still-true is fine for that theme."""
    queries = [t.format(city=city_name) for t in DISCOVERY_QUERY_TEMPLATES]
    snippets = run_queries(queries, api_key)
    now = datetime.now(timezone.utc)
    results = []
    for s in snippets:
        parsed = parse_result_date(s.date, now=now)
        entry = {"title": s.title, "link": s.link, "snippet": s.snippet, "domain": s.domain, "query": s.query, "date": s.date}
        if parsed is not None:
            entry["age_days"] = (now - parsed).days
        results.append(entry)
    return results


# Recurring-pattern-only filters (never applied to viral_moment themes —
# those are explicitly single isolated incidents by design, see
# discover_viral_for_place). Verified against 742 real skipped vs 1000
# real picked themes (2026-10-24) before tuning thresholds — a reviewer's
# first guess (spread <= 1-2 days = isolated incident) tested noisy, ~30%
# of what it would've auto-skipped were themes actually picked. The
# EXACT-same-date version tested much cleaner: 89/742 skipped match
# (12.0%) vs only 30/1000 picked match (3.0%), ~75% precision. (A third
# candidate rule — all-sources-unknown-date — tested even stronger,
# 14.6% skip vs 2.8% pick, but was deliberately left OUT of auto-skip per
# the reviewer's explicit choice, kept here only as a note for later.)
# Both remaining rules need at least one parsed age_days to judge at
# all — a theme with zero dated sources is left for the human reviewer
# rather than silently dropped, since we can't tell either way.
_STALE_MAX_AGE_DAYS = 365


def _isolated_or_stale_reason(sources: list[dict]) -> str | None:
    """Returns a short skip reason, or None if the theme should still go
    to the reviewer."""
    dated_ages = [s["age_days"] for s in sources if "age_days" in s]
    if not dated_ages:
        return None
    if len(dated_ages) >= 2 and len(set(dated_ages)) == 1:
        return f"isolated incident (all {len(dated_ages)} dated sources on the exact same date)"
    if min(dated_ages) > _STALE_MAX_AGE_DAYS:
        return f"stale (newest dated source is {min(dated_ages)}d old)"
    return None


def cluster_into_themes(city_name: str, results: list[dict], client: anthropic.Anthropic) -> list[dict]:
    """Returns [{"label", "summary", "source_results": [...]}] — Claude
    only clusters/names, the actual result dicts are reattached here by
    index rather than trusting the model to echo them back verbatim."""
    if not results:
        return []
    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=2048,
        system=_SYSTEM_PROMPT.format(max_themes=_MAX_THEMES),
        messages=[{"role": "user", "content": _build_user_prompt(city_name, results)}],
    )
    print(f"[cluster-usage] {city_name!r}: input={response.usage.input_tokens} output={response.usage.output_tokens}", file=sys.stderr)
    text = response.content[0].text.strip()
    if text.startswith("```"):
        text = text.split("```")[1]
        if text.startswith("json"):
            text = text[4:]
    try:
        items = json.loads(text)
    except json.JSONDecodeError:
        print(f"[discover] couldn't parse themes for {city_name} — skipping this city's results", file=sys.stderr)
        return []

    themes = []
    for item in items:
        label = item.get("label")
        summary = item.get("summary")
        indices = item.get("source_indices") or []
        if not label or not summary:
            continue
        sources = [results[i - 1] for i in indices if isinstance(i, int) and 1 <= i <= len(results)]
        if not sources:
            continue  # a theme with no real source behind it is worth nothing to a reviewer
        themes.append({"label": label, "summary": summary, "source_results": sources})
    return themes


_VIRAL_SYSTEM_PROMPT = """You're helping a human scan whether anything genuinely went viral recently in a specific neighborhood, from a batch of raw search results (news articles, Instagram/Facebook posts, Reddit threads, blogs).

Group these results into a SHORT list of distinct viral moments — each one a specific thing (a shop, a video, an event, a person) that is CURRENTLY generating real buzz, not a generic "best of" or evergreen listicle that just happens to use the word "viral" in its title. For each, write a short label (3-6 words) and a one-paragraph summary a human can read in a few seconds to decide if it's worth featuring.

Hard rules:
- Only genuinely viral MOMENTS — a specific thing blowing up right now. Reject generic "top 10 places" / "best of" listicle content even if it ranked for a viral-flavored query.
- The word "viral" does NOT need to appear anywhere in the results for something to count. A single result self-labeling itself #viral is often just a shop's own promotional tag, not evidence anyone is actually talking about it — treat that kind of result with skepticism. Multiple INDEPENDENT results (different domains/sources) converging on the same specific thing within the given window IS real evidence of buzz, even if none of them use the word "viral" at all — that convergence is the actual signal, not the keyword.
- A genuinely strong single source (e.g. real news coverage of a specific, concrete event) is still worth surfacing on its own — don't require multiple sources to include a theme. Just make sure every theme's summary is honest about how much evidence actually backs it (one source vs. several), never implying more confirmation than what's given.
- At most {max_themes} themes. Merge near-duplicates covering the same real moment.
- Every theme must cite which given results it's based on, by their exact index number(s) — never invent a source that wasn't given to you.
- Skip a result entirely if it doesn't meaningfully fit a real viral moment — don't force it in.
- Surface whatever is genuinely viral, including crime/conflict content — a human reviews and picks every theme before anything goes further (see review_server.py), so this step's job is recall, not pre-filtering on their behalf.

Return ONLY valid JSON: a list of {{"label": "...", "summary": "...", "source_indices": [1, 2, ...]}}."""


def discover_viral_for_place(place_name: str, city_name: str, api_key: str) -> list[dict]:
    """Raw, deduped, RECENCY-FILTERED search results for one neighborhood.
    Unlike discover_city, drops anything without a confirmed recent date —
    see VIRAL_MAX_AGE_DAYS."""
    # "India" on top of the city name — a generic neighborhood name
    # (Richmond Town, Langford Town) risks pulling in results about an
    # identically-named place elsewhere if the city qualifier alone
    # doesn't dominate the query.
    queries = [t.format(place=f"{place_name} {city_name} India") for t in VIRAL_QUERY_TEMPLATES]
    snippets = run_queries(queries, api_key)
    now = datetime.now(timezone.utc)
    results = []
    for s in snippets:
        parsed = parse_result_date(s.date, now=now)
        if parsed is None:
            continue  # no confirmed date — excluded here, deliberately stricter than the rest of the pipeline
        age_days = (now - parsed).days
        if age_days > VIRAL_MAX_AGE_DAYS:
            continue
        results.append({
            "title": s.title, "link": s.link, "snippet": s.snippet, "domain": s.domain, "query": s.query,
            "date": s.date, "age_days": age_days,
        })
    return results


def cluster_viral_themes(place_name: str, city_name: str, results: list[dict], client: anthropic.Anthropic) -> list[dict]:
    if not results:
        return []
    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=2048,
        system=_VIRAL_SYSTEM_PROMPT.format(max_themes=_MAX_THEMES),
        messages=[{"role": "user", "content": _build_user_prompt(f"{place_name}, {city_name}", results)}],
    )
    print(f"[cluster-usage] {place_name!r}, {city_name!r}: input={response.usage.input_tokens} output={response.usage.output_tokens}", file=sys.stderr)
    text = response.content[0].text.strip()
    if text.startswith("```"):
        text = text.split("```")[1]
        if text.startswith("json"):
            text = text[4:]
    try:
        items = json.loads(text)
    except json.JSONDecodeError:
        print(f"[discover] couldn't parse viral themes for {place_name} — skipping", file=sys.stderr)
        return []

    themes = []
    for item in items:
        label = item.get("label")
        summary = item.get("summary")
        indices = item.get("source_indices") or []
        if not label or not summary:
            continue
        sources = [results[i - 1] for i in indices if isinstance(i, int) and 1 <= i <= len(results)]
        if not sources:
            continue
        themes.append({"label": label, "summary": summary, "source_results": sources})
    return themes


def _find_existing_theme(supabase, city_id: str, theme_type: str, match_key: str, new_links: set[str]) -> dict | None:
    """match_key equality catches the common case (Claude phrases the same
    real event the same way run-to-run). But Claude's wording can drift
    slightly between runs ("Hebbal bus gathering video" vs. "Crowd gathers
    around Hebbal bus"), which would otherwise create a duplicate instead
    of refreshing the existing theme — so this falls back to checking
    whether any SOURCE LINK overlaps with an existing new/picked theme.
    URLs are a hard identity signal text-matching can't drift on.

    The link-overlap check is scoped to the whole CITY, not the
    neighborhood — a real event that isn't anchored to one residential
    neighborhood (a government building, a city-wide news story) can
    surface independently from more than one neighborhood's own search
    batch. Caught live: an AI-generated Vidhana Soudha bomb-hoax video
    appeared as two separate themes from two different neighborhoods'
    discovery runs, both citing the exact same YouTube link — a
    neighborhood-scoped check could never have found the first one while
    processing the second, since neither neighborhood is actually where
    the story "belongs". A shared URL is strong enough evidence on its own
    regardless of which neighborhood's query happened to surface it.

    Shared by both run_viral (theme_type='viral_moment') and
    run_neighborhood_patterns (theme_type='recurring_pattern')."""
    existing = (
        supabase.table("city_discovery_themes")
        .select("*")
        .eq("match_key", match_key)
        .limit(1)
        .execute()
        .data
    )
    if existing:
        return existing[0]

    candidates = (
        supabase.table("city_discovery_themes")
        .select("*")
        .eq("city", city_id)
        .eq("theme_type", theme_type)
        .in_("status", ["new", "picked"])
        .execute()
        .data
    )
    for cand in candidates:
        cand_links = {s.get("link") for s in (cand.get("source_results") or [])}
        if cand_links & new_links:
            return cand
    return None


# Starting scope for the neighborhood-level RECURRING-PATTERN discovery
# (story mode), mirroring VIRAL_PILOT_NEIGHBORHOODS exactly — same pilot
# reasoning: test review workload at one neighborhood before widening.
PATTERN_PILOT_NEIGHBORHOODS = [
    {"city_id": "bangalore", "city_name": "Bangalore", "neighborhood_id": "hsr_layout", "neighborhood_name": "HSR Layout"},
]


def run_neighborhood_patterns(neighborhoods: list[dict] | None = None):
    """Neighborhood-scoped version of run() — "what's hot about HSR
    Layout" instead of "what's Bangalore talking about". Reuses
    discover_city()/cluster_into_themes() as-is (DISCOVERY_QUERY_TEMPLATES
    takes a {city} placeholder; passing "<neighborhood>, <city>" instead
    of just "<city>" scopes it down with no new template list needed) —
    a picked theme here still goes through the exact same
    collect_for_place() confirmation step (via "Run Seeder on Picked
    Themes" in review_server.py) the city-level version already uses."""
    supabase = get_supabase_client()
    if supabase is None:
        print("No Supabase client — check .env", file=sys.stderr)
        sys.exit(1)

    api_key = os.environ["SERPER_API_KEY"]
    claude = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

    for nb in (neighborhoods or PATTERN_PILOT_NEIGHBORHOODS):
        city_id, city_name = nb["city_id"], nb["city_name"]
        neighborhood_id, neighborhood_name = nb["neighborhood_id"], nb["neighborhood_name"]
        place_label = f"{neighborhood_name}, {city_name}"
        print(f"\n=== {place_label} (recurring pattern) ===")
        results = discover_city(place_label, api_key)
        print(f"Collected {len(results)} unique results")
        themes = cluster_into_themes(place_label, results, claude)
        print(f"Clustered into {len(themes)} themes")

        for theme in themes:
            skip_reason = _isolated_or_stale_reason(theme["source_results"])
            if skip_reason:
                print(f"  - skipped, {skip_reason}: {theme['label']}")
                continue
            match_key = compute_match_key(f"{city_id}|{neighborhood_id}", theme["label"])
            new_links = {s.get("link") for s in theme["source_results"]}
            existing = _find_existing_theme(supabase, city_id, "recurring_pattern", match_key, new_links)
            if existing:
                supabase.table("city_discovery_themes").update({
                    "theme_summary": theme["summary"],
                    "source_results": theme["source_results"],
                    "updated_at": "now()",
                }).eq("id", existing["id"]).execute()
                print(f"  - refreshed: {theme['label']}")
            else:
                supabase.table("city_discovery_themes").insert({
                    "city": city_id,
                    "neighborhood": neighborhood_id,
                    "theme_label": theme["label"],
                    "theme_summary": theme["summary"],
                    "theme_type": "recurring_pattern",
                    "match_key": match_key,
                    "source_results": theme["source_results"],
                    "status": "new",
                }).execute()
                print(f"  - new theme: {theme['label']}")


def run_viral(neighborhoods: list[dict] | None = None):
    supabase = get_supabase_client()
    if supabase is None:
        print("No Supabase client — check .env", file=sys.stderr)
        sys.exit(1)

    api_key = os.environ["SERPER_API_KEY"]
    claude = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

    for nb in (neighborhoods or VIRAL_PILOT_NEIGHBORHOODS):
        city_id, city_name = nb["city_id"], nb["city_name"]
        neighborhood_id, neighborhood_name = nb["neighborhood_id"], nb["neighborhood_name"]
        print(f"\n=== {neighborhood_name}, {city_name} (viral) ===")
        results = discover_viral_for_place(neighborhood_name, city_name, api_key)
        print(f"Collected {len(results)} results within {VIRAL_MAX_AGE_DAYS} days")
        themes = cluster_viral_themes(neighborhood_name, city_name, results, claude)
        print(f"Clustered into {len(themes)} viral-moment themes")

        for theme in themes:
            match_key = compute_match_key(f"{city_id}|{neighborhood_id}", theme["label"])
            new_links = {s.get("link") for s in theme["source_results"]}
            existing = _find_existing_theme(supabase, city_id, "viral_moment", match_key, new_links)
            if existing:
                supabase.table("city_discovery_themes").update({
                    "theme_summary": theme["summary"],
                    "source_results": theme["source_results"],
                    "updated_at": "now()",
                }).eq("id", existing["id"]).execute()
                print(f"  - refreshed: {theme['label']}")
            else:
                supabase.table("city_discovery_themes").insert({
                    "city": city_id,
                    "neighborhood": neighborhood_id,
                    "theme_label": theme["label"],
                    "theme_summary": theme["summary"],
                    "theme_type": "viral_moment",
                    "match_key": match_key,
                    "source_results": theme["source_results"],
                    "status": "new",
                }).execute()
                print(f"  - new theme: {theme['label']}")


def run():
    supabase = get_supabase_client()
    if supabase is None:
        print("No Supabase client — check .env", file=sys.stderr)
        sys.exit(1)

    api_key = os.environ["SERPER_API_KEY"]
    claude = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

    for city in CITIES:
        city_id, city_name = city["id"], city["name"]
        print(f"\n=== {city_name} ===")
        results = discover_city(city_name, api_key)
        print(f"Collected {len(results)} unique results")
        themes = cluster_into_themes(city_name, results, claude)
        print(f"Clustered into {len(themes)} themes")

        for theme in themes:
            skip_reason = _isolated_or_stale_reason(theme["source_results"])
            if skip_reason:
                print(f"  - skipped, {skip_reason}: {theme['label']}")
                continue
            match_key = compute_match_key(city_id, theme["label"])
            existing = (
                supabase.table("city_discovery_themes")
                .select("*")
                .eq("match_key", match_key)
                .limit(1)
                .execute()
                .data
            )
            if existing:
                # Refresh the evidence/summary, but never touch a status
                # the reviewer already set — a re-discovered theme they
                # already picked or skipped shouldn't silently reset.
                supabase.table("city_discovery_themes").update({
                    "theme_summary": theme["summary"],
                    "source_results": theme["source_results"],
                    "updated_at": "now()",
                }).eq("id", existing[0]["id"]).execute()
                print(f"  - refreshed: {theme['label']}")
            else:
                supabase.table("city_discovery_themes").insert({
                    "city": city_id,
                    "theme_label": theme["label"],
                    "theme_summary": theme["summary"],
                    "match_key": match_key,
                    "source_results": theme["source_results"],
                    "status": "new",
                }).execute()
                print(f"  - new theme: {theme['label']}")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "viral":
        # `patterns.discover viral` alone = the single-neighborhood pilot
        # (VIRAL_PILOT_NEIGHBORHOODS). `patterns.discover viral <city_id>`
        # = every neighborhood in that city's real gazetteer.
        city_arg = sys.argv[2] if len(sys.argv) > 2 else None
        run_viral(load_city_neighborhoods(city_arg) if city_arg else None)
    elif len(sys.argv) > 1 and sys.argv[1] == "patterns":
        # Same shape: `patterns.discover patterns` alone = the pilot
        # (PATTERN_PILOT_NEIGHBORHOODS, HSR Layout). `... patterns <city_id>`
        # = every neighborhood in that city.
        city_arg = sys.argv[2] if len(sys.argv) > 2 else None
        run_neighborhood_patterns(load_city_neighborhoods(city_arg) if city_arg else None)
    else:
        run()

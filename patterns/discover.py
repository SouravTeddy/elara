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

from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))

import anthropic

from patterns.search import run_queries
from patterns.match import compute_match_key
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
    """Raw, deduped search results for one city — title/link/snippet/domain,
    no interpretation yet."""
    queries = [t.format(city=city_name) for t in DISCOVERY_QUERY_TEMPLATES]
    snippets = run_queries(queries, api_key)
    return [
        {"title": s.title, "link": s.link, "snippet": s.snippet, "domain": s.domain, "query": s.query}
        for s in snippets
    ]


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
    run()

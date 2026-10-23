from __future__ import annotations
import re

from patterns.search import Snippet

_STOPWORDS = {"the", "a", "an", "of", "near"}


def normalize_place_label(place: str) -> str:
    """Lowercase, strip stopwords, collapse whitespace — deterministic,
    no LLM involved. Doesn't need to be perfect, just stable enough that
    the same real place collapses to the same key run after run."""
    words = re.findall(r"[a-z0-9]+", place.lower())
    words = [w for w in words if w not in _STOPWORDS]
    return " ".join(words)


def compute_match_key(city: str, place_label: str) -> str:
    return f"{city.strip().lower()}|{normalize_place_label(place_label)}"


def find_existing_pattern(supabase_client, city: str, place_label: str) -> dict | None:
    """Deterministic lookup only — same is_semantic_duplicate-style
    matching the real crawler already uses for within-cycle dedup
    (crawler/dedupe.py), extended here to match against a PERSISTENT
    table instead of just the last few days. No Claude call: this either
    finds the same real place again or it doesn't."""
    key = compute_match_key(city, place_label)
    res = (
        supabase_client.table("city_patterns")
        .select("*")
        .eq("match_key", key)
        .limit(1)
        .execute()
    )
    return res.data[0] if res.data else None


def group_duplicate_themes(themes: list[dict], threshold: float = 0.5) -> list[list[dict]]:
    """Groups picked discovery themes scoped to the same (city,
    neighborhood) whose theme_label overlaps by >= threshold (word-set
    Jaccard on normalize_place_label — same metric and threshold already
    used in patterns/live_viral.py and patterns/news_overlap.py, for
    consistency rather than a new guessed number) — e.g. "Garbage dumping
    and waste management issues" vs "Garbage and waste management
    failures" scores 0.57. For within-batch merging before seeding, so two
    differently-worded discovery runs of the same real issue don't become
    two separate city_patterns rows. Most groups will be size 1 (no
    duplicate found). Not a full transitive clustering — fine at the
    handful-of-themes-per-batch scale this runs at."""
    groups: list[list[dict]] = []
    used: set[int] = set()
    for i, t in enumerate(themes):
        if i in used:
            continue
        words_i = set(normalize_place_label(t["theme_label"]).split())
        group = [t]
        used.add(i)
        for j in range(i + 1, len(themes)):
            if j in used:
                continue
            u = themes[j]
            if u["city"] != t["city"] or u.get("neighborhood") != t.get("neighborhood"):
                continue
            words_j = set(normalize_place_label(u["theme_label"]).split())
            if not words_i or not words_j:
                continue
            overlap = len(words_i & words_j) / len(words_i | words_j)
            if overlap >= threshold:
                group.append(u)
                used.add(j)
        groups.append(group)
    return groups


def find_live_pattern_duplicate(theme: dict, city_patterns_rows: list[dict], threshold: float = 0.5) -> dict | None:
    """Checks a recurring_pattern discovery theme against already-seeded
    city_patterns rows (any status — pending/approved/discarded all count,
    the question is just "does this real place already have a row", not
    "was it approved yet") for the same city+neighborhood.

    This exists because find_existing_pattern's own match_key check (run
    at SEED time, not discovery time) only catches an EXACT label match —
    and _find_existing_theme's own fuzzy fallback explicitly excludes
    'seeded' discovery themes, so a theme reworded between discovery runs
    (verified to happen — "Garbage dumping and waste management issues" vs
    "Garbage and waste management failures" scored 0.57 overlap) sails
    straight past both checks and creates a second city_patterns row for
    the same real story instead of updating the live one's raw_snippets.

    Same link-overlap-first-then-word-overlap heuristic as the other
    advisory checks (rules 2/3/5) — WITH one addition those don't have: a
    link match also needs a minimal word-overlap floor (word_floor) before
    it's trusted. Found live against the real Bangalore batch: a general
    multi-topic Reddit thread ("demographic change in HSR") got cited by
    both an existing rental-cost pattern AND a newly-discovered, genuinely
    unrelated "Pollution and noise concerns" theme — word overlap was only
    0.125 (just the word "and"), but pure link-overlap treated it as a
    hard match anyway. A single Instagram clip or one-topic news article
    really is a reliable identity signal; a long multi-topic forum thread
    is not. Advisory only either way — the human decides whether to
    re-seed the existing pattern or treat this as genuinely new, never
    auto-merged."""
    theme_links = {s.get("link") for s in (theme.get("source_results") or []) if s.get("link")}
    theme_words = set(normalize_place_label(theme["theme_label"]).split())
    word_floor = 0.2
    for row in city_patterns_rows:
        if row["city"] != theme["city"] or row.get("neighborhood") != theme.get("neighborhood"):
            continue
        row_links = {s.get("link") for s in (row.get("raw_snippets") or []) if s.get("link")}
        row_label_words = set(normalize_place_label(row["place_label"].split(",")[0]).split())
        link_overlap_ratio = (
            len(theme_words & row_label_words) / len(theme_words | row_label_words)
            if (theme_words or row_label_words) else 0
        )
        if theme_links and row_links and (theme_links & row_links) and link_overlap_ratio >= word_floor:
            return row
        # place_label for a theme-seeded pattern is "<topic>, <neighborhood
        # name>" (see review_server.py's run_seeder_on_picked) — the
        # neighborhood half is redundant once city+neighborhood already
        # matched above, and only dilutes the Jaccard score (confirmed:
        # the real HSR garbage case scored 0.44, under threshold, WITH the
        # suffix included vs 0.57 without it). A landmark-seeded pattern's
        # place_label ("Agara Lake") has no comma, so this is a no-op there.
        if not theme_words or not row_label_words:
            continue
        if link_overlap_ratio >= threshold:
            return row
    return None


def find_cross_type_duplicate(theme: dict, other_type_themes: list[dict], threshold: float = 0.5) -> dict | None:
    """Checks one discovery theme against themes of the OTHER theme_type
    (recurring_pattern vs viral_moment) for the same city+neighborhood —
    _find_existing_theme and group_duplicate_themes both dedup WITHIN one
    theme_type only, so a story that got independently surfaced by both
    the pattern-discovery queries and the viral-discovery queries (plausible:
    one specific clip from an ongoing civic issue going viral) had nothing
    catching the overlap. Same link-overlap-first-then-word-overlap
    heuristic and 0.5 threshold as live_viral.py/news_overlap.py, for
    consistency. A link match also needs a minimal word-overlap floor
    (CONTENT_RULES.md #6) — found live against the real Bangalore batch: a
    general multi-topic source cited by two genuinely unrelated stories
    produces a link match with near-zero actual topic overlap otherwise.
    Advisory only — returns the matching theme dict (caller decides what
    to do), never merges or blocks anything itself."""
    word_floor = 0.2
    theme_links = {s.get("link") for s in (theme.get("source_results") or []) if s.get("link")}
    theme_words = set(normalize_place_label(theme["theme_label"]).split())
    for other in other_type_themes:
        if other["city"] != theme["city"] or other.get("neighborhood") != theme.get("neighborhood"):
            continue
        other_links = {s.get("link") for s in (other.get("source_results") or []) if s.get("link")}
        other_words = set(normalize_place_label(other["theme_label"]).split())
        overlap = len(theme_words & other_words) / len(theme_words | other_words) if (theme_words or other_words) else 0
        if theme_links and other_links and (theme_links & other_links) and overlap >= word_floor:
            return other
        if not theme_words or not other_words:
            continue
        if overlap >= threshold:
            return other
    return None


def has_new_snippets(existing_pattern: dict, new_snippets: list[Snippet]) -> bool:
    """True if any newly collected snippet link wasn't already stored on
    this pattern — the trigger for needs_rereview on a discarded pattern,
    and for has_new_episode on an approved one."""
    old_links = {s.get("link") for s in (existing_pattern.get("raw_snippets") or [])}
    return any(s.link not in old_links for s in new_snippets)


# Auto-approve confidence rule, discussed and verified against the real
# 69-pattern pending Bangalore batch before building (84% cleared it; the
# 16% that didn't were genuine problems — generic neighborhood-vibe themes
# with thin or zero dated evidence, not borderline-but-fine cases). Only
# ever used to AUTO-APPROVE, never to auto-discard — a pattern that fails
# this just stays 'pending' for a human, same as today. "Source and
# date... that will decide to keep it or discard it" (the user's own
# words on what actually matters here) is exactly what this scores.
PATTERN_CONFIDENCE_MIN_INCIDENTS = 3
PATTERN_CONFIDENCE_MIN_SOURCES = 2
PATTERN_CONFIDENCE_MIN_MONTHS = 2


def score_pattern_confidence(pattern: dict) -> dict:
    """Returns {incident_count, distinct_sources, distinct_months,
    qualifies}. Only counts snippets gloss already tagged 'incident' —
    the one tag that means a dated, specific, real occurrence (not
    background/opinion/future/unrelated noise, which is 58% of raw
    snippet volume on average — see CONTENT_RULES.md). distinct_sources
    is domain diversity among those incidents (independent corroboration,
    same principle discover.py's viral prompt already uses). distinct_
    months is year-month granularity, not exact day — a tight cluster of
    distinct incidents within one month still proves real recurrence; this
    isn't demanding the pattern span years, just that it demonstrably
    happened more than once."""
    incidents = [
        s for s in (pattern.get("raw_snippets") or [])
        if (s.get("gloss") or {}).get("tag") == "incident"
    ]
    sources = {s.get("domain") for s in incidents if s.get("domain")}
    months = {s["parsed_date"][:7] for s in incidents if s.get("parsed_date")}
    qualifies = (
        len(incidents) >= PATTERN_CONFIDENCE_MIN_INCIDENTS
        and len(sources) >= PATTERN_CONFIDENCE_MIN_SOURCES
        and len(months) >= PATTERN_CONFIDENCE_MIN_MONTHS
    )
    return {
        "incident_count": len(incidents),
        "distinct_sources": len(sources),
        "distinct_months": len(months),
        "qualifies": qualifies,
    }

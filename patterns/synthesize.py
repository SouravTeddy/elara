"""Claude-only synthesis step. Runs ONLY over patterns a human has already
approved — this file never decides whether something is a real pattern,
only how to write it up once a person already has. Encodes every content
rule worked out this session: headline formula, category accuracy, legal
safety, honest date precision, no generic filler labels.
"""
from __future__ import annotations
import json
import os
import re
import sys

import anthropic

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_VALID_CATEGORIES = {"news", "protest", "traffic", "business", "civic", "crime"}
_VALID_PRECISIONS = {"day", "month", "year", "unknown"}

_SYSTEM_PROMPT = """You are writing the copy for a "recurring local pattern" story on a city map app, from real search-result snippets a human has already reviewed and confirmed is a genuine recurring local issue (a place that floods, a river that pollutes, a road that jams — repeatedly, not once).

You do NOT decide whether this is a real pattern — a human already did. Your only job is composing the copy from the snippets given, following these rules exactly:

HEADLINE FORMULA — [Place] + a real vivid verb for what keeps recurring + a CONCRETE frequency fact, grounded in the snippets.
- The frequency part must be specific, not a vague word. "Floods Repeatedly" is NOT acceptable — it says nothing a reader couldn't already guess. Use an actual count ("Floods 24 Times a Monsoon") or a real cadence ("Floods Nearly Every Monsoon", "Foams Up Every Festival Season") — something a snippet actually supports.
- A numeric RATE ("5+ Times Monthly", "Twice a Week") must be arithmetically grounded in the episode dates you are actually citing — count the episodes, measure the real span of time they cover, and only state a per-period rate if it genuinely holds. 7 episodes spread across 7 months is "Nearly Monthly" or "7 Times This Year", never "5+ Times Monthly" — don't extrapolate a rate from a short, dense cluster of episodes as if it applied evenly over a longer period. When the episode dates are sparse, irregular, span multiple years with long gaps, or otherwise don't support a clean rate, use "Multiple Times" instead of inventing one — it still satisfies the "not vague" rule above without asserting false precision.
- No nicknames (e.g. never "The Subway That Can't Swim" or "Traffic Black Hole") — a nickname risks reading as mockery of a place or the people there.
- No lifted quotes in the headline — never wrap a community quote in quotation marks as the headline itself.
- No blame, no intent, no accusation of any person or institution. Always "this keeps happening," never "they ignore it" or "the government hides this."

FRAME (the one-sentence summary) — starts with the actual subject name (never "Reported shut to..." with the subject missing), states the real aggregate fact: how many times / over how long, grounded only in the snippets given.

EPISODES — one per genuinely distinct dated REAL-WORLD occurrence, not one per source. Rules:
- MERGE first: if several snippets (even from different domains — Facebook, Instagram, a news outlet) are clearly describing the SAME real-world event (same rough date, same specific incident), that is ONE episode, not several. Cite the single most authoritative source among them (prefer a named news outlet over social media). Creating near-duplicate episodes that just restate the same occurrence from different platforms is the most common mistake here — actively check for this before finalizing the list.
- This merge rule applies EVEN WHEN NO SNIPPET HAS A CLEAR DATE, but ONLY merge undated snippets that restate the SAME specific claim in different words (e.g. three snippets all just saying "subway floods during heavy rain" are one episode, not three). Do NOT merge undated snippets just because they lack dates if they describe genuinely DIFFERENT specific findings or aspects (e.g. "garbage dumping degraded the lake," "stormwater overflow is a threat," and "the lake breeds antibiotic-resistant bacteria" are three distinct real findings, not restatements of one thing, even though none has a date — keep them as separate episodes). The test is content, not date presence: same specific claim = merge; different specific claim = keep separate.
- After merging, keep every occurrence that is actually distinguishable from the others (different dates, or clearly different incidents) — there is NO target episode count. Merging is ONLY for collapsing restatements of the SAME event (the rule above) — never a reason to drop a genuinely distinct, separately-dated incident just to keep the list short. A pattern with real incidents spread across many different years must show one for each distinct year/incident, even if that's 10+ episodes — a true but incomplete timeline (e.g. silently skipping 2018-2025 because only 2015 and 2026 felt worth keeping) is a worse failure than a long list. If there are 3 real distinct incidents, return 3; if there are 15, return 15.
- occurred_at: each snippet has a "Found in search results" line when Serper provided one — USE THIS as your primary date signal, don't default to unknown when it's available. "day-accurate" lines give you a real occurred_at + occurred_precision:"day". "month-level only" lines mean you know roughly which month — use occurred_precision:"month" with that year-month, never a specific day you don't actually know. Only fall back to occurred_precision:"unknown" when a snippet has no date line AND its own text gives no date either — "unknown" should be the exception, not the default, now that real date signal is being provided.
- label: ONLY set when genuinely informative (e.g. "First reported", "Just added", "Follow-up" when an episode is a direct consequence of the one before it). For an ordinary middle entry with nothing distinguishing to say, leave label null — do NOT write generic filler like "Recurred" on every entry; repeating the same filler word across many entries is noise, not information.
- category: exactly one of news, protest, traffic, business, civic, crime — pick the one that actually matches the episode's content (e.g. river pollution is "civic", not generic "news"; a dated news report of a traffic jam is "traffic").
- Do not include an episode that is actually a different story (e.g. a crime or a tragedy at the same location, unrelated to the recurring civic pattern itself) — if a snippet describes something like a crime, assault, or death at the location, leave it out entirely rather than fold it into the pattern's tone.
- Cite the real source name from the snippet's domain/title (e.g. "NDTV", "CNN", "The Hindu").
- is_opinion: true when the episode's source is a personal claim or community reaction (a Reddit complaint, a resident's post) rather than a reported/confirmed fact from a named outlet or official source (GBA, BBMP, a news outlet). Do NOT omit opinion-sourced content — if it describes a genuinely distinct dated (or roughly-dated) complaint/report not already covered by another episode, include it as its own episode with is_opinion:true, and phrase its description as what was claimed/reported, not as confirmed fact (e.g. "A resident reported..." not "Garbage accumulated..."). Omitting opinion content to shorten the list is exactly the mistake the no-target-count rule above is about — don't make it here either. is_opinion:false for anything from a named outlet or an official enforcement/government source.

CATEGORY_HINT — the single most common category among your chosen episodes.

TONE — "light" or "serious". This controls which badge the app shows — "light" patterns get a playful "Spicy" badge, "serious" ones get a plain, non-playful badge instead. Get this right; a playful badge on a genuine hazard reads as tone-deaf.
- "serious": ANY episode describes a real public-health, safety, or environmental-hazard finding — disease risk, contamination, antibiotic-resistant bacteria, structural collapse risk, anything a reader should take as a genuine warning, not a relatable annoyance.
- "light": the whole pattern is relatable civic friction with no hazard finding — a road that always jams, a signal that's never fixed, a subway that floods and inconveniences commuters. Mildly funny/exasperating, not alarming.
- When in doubt between the two, pick "serious" — the cost of being too playful about a real hazard is much higher than being slightly too serious about an annoyance.

If the provided snippets do NOT actually support a coherent recurring pattern (e.g. they're all about different unrelated things, or there's only one real occurrence), return {"insufficient": true, "reason": "..."} instead of forcing a story.

Return ONLY valid JSON, no other text, in this exact shape:
{"headline": "...", "frame": "...", "category_hint": "news|protest|traffic|business|civic|crime", "tone": "light|serious", "episodes": [{"label": "..."|null, "occurred_at": "YYYY-MM-DD"|"YYYY-MM"|"YYYY"|null, "occurred_precision": "day|month|year|unknown", "category": "...", "headline": "...", "description": "...", "source_name": "...", "source_url": "..."|null, "is_opinion": true|false}]}
"""


def _build_user_prompt(place_label: str, city: str, snippets: list[dict]) -> str:
    lines = [f"Place: {place_label}, {city}\n\nReal search snippets collected:\n"]
    for i, s in enumerate(snippets, 1):
        date_line = ""
        search_date = s.get("search_date")
        parsed_date = s.get("parsed_date")
        if parsed_date:
            # A relative string ("1 month ago") only ever means "roughly
            # this month," not a specific day — flagging that here so the
            # day-level date computed from it doesn't get treated as more
            # precise than it actually is. An absolute string ("30 May
            # 2024") is genuinely day-accurate.
            is_relative = search_date and "ago" in search_date.lower()
            if is_relative:
                date_line = f"\n   Found in search results: {search_date!r} (approx. {parsed_date[:7]} — month-level only, NOT a specific day)"
            else:
                date_line = f"\n   Found in search results: {search_date!r} (parsed: {parsed_date}, day-accurate)"
        lines.append(f"{i}. [{s.get('domain','')}] {s.get('title','')}\n   {s.get('snippet','')}\n   URL: {s.get('link','')}{date_line}\n")
    return "\n".join(lines)


def base_max_tokens(snippets: list[dict]) -> int:
    """Shared by the synchronous and batch paths so a retry tier's budget
    (mult * this) means the same thing either way."""
    return max(4096, len(snippets) * 80)


def build_synthesis_params(place_label: str, city: str, snippets: list[dict], max_tokens: int, user_prompt: str | None = None) -> dict:
    return {
        "model": "claude-haiku-4-5-20251001",
        "max_tokens": max_tokens,
        "system": _SYSTEM_PROMPT,
        "messages": [{"role": "user", "content": user_prompt or _build_user_prompt(place_label, city, snippets)}],
    }


def parse_synthesis_text(text: str, stop_reason: str) -> dict:
    """Returns the parsed dict, or a dict with "_error" set to "truncated"
    or "malformed" when it couldn't be used. Shared by the synchronous
    and batch paths — the batch path can't raise and unwind a call stack
    the way the synchronous retry loop does, so both now report failure
    the same structured way and let their own retry logic decide what to
    do about it."""
    text = text.strip()
    if text.startswith("```"):
        text = text.split("```")[1]
        if text.startswith("json"):
            text = text[4:]
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return {"_error": "truncated" if stop_reason == "max_tokens" else "malformed"}
    return data


def synthesize(place_label: str, city: str, snippets: list[dict], client: anthropic.Anthropic | None = None) -> dict:
    client = client or anthropic.Anthropic()
    # Output is a handful of merged episodes, not one per snippet, but
    # scale with input size anyway as a safety margin — fixed budgets have
    # already caused one silent truncation in this file, don't repeat it.
    max_tokens = base_max_tokens(snippets)
    user_prompt = _build_user_prompt(place_label, city, snippets)

    # Confirmed live, in two rounds: 6 of 95 real calls truncated mid-JSON
    # on both attempts (same budget each time — this loop never actually
    # raised it on retry, despite the old comment already knowing
    # truncation was a real risk). Doubling the budget on retry fixed 4 of
    # those 6 (one needed 22 episodes, one 16, one 18 — genuinely large,
    # not a bug, a direct consequence of removing the 3-6 episode cap
    # elsewhere in this file). The other 2 still truncated even at 2x, so
    # a third tier at 4x — verified this covers the real outliers seen so
    # far, not a guessed-larger number.
    multipliers = [1, 2, 4]
    for attempt, mult in enumerate(multipliers):
        call_max_tokens = max_tokens * mult
        response = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=call_max_tokens,
            system=_SYSTEM_PROMPT,  # prompt caching tested and doesn't activate — see gloss.py's note, same reason (prompt too short to meet the minimum cacheable size)
            messages=[{"role": "user", "content": user_prompt}],
        )
        # Real per-call token usage, not an estimate — the $4-for-one-city
        # surprise earlier this session happened because nothing in this
        # pipeline surfaced real cost as it was being spent. Printed, not
        # just computed, so a background/CLI run leaves a real record.
        print(
            f"[synthesize-usage] {place_label!r}: input={response.usage.input_tokens} output={response.usage.output_tokens}",
            file=__import__("sys").stderr,
        )
        text = response.content[0].text.strip()
        if text.startswith("```"):
            text = text.split("```")[1]
            if text.startswith("json"):
                text = text[4:]
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            truncated = response.stop_reason == "max_tokens"
            # Caught a real bug verifying this: raising straight out of the
            # loop meant a truncated response never actually reached a
            # later attempt's bigger budget — the multiplier tiers above
            # were dead code for this exact path, only ever exercised for
            # the separate _validate() AssertionError retry below. Now a
            # confirmed truncation retries (next tier, more budget) unless
            # this was the last attempt; a non-truncation parse error
            # still raises immediately, since a bigger budget wouldn't fix
            # genuinely malformed JSON.
            if truncated and attempt < len(multipliers) - 1:
                continue
            raise ValueError(
                f"Synthesis output wasn't valid JSON ({'response was cut off at max_tokens even at the largest budget tried' if truncated else 'malformed output, not a length issue'}): {e}"
            ) from e

        if data.get("insufficient"):
            return data

        try:
            _validate(data)
            return data
        except AssertionError as e:
            if attempt == 0:
                user_prompt = (
                    _build_user_prompt(place_label, city, snippets)
                    + f"\n\nYour previous attempt failed this check: {e}\nFix only that — keep everything else that was already correct."
                )
                continue
            raise


def _validate(data: dict) -> None:
    """Fail loudly rather than silently write bad data — this is the one
    place a model's output lands straight in the real app, so malformed
    output should error out, not get coerced into something plausible."""
    assert isinstance(data.get("headline"), str) and data["headline"], "missing headline"
    assert isinstance(data.get("frame"), str) and data["frame"], "missing frame"
    assert data.get("category_hint") in _VALID_CATEGORIES, f"bad category_hint: {data.get('category_hint')!r}"
    assert data.get("tone") in ("light", "serious"), f"bad tone: {data.get('tone')!r}"
    episodes = data.get("episodes")
    assert isinstance(episodes, list) and episodes, "no episodes"
    # A blunt "too many undated episodes" count check used to live here,
    # but it was wrong: tested live against Agara Lake, where 4 undated
    # episodes were genuinely distinct findings (garbage dumping,
    # stormwater overflow, sewage, antibiotic-resistant bacteria), not
    # duplicates — the count alone can't tell "6 copies of one flood
    # report" apart from "6 real distinct findings that happen to lack
    # dates." That distinction needs the model's own judgment (now asked
    # for explicitly above: same specific claim = merge, different claim
    # = keep), not a count threshold. No programmatic substitute for it
    # here — rely on the prompt instruction + human review of the raw
    # snippets catching a real over-fragmentation case instead.
    for e in episodes:
        assert e.get("category") in _VALID_CATEGORIES, f"bad episode category: {e.get('category')!r}"
        assert e.get("occurred_precision") in _VALID_PRECISIONS, f"bad occurred_precision: {e.get('occurred_precision')!r}"
        assert isinstance(e.get("headline"), str) and e["headline"], "episode missing headline"
        assert isinstance(e.get("description"), str) and e["description"], "episode missing description"
        assert isinstance(e.get("source_name"), str) and e["source_name"], "episode missing source_name"
        assert isinstance(e.get("is_opinion"), bool), f"episode missing/bad is_opinion: {e.get('is_opinion')!r}"
        # Headline formula check — reject nickname-style ("The X that...")
        # or quote-led headlines outright rather than let them through.
        h = data["headline"]
        assert not re.match(r'^(the|a)\s', h, re.IGNORECASE), f"headline reads like a nickname, not place+verb+frequency: {h!r}"
        assert '"' not in h and "'" not in h.replace("don't", "").replace("isn't", ""), f"headline appears to lift a quote: {h!r}"
        # "Repeatedly"/"Often"/etc. are exactly the vague filler the prompt
        # explicitly bans — caught two real cases of this slipping through
        # with no programmatic check at all, so it's enforced here now,
        # not just asked for in the prompt text.
        vague_frequency_words = r"\b(repeatedly|often|frequently|regularly|sometimes|occasionally)\b"
        assert not re.search(vague_frequency_words, h, re.IGNORECASE), f"headline uses a vague frequency word instead of a concrete fact: {h!r}"


def _run_one_batch(batch_items: list[tuple[str, dict]], client) -> dict[str, tuple[str, str]]:
    """Submits one Anthropic Message Batch, blocks until it ends, returns
    {custom_id: (response_text, stop_reason)} for whichever requests
    succeeded. A request that errored/expired/canceled just isn't a key
    in the result — the caller decides what that means."""
    import time
    from anthropic.types.messages.batch_create_params import Request
    from anthropic.types.message_create_params import MessageCreateParamsNonStreaming

    requests = [Request(custom_id=cid, params=MessageCreateParamsNonStreaming(**params)) for cid, params in batch_items]
    batch = client.messages.batches.create(requests=requests)
    print(f"[synthesize-batch] submitted {len(requests)} requests as batch {batch.id}", file=sys.stderr)

    poll_interval = 15.0
    while True:
        batch = client.messages.batches.retrieve(batch.id)
        print(f"[synthesize-batch] {batch.id} status={batch.processing_status} counts={batch.request_counts}", file=sys.stderr)
        if batch.processing_status == "ended":
            break
        time.sleep(poll_interval)
        poll_interval = min(poll_interval * 1.3, 60.0)

    results = {}
    for item in client.messages.batches.results(batch.id):
        if item.result.type != "succeeded":
            print(f"[synthesize-batch] {item.custom_id} did not succeed: {item.result.type}", file=sys.stderr)
            continue
        msg = item.result.message
        results[item.custom_id] = (msg.content[0].text, msg.stop_reason)
        print(f"[synthesize-usage] {item.custom_id}: input={msg.usage.input_tokens} output={msg.usage.output_tokens}", file=sys.stderr)
    return results


def synthesize_batch(items: list[tuple[str, str, str, list[dict]]], client: anthropic.Anthropic | None = None) -> dict[str, dict]:
    """items: (custom_id, place_label, city, snippets). Returns
    {custom_id: result} — result is either the parsed synthesis dict,
    {"insufficient": True, "reason": ...}, or {"_error": "failed",
    "detail": ...} for something that never produced usable output even
    after every retry tier.

    The synchronous synthesize()'s retry loop (bigger max_tokens on
    truncation, one corrected-prompt retry on a validation failure)
    doesn't translate directly into a single batch call — a batch only
    returns results once the WHOLE batch ends, so there's no
    "immediately retry this one call" step mid-batch. Instead, each
    retry tier is its OWN, smaller batch: tier 1 covers every item; only
    the ones that truncated or failed validation go into tier 2; only
    the ones STILL bad go into tier 3. Measured live on the synchronous
    path (95 real calls): only ~6% needed any retry at all, so in
    practice the tier 2/3 batches are small and fast, not a repeat of
    the full workload."""
    client = client or anthropic.Anthropic()
    pending = {custom_id: (place_label, city, snippets) for custom_id, place_label, city, snippets in items}
    final: dict[str, dict] = {}
    correction_note: dict[str, str] = {}

    for attempt, mult in enumerate([1, 2, 4]):
        if not pending:
            break
        batch_items = []
        for custom_id, (place_label, city, snippets) in pending.items():
            max_tokens = base_max_tokens(snippets) * mult
            user_prompt = _build_user_prompt(place_label, city, snippets) + correction_note.get(custom_id, "")
            batch_items.append((custom_id, build_synthesis_params(place_label, city, snippets, max_tokens, user_prompt)))

        results_by_id = _run_one_batch(batch_items, client)

        next_pending = {}
        for custom_id, (place_label, city, snippets) in pending.items():
            outcome = results_by_id.get(custom_id)
            if outcome is None:
                final[custom_id] = {"_error": "failed", "detail": "batch request did not succeed"}
                continue
            text, stop_reason = outcome
            data = parse_synthesis_text(text, stop_reason)
            if data.get("_error") == "truncated" and attempt < 2:
                next_pending[custom_id] = (place_label, city, snippets)
                continue
            if data.get("_error"):
                final[custom_id] = {"_error": "failed", "detail": f"synthesis output wasn't valid JSON ({data['_error']})"}
                continue
            if data.get("insufficient"):
                final[custom_id] = data
                continue
            try:
                _validate(data)
                final[custom_id] = data
            except AssertionError as e:
                if custom_id not in correction_note:
                    correction_note[custom_id] = (
                        f"\n\nYour previous attempt failed this check: {e}\n"
                        "Fix only that — keep everything else that was already correct."
                    )
                    next_pending[custom_id] = (place_label, city, snippets)
                else:
                    final[custom_id] = {"_error": "failed", "detail": f"validation failed twice: {e}"}
        pending = next_pending

    for custom_id in pending:
        final.setdefault(custom_id, {"_error": "failed", "detail": "exhausted all retry tiers"})
    return final

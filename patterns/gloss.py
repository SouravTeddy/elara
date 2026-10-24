"""Per-snippet classification to help a human reviewer scan quickly — NOT
a judgment on whether the overall story is a real pattern. Classifies the
NATURE of each individual snippet (is this a dated incident, background
description, a future/planned project, an opinion) so the reviewer can see
at a glance which snippets are real evidence vs. noise, without reading
every raw snippet cold. The human still makes the actual approve/discard
call; this never decides that.

Wire format is deliberately terse (single-letter tag codes, no echoed
link, no note) — measured live on 751 real groups: the old
{"link": "...", "tag": "...", "note": "..."} shape cost ~2.65M output
tokens (~$13 of a ~$17 gloss-only spend) for a field (`note`) that turned
out to be written to raw_snippets and never read anywhere downstream —
not in review_server.py's rendering, not in match.py's scoring. The link
echo was pure redundancy too: matching was already PRIMARILY by position
(see generate_glosses's docstring history), with link-matching only a
rare-case fallback — so this drops the fallback's full-URL cost and keeps
the common-case path exactly as reliable. Tag itself stays load-bearing
(match.py's score_pattern_confidence counts "incident"-tagged snippets),
so the full word is still what gets stored — only the WIRE format (what
Claude has to write) shrank.
"""
from __future__ import annotations
import json
import sys

import anthropic

_TAG_CODES = {"i": "incident", "b": "background", "f": "future", "o": "opinion", "u": "unrelated"}

_SYSTEM_PROMPT = """You're helping a human reviewer quickly scan search-result snippets about a specific place, to find a recurring local pattern (e.g. a place that floods, a road that jams — repeatedly).

For EACH snippet given, classify it with exactly one tag code — do NOT judge whether a pattern exists overall, only classify what this individual snippet is:

- "i" (incident): describes a specific dated (or roughly dated) past/current occurrence — this is the real evidence a pattern would be built from.
- "b" (background): general description of the place itself (what it is, its history, its location) — not a dated event.
- "f" (future): describes a planned/upcoming project or change — not something that has already recurred.
- "o" (opinion): a community reaction, complaint, or joke (e.g. a Reddit/social post) — real local voice, but not an independently-confirmed fact.
- "u" (unrelated): doesn't actually seem to be about this recurring issue at all.

Return ONLY a valid JSON array of tag codes, one per snippet, in the SAME ORDER as given — nothing else, no snippet numbers, no links, no explanation. Example for 3 snippets: ["i","o","u"]"""


def _build_user_prompt(place_label: str, city: str, snippets: list[dict]) -> str:
    lines = [f"Place: {place_label}, {city}\n\nSnippets:\n"]
    for i, s in enumerate(snippets, 1):
        lines.append(f"{i}. [{s.get('domain','')}] {s.get('title','')}\n   {s.get('snippet','')}\n")
    return "\n".join(lines)


def build_gloss_params(place_label: str, city: str, snippets: list[dict]) -> dict:
    """The raw request params (model/max_tokens/system/messages) for one
    gloss call — shared by the synchronous path (generate_glosses) and
    the batch path (generate_glosses_batch's Request objects), so the
    prompt only lives in one place regardless of which transport sends it.

    max_tokens: terse codes cost ~2-3 tokens each plus JSON array
    overhead — nowhere near the old 130/snippet budget. 12/snippet with a
    256 floor leaves real headroom without paying for it."""
    return {
        "model": "claude-haiku-4-5-20251001",
        "max_tokens": max(256, len(snippets) * 12),
        "system": _SYSTEM_PROMPT,
        "messages": [{"role": "user", "content": _build_user_prompt(place_label, city, snippets)}],
    }


def _parse_gloss_text(snippets: list[dict], text: str, label_for_log: str) -> dict[str, dict]:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("```")[1]
        if text.startswith("json"):
            text = text[4:]
    try:
        codes = json.loads(text)
    except json.JSONDecodeError:
        print(f"[gloss] couldn't parse response for {label_for_log!r} — glosses skipped for this place", file=sys.stderr)
        return {}
    if len(codes) != len(snippets):
        # No link echoed back anymore, so there's no fallback match to
        # fall to — position is now the ONLY path. A count mismatch
        # (model skipped/added an entry) means we can't trust alignment
        # at all; fail soft, same as any other gloss failure.
        print(f"[gloss] code count ({len(codes)}) != snippet count ({len(snippets)}) for {label_for_log!r} — glosses skipped", file=sys.stderr)
        return {}
    result = {}
    for snip, code in zip(snippets, codes):
        tag = _TAG_CODES.get(code)
        if tag:
            result[snip["link"]] = {"tag": tag}
    return result


def generate_glosses(place_label: str, city: str, snippets: list[dict], client: anthropic.Anthropic | None = None) -> dict[str, dict]:
    """Synchronous single-call path — used by the legacy hand-picked
    PLACES refresh (patterns/collect.py's run()). The real-volume seeding
    path (run_seeder_on_picked) uses generate_glosses_batch instead."""
    if not snippets:
        return {}
    client = client or anthropic.Anthropic()
    params = build_gloss_params(place_label, city, snippets)
    # Explicit timeout — the SDK default lets a transient 429/overload
    # retry-with-backoff silently for minutes (observed live: a 20-minute
    # stall on one call during the Mumbai seeding run, no error raised).
    # Scaled with max_tokens (not flat) since a real large-snippet-count
    # group legitimately needs more generation time than a small one —
    # a flat cap was tried first and caused false timeouts on exactly the
    # groups that needed more, not less, time. 40 tok/s assumed (2x
    # safety margin below the ~86 tok/s measured live) plus 15s fixed
    # overhead for connection setup + prompt processing.
    call_timeout = 15.0 + params["max_tokens"] / 40.0
    response = client.with_options(timeout=call_timeout, max_retries=1).messages.create(**params)
    print(
        f"[gloss-usage] {place_label!r}: input={response.usage.input_tokens} output={response.usage.output_tokens}",
        file=sys.stderr,
    )
    return _parse_gloss_text(snippets, response.content[0].text, place_label)


def generate_glosses_batch(
    items: list[tuple[str, str, str, list[dict]]], client: anthropic.Anthropic | None = None,
) -> dict[str, dict[str, dict]]:
    """Batch path for real-volume seeding — items is a list of
    (custom_id, place_label, city, snippets). Submits ALL of them as ONE
    Anthropic Message Batch (50% cheaper than the sync API per Anthropic's
    own pricing, and this workload is a textbook fit: nothing here needs
    a real-time answer, a human reviews the result later regardless).
    Blocks until the batch finishes (Anthropic's own guidance: most
    batches complete in under an hour) — called from a background seeder
    script, never from a request a human is waiting on synchronously.

    Returns {custom_id: {link: {"tag": ...}}} — a group whose request
    errored/expired or whose response didn't parse just gets an empty
    dict, same fail-soft contract as the synchronous path (glosses are an
    aid, never load-bearing)."""
    import time
    from anthropic.types.messages.batch_create_params import Request
    from anthropic.types.message_create_params import MessageCreateParamsNonStreaming

    if not items:
        return {}
    client = client or anthropic.Anthropic()
    by_id = {custom_id: (place_label, snippets) for custom_id, place_label, _city, snippets in items}

    requests = [
        Request(
            custom_id=custom_id,
            params=MessageCreateParamsNonStreaming(**build_gloss_params(place_label, city, snippets)),
        )
        for custom_id, place_label, city, snippets in items
        if snippets  # a group with zero snippets has nothing to classify — don't submit an empty request
    ]
    if not requests:
        return {}

    batch = client.messages.batches.create(requests=requests)
    print(f"[gloss-batch] submitted {len(requests)} requests as batch {batch.id}", file=sys.stderr)

    poll_interval = 15.0
    while True:
        batch = client.messages.batches.retrieve(batch.id)
        print(f"[gloss-batch] {batch.id} status={batch.processing_status} "
              f"counts={batch.request_counts}", file=sys.stderr)
        if batch.processing_status == "ended":
            break
        time.sleep(poll_interval)
        poll_interval = min(poll_interval * 1.3, 60.0)  # back off gently, this can take a while

    results: dict[str, dict[str, dict]] = {}
    for item in client.messages.batches.results(batch.id):
        place_label, snippets = by_id.get(item.custom_id, (item.custom_id, []))
        outcome = item.result
        if outcome.type != "succeeded":
            print(f"[gloss-batch] {item.custom_id} ({place_label!r}) did not succeed: {outcome.type}", file=sys.stderr)
            results[item.custom_id] = {}
            continue
        text = outcome.message.content[0].text
        results[item.custom_id] = _parse_gloss_text(snippets, text, place_label)
    return results

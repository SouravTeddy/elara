# Content curation rules — patterns / viral discovery

Policy decisions made during review, not derivable from the code alone.
Keep this current as rules change; code comments point back here rather
than re-explaining the policy inline.

## 1. Recurring patterns never duplicate a live pin

Enforced in code (`patterns/match.py` + `patterns/collect.py`,
`find_existing_pattern`): seeding a picked recurring-pattern theme checks
`city_patterns` by `match_key` (city + normalized place/theme label)
before inserting. A match updates the existing row (`has_new_episode` /
`needs_rereview`) instead of creating a second pin.

## 2. Viral-moment duplicates against an already-live viral pin get flagged, not auto-merged

There's no production table for viral content yet — live viral pins are
hand-pasted into `prototype/index.html`. `patterns/live_viral.py` parses
that file and `review_server.py`'s `/api/discovery` endpoint flags any
pending viral theme that looks like something already live (link overlap,
or same-neighborhood label overlap) with a `⚠ Possible duplicate of live
pin` badge on the review card. This is advisory only — the human decides
to Skip it or treat it as new evidence to merge into the existing pin by
hand. No automatic merge.

## 3. A picked viral moment wins over a regular news pin for the same event

If a viral moment is picked and it covers the same real-world event as an
existing regular-category pin (news / crime / traffic / business / civic
/ protest in `city_events`), **remove the news pin and keep only the
viral pin.** Rationale: for the same underlying story, the viral
treatment drives more engagement than a plain news pin, so there's no
reason to keep both on the map.

- The *pick* is the one manual decision in this rule — picking a theme is
  still an explicit human click, same as every other theme. But once
  picked, the news-pin removal itself is **automatic**, not a reviewed
  step: `patterns/news_overlap.py`'s `find_overlapping_news_events()` runs
  inside `POST /api/discovery/{id}/pick`, matches `city_events` rows by
  canonical `source_url` or (same-neighborhood only) headline word-overlap
  against the theme's label, and deletes every match immediately. The
  review page shows an alert listing what got removed so it's visible,
  never silent, but there's no separate confirmation step before deletion.

## 4. Don't stack redundant place-name mentions in the pattern callout

A neighborhood-scoped pattern (place_label *is* the neighborhood, e.g. the
HSR garbage pattern) reads repetitive in a way a landmark-scoped one (place_
label is a specific place inside a neighborhood, e.g. "Agara Lake") never
did: the map already labels the neighborhood, `synthesize.py`'s headline
formula always leads with "[Place]", and the frame separately always opens
with the subject name too (both required — see rule there) — for a
neighborhood-scoped pattern, every one of those independently says the same
string, e.g. "HSR Layout" shown 4 times across one open-to-sheet flow.

- Fix applied at the UI layer, not by changing the synthesis prompt: the
  callout's location line (`renderPatternCallout` in `prototype/index.html`)
  only shows `{location} · {category}` when the headline's own leading place
  name is actually *different* from the location it would otherwise state —
  true for landmark-scoped patterns (new information), false for
  neighborhood-scoped ones (the map label and the headline already said it).
  When redundant, the callout shows just the category.
- The map's neighborhood label and the headline/frame copy are left alone —
  those aren't the redundant part on their own, they only compound with the
  callout's *separate* restatement of the same name.
- Known gap, not yet addressed: the full sheet still shows the same headline
  text as the callout (expected — same story, progressive disclosure) and
  the frame still opens with the place name per `synthesize.py`'s own rule.
  If a future pattern still reads as repetitive after this fix, the next
  lever is softening the frame's opening (e.g. a pronoun/implicit subject)
  rather than suppressing more UI — not done here since the frame is also
  relied on to stand alone (e.g. in share previews) without the headline
  next to it for context.

## 5. Cross-type duplicates: a story shouldn't surface as both a pattern and a viral moment

Every dedup check built before this one (`_find_existing_theme`,
`group_duplicate_themes`) is scoped to ONE `theme_type` at a time —
recurring-pattern discovery only ever checks against other recurring-pattern
themes, viral discovery only against other viral themes. Nothing checked
whether the SAME real-world story got independently surfaced by both: a
recurring civic issue (e.g. HSR garbage dumping) and one specific clip of it
going viral are a realistic way for this to happen, not a hypothetical.

- `patterns/match.py`'s `find_cross_type_duplicate(theme, other_type_themes)`
  checks a theme against the *other* `theme_type`'s current batch (same
  city+neighborhood, link-overlap first then word-overlap ≥0.5 — same
  heuristic as rules 2/3, for consistency). Wired into `/api/discovery` in
  `review_server.py`, runs for every theme regardless of its own type.
- Advisory only, like rule 2 — surfaces a `⚠ Also surfaced as a recurring
  pattern/viral moment: "..."` flag on the review card. No auto-merge, no
  auto-block. The human decides: these can legitimately be two different,
  independent facts (a neighborhood with a recurring issue that *also* had
  an unrelated viral moment), so this is a flag to check, not an error to
  silently resolve.
- Verified with a synthetic test (not just "it ran without crashing"):
  confirmed it catches a shared-link case, a reworded-but-same-story case
  (word overlap only, no shared link), and correctly returns no match for a
  genuinely unrelated story in the same neighborhood.

## 6. A later discovery run can "rediscover" an already-live pattern under a new name

`_find_existing_theme`'s exact `match_key` check has no status filter (so
it *can* find an already-`seeded` theme), but when it does, the update only
touches that `city_discovery_themes` row's own fields — it never reaches the
live `city_patterns` row, and the row's `status` stays `'seeded'`, invisible
to the review page forever. Worse: `_find_existing_theme`'s fuzzy fallback
explicitly excludes `'seeded'` rows, so a theme reworded between discovery
runs (confirmed to happen) skips both checks entirely and can seed as a
**second, separate `city_patterns` row for the same real story** — `find_
existing_pattern`'s own dedup at seed time is also label-based, so it can't
catch this either once the wording has drifted.

- `patterns/match.py`'s `find_live_pattern_duplicate(theme, city_patterns_rows)`
  checks a recurring_pattern theme against every existing `city_patterns`
  row (any status) for the same city+neighborhood — link-overlap first,
  then word-overlap ≥0.5 on `place_label` with the `, <neighborhood>` suffix
  stripped (confirmed necessary: the real HSR garbage case scored 0.44 with
  the suffix included, 0.57 without — the suffix alone was enough to drop it
  under threshold). Wired into `/api/discovery`, flags `⚠ Looks like new
  evidence for the live pattern: "..." — re-seed that one instead of picking
  this as new`. Advisory only, same as every other rule here.
- **A link-overlap floor was added here that rules 2/3/5 don't have**, found
  by testing this rule against the real Bangalore batch, not synthetic data:
  a general multi-topic Reddit thread ("demographic change in HSR") was
  cited by both an existing rental-cost pattern and a genuinely unrelated
  new "Pollution and noise concerns" theme. Word overlap was only 0.125 (one
  shared word, "and") but pure link-overlap treated it as a hard match
  anyway, and produced two more false positives from the same thread before
  the fix. A single Instagram clip or one-topic article really is a reliable
  identity signal; a long multi-topic forum thread is not — link matches now
  also require ≥0.2 word overlap on top. Rules 2/3/5 share the same
  underlying assumption (pure link-overlap = hard identity) and have not
  been re-audited against this specific failure mode yet — worth doing
  before trusting them against a large multi-neighborhood batch the way
  this rule just was.

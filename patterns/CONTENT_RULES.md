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

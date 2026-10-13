# Retention read-guard — spec (not yet implemented)

Status: **spec only, held for the combined push with other in-progress feature work. No code written yet.**

## Problem

`crawler/retention.py` is supposed to delete every `city_events` row older than
2 days (`_MAX_AGE_DAYS = 2`), via `prune_stale_events`, scheduled daily
(`main.py:116-123`). It isn't working.

Confirmed directly against production (2026-10-13):
- 880 total rows across all 7 cities.
- 339 of them (38.5%) are older than the 2-day cutoff.
- Oldest row found: 36 days old.

Ruled out:
- **Not a stale-deploy problem.** The fix for this exact symptom was already
  committed once (`3e2fb16`, "Fix retention prune silently failing on its
  scheduled runs," 2026-09-19) and is confirmed live in the current production
  deployment (`1bd5279`, deployed 2026-10-09 — downstream of `3e2fb16`).
- **Not a logic bug in the delete query itself.** The `3e2fb16` fix was
  manually verified at the time (210 stale rows existed, deleted cleanly).
  `crawler/retention.py` hasn't changed since.

Working hypothesis (unconfirmed): `main.py`'s `lifespan` registers 9
scheduled jobs (7 city crawls + `prune_stale_events` + `sync_user_status`)
all with `next_run_time=datetime.now()` on every process start/restart —
all firing at once. `BackgroundScheduler`'s default misfire handling can
silently skip a job that doesn't get its turn in time (logs
`EVENT_JOB_MISSED`, no exception). Not confirmed — would need longer log
retention than available via `railway logs` (500-line buffer, doesn't span
a full day) to see a MISSED event fire. Worth checking via the Railway
dashboard's fuller log history before spending more time on root-causing
the scheduler itself.

## Fix (not yet written)

Don't make the user-facing guarantee depend on the delete job working.
Add a read-side filter as a second, independent safeguard:

- `GET /city-feed` (`main.py:248`) — exclude rows where `fetched_at` is
  older than 2 days, at query time, regardless of what's actually sitting
  in the table.
- Open question: should `_fetch_story` / `GET /s/{story_id}` (the
  share-preview lookup, `main.py:269-291`) apply the same cutoff? A share
  link is an explicit permalink someone sent, not a discovery-feed item —
  arguably fine to keep resolving even if the story has aged past 2 days.
  Needs a decision before implementing, not just applying the same filter
  everywhere by default.

This guarantees "nothing older than 2 days is ever shown" independent of
whether `prune_stale_events` succeeds on any given day. The delete job
should still be fixed separately (storage hygiene, and it's tied to the
original Play Store "static content" rejection noted in
`crawler/retention.py`'s own docstring) — but stops being the single point
of failure for what users actually see.

## Not in scope here

Root-causing the scheduler misfire hypothesis to certainty. That's a
separate, lower-urgency investigation (needs production log access this
session doesn't have) — the read-guard above makes it non-blocking for the
user-facing requirement regardless of the outcome.

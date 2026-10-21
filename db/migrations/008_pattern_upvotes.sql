-- Adds upvote support for pattern pins. Mirrors the existing share_news /
-- x_follow_claim convention exactly (001_atomic_share_dedup.sql,
-- 004_add_x_follow_claim_dedup.sql): dedup is a partial unique index on
-- app_events, not a check-then-insert race, so "one upvote per (device,
-- pattern), ever" is enforced atomically by Postgres itself. Also covers
-- share_pattern the same way, reusing share_news's +10 semantics but
-- scoped to a pattern_id instead of a story_id.
--
-- Run this once in the Supabase SQL editor (Project -> SQL Editor).

ALTER TABLE city_patterns ADD COLUMN IF NOT EXISTS upvotes integer NOT NULL DEFAULT 0;

ALTER TABLE app_events ADD COLUMN IF NOT EXISTS pattern_id uuid;

CREATE UNIQUE INDEX IF NOT EXISTS app_events_pattern_upvote_unique
ON app_events (device_id, pattern_id)
WHERE event_type = 'pattern_upvote';

CREATE UNIQUE INDEX IF NOT EXISTS app_events_share_pattern_unique
ON app_events (device_id, pattern_id)
WHERE event_type = 'share_pattern';

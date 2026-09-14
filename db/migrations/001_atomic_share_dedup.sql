-- Fixes a real points-farming exploit: the old share_news dedup was a
-- check-then-insert race (SELECT "already shared?" then conditionally
-- INSERT), not atomic. Confirmed via 10 truly concurrent share requests
-- for the same device+story, all returning "ok" instead of 9 being
-- correctly rejected. A partial unique index makes "one share_news per
-- (device, story)" enforced by Postgres itself — no request can ever
-- race past it, concurrent or not.
--
-- Run this once in the Supabase SQL editor (Project -> SQL Editor).

ALTER TABLE app_events ADD COLUMN IF NOT EXISTS story_id uuid;

-- Backfill from existing metadata so already-shared stories aren't
-- silently re-shareable after this migration.
UPDATE app_events
SET story_id = (metadata->>'story_id')::uuid
WHERE event_type = 'share_news' AND metadata->>'story_id' IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS app_events_share_news_unique
ON app_events (device_id, story_id)
WHERE event_type = 'share_news';

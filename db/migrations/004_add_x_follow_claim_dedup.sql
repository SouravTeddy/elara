-- Enforces "one X-follow points claim per device, ever" the same way
-- 001_atomic_share_dedup.sql enforces one share_news per (device, story):
-- a partial unique index on app_events, so a claim is atomic at the
-- database level, not a racy check-then-insert in application code.
--
-- Run this once in the Supabase SQL editor (Project -> SQL Editor).

CREATE UNIQUE INDEX IF NOT EXISTS app_events_x_follow_claim_unique
ON app_events (device_id)
WHERE event_type = 'x_follow_claim';

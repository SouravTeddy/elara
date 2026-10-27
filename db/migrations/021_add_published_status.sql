-- Adds 'published' as a valid city_discovery_themes.status value — the
-- viral-pipeline equivalent of 'seeded' for patterns: a picked viral
-- theme that's been written to live_viral_pins (see
-- patterns/live_feed.py's publish_new_viral) and should drop out of the
-- review queue, same as a seeded pattern already does. Caught live: with
-- no 'published' status, publish_new_viral has nothing to flip a theme
-- to once it's live, so the review page's "All" tab kept counting
-- already-decided, already-live viral picks forever.
ALTER TABLE city_discovery_themes DROP CONSTRAINT city_discovery_themes_status_check;
ALTER TABLE city_discovery_themes ADD CONSTRAINT city_discovery_themes_status_check
  CHECK (status IN ('new', 'picked', 'skipped', 'seeded', 'published'));

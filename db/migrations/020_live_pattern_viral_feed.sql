-- Live-feed architecture for pattern/viral pins — replaces the static
-- JS-array-baked-into-the-bundle approach (prototype/index.html's
-- REAL_EXTRA_PINS/PATTERN_DATA) with tables the app reads live, same as
-- city_events already works for regular news. See session discussion:
-- content baked into the mobile bundle needed a new store version for
-- every update, which doesn't scale against a 2x/week viral cadence.

-- Patterns already live in city_patterns/city_pattern_episodes — no new
-- table needed, just a marker for "this one has been published to the
-- live map" (distinct from 'approved', which only means synthesis is
-- allowed to run on it — publishing is a separate, later decision, same
-- as today's manual populate_patterns.py step, now automatic).
ALTER TABLE city_patterns ADD COLUMN IF NOT EXISTS published_pin_id TEXT;
CREATE INDEX IF NOT EXISTS idx_city_patterns_published
  ON city_patterns (city, published_pin_id)
  WHERE published_pin_id IS NOT NULL;

-- Viral has no live-serving table yet (city_discovery_themes is
-- pipeline-internal — review-stage shape, not meant for public serving).
-- This is the new one, shaped to match what's already hand-populated
-- into REAL_EXTRA_PINS today (city/neighborhood/lat/lng/headline/
-- subtitle/source_name/sources/badge_tag).
CREATE TABLE IF NOT EXISTS live_viral_pins (
  id TEXT PRIMARY KEY,
  city TEXT NOT NULL,
  neighborhood TEXT,
  lat DOUBLE PRECISION NOT NULL,
  lng DOUBLE PRECISION NOT NULL,
  headline TEXT NOT NULL,
  subtitle TEXT NOT NULL,
  source_name TEXT NOT NULL,
  sources JSONB NOT NULL DEFAULT '[]'::jsonb,
  badge_tag TEXT,
  source_theme_id UUID REFERENCES city_discovery_themes(id),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_live_viral_pins_city ON live_viral_pins (city);

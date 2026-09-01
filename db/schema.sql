-- Run manually against the Elara Supabase project. Not auto-applied by any
-- code in this repo.

create table if not exists city_events (
  id uuid primary key default gen_random_uuid(),
  city text not null,
  neighborhood text, -- gazetteer id, e.g. "lalbagh" (not a display name)
  category text not null,
  headline text not null,
  subtitle text not null,
  source_url text not null,
  source_name text,
  event_time timestamptz,
  fetched_at timestamptz not null default now(),
  confidence text not null,
  source_language text not null default 'English',
  dedupe_key text not null unique,
  -- Map topic-filter tags (art/food/money/tech/sports/festivals/politics),
  -- independent of `category` above. Zero or more per item — an item shows
  -- on the map for any topic a user has selected. Populated by the
  -- extraction prompt in crawler/extract_events.py and crawler/extract_news.py.
  topics text[] not null default '{}'
);

-- Table may already exist in production without `topics` — this backfills
-- the column on an existing table since `create table if not exists` above
-- is a no-op there.
alter table city_events add column if not exists topics text[] not null default '{}';

create index if not exists idx_city_events_city on city_events (city);
create index if not exists idx_city_events_fetched_at on city_events (fetched_at);
create index if not exists idx_city_events_topics on city_events using gin (topics);

-- ---------------------------------------------------------------------
-- Usage tracking. The app is no-login, so there's no auth.users row to
-- key off of — device_id is a random UUID the frontend generates once and
-- keeps in localStorage (see ELARA_DEVICE_ID_KEY in prototype/index.html),
-- same pattern as the existing elara_points/elara_unlocked_count keys.
-- ---------------------------------------------------------------------

-- One row per device: current standing, kept up to date on every point
-- award / city unlock rather than derived by replaying app_events, so a
-- dashboard can read it directly without aggregating the log every time.
create table if not exists app_users (
  device_id uuid primary key,
  points int not null default 0,
  unlocked_count int not null default 0,
  city text, -- last known active city, e.g. "bangalore"
  first_seen timestamptz not null default now(),
  last_seen timestamptz not null default now()
);

-- Append-only event log — one row per tracked action (point_earned,
-- feedback_click, about_us_click, city_unlock, pin_read, ...). Deliberately
-- open-ended (event_type + jsonb metadata) rather than a fixed set of
-- counter columns, so a new event type never needs a schema change, just a
-- new event_type value from the frontend.
create table if not exists app_events (
  id uuid primary key default gen_random_uuid(),
  device_id uuid not null references app_users (device_id),
  event_type text not null,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);

create index if not exists idx_app_events_device_id on app_events (device_id);
create index if not exists idx_app_events_event_type on app_events (event_type);
create index if not exists idx_app_events_created_at on app_events (created_at);

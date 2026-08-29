-- Run manually against the Sthan Supabase project. Not auto-applied by any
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
  dedupe_key text not null unique
);

create index if not exists idx_city_events_city on city_events (city);
create index if not exists idx_city_events_fetched_at on city_events (fetched_at);

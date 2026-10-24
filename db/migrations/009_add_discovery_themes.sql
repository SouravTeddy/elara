-- Discovery stage, upstream of city_patterns. city_patterns assumes a human
-- already named a specific place worth tracking (e.g. "Agara Lake") and
-- only ever confirms/builds a timeline for it. This table is for the step
-- before that exists: a broad search per city surfaces what people are
-- actually talking about right now (news, forums, Reddit, YouTube, blogs —
-- whatever a broad Google-style search naturally returns, not restricted to
-- any one platform), clustered into named candidate themes for a human to
-- sort through. Picking a theme here is what turns it into a real
-- city_patterns row — see patterns/discover.py and the review server's
-- "Run Seeder on Picked Themes" action.
--
-- Run this once in the Supabase SQL editor (Project -> SQL Editor).

create table if not exists city_discovery_themes (
  id uuid primary key default gen_random_uuid(),
  city text not null,
  theme_label text not null, -- short human-readable name, e.g. "Civic Infrastructure & Potholes"
  theme_summary text not null, -- the one-paragraph description a human reads to decide pick/skip
  match_key text not null, -- compute_match_key(city, theme_label) — same convention as city_patterns, dedupes across weekly runs

  -- Raw search results that fed this theme (title/link/snippet/domain),
  -- kept for the reviewer to check the actual sources behind a theme name
  -- before deciding, same audit-trail role raw_snippets plays on
  -- city_patterns.
  source_results jsonb not null default '[]'::jsonb,

  status text not null default 'new'
    check (status in ('new', 'picked', 'skipped', 'seeded')),
  -- Set once "Run Seeder on Picked Themes" has actually turned this theme
  -- into a city_patterns row — prevents re-running the (costed) seeder
  -- step on the same theme twice. Points at the resulting pattern so the
  -- review page can link straight to it.
  seeded_pattern_id uuid references city_patterns (id),

  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists idx_city_discovery_themes_city on city_discovery_themes (city);
create index if not exists idx_city_discovery_themes_status on city_discovery_themes (status);
create index if not exists idx_city_discovery_themes_match_key on city_discovery_themes (match_key);

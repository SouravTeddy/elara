-- city_discovery_themes was built city-level only (see 009). The pivot to
-- neighborhood-level discovery (starting with one pilot neighborhood, HSR
-- Layout) needs somewhere to record which neighborhood a theme came from,
-- and viral-moment discovery needs to be distinguishable from the
-- recurring-pattern-flavored discovery already running, since they're
-- reviewed and routed differently (a picked viral theme doesn't go
-- through collect_for_place() the way a picked recurring-pattern theme
-- does — it's a one-off story, not something to build a timeline for).
--
-- Run this once in the Supabase SQL editor (Project -> SQL Editor).

alter table city_discovery_themes add column if not exists neighborhood text;
alter table city_discovery_themes add column if not exists theme_type text
  not null default 'recurring_pattern'
  check (theme_type in ('recurring_pattern', 'viral_moment', 'local_flavor'));

create index if not exists idx_city_discovery_themes_theme_type on city_discovery_themes (theme_type);

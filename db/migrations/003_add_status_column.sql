-- Adds a status column so app_users itself reads clean for investor review,
-- without needing a separate report. There's no OS-level uninstall signal
-- available (would require push-notification device tokens, which this app
-- doesn't have) — status is the standard proxy instead: 'active' if seen in
-- the last 30 days, 'dormant' otherwise. Kept current going forward by
-- main.py (sets 'active' on every check-in) and a daily scheduled sweep
-- (crawler/user_status.py) that flips stale rows to 'dormant'.
ALTER TABLE app_users ADD COLUMN IF NOT EXISTS status text;

-- Backfill existing rows immediately so the column isn't blank for the 130
-- rows that already exist — same 30-day cutoff the ongoing sweep uses.
UPDATE app_users
SET status = CASE
  WHEN last_seen >= now() - interval '30 days' THEN 'active'
  ELSE 'dormant'
END
WHERE status IS NULL;

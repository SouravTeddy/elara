-- Adds platform tracking to app_users (was never recorded at all before
-- this — no way to tell iOS from Android/web usage in the data).
ALTER TABLE app_users ADD COLUMN IF NOT EXISTS platform text;

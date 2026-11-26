BEGIN;
ALTER TABLE v2_steam_links ADD COLUMN IF NOT EXISTS profile_name text;
ALTER TABLE v2_steam_links ADD COLUMN IF NOT EXISTS avatar_url text;
COMMIT;

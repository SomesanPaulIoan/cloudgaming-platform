-- Immediate rollback is PCG_V2_QA=0. Preserve linked-account data unless a
-- reviewed removal is intended. The following is for an empty QA database only.
BEGIN;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM v2_steam_links) OR EXISTS (SELECT 1 FROM v2_favorites)
       OR EXISTS (SELECT 1 FROM v2_game_installations)
       OR EXISTS (SELECT 1 FROM v2_games WHERE state <> 'LICENSE_PENDING' OR rights_reference IS NOT NULL)
    THEN RAISE EXCEPTION 'v2 tables contain data; disable the flag and preserve them';
    END IF;
END $$;
DROP TABLE v2_favorites, v2_game_installations, v2_games,
           v2_steam_nonces, v2_steam_challenges, v2_steam_links;
COMMIT;

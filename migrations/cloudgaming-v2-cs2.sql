BEGIN;
INSERT INTO v2_games(app_id,title,description,genre,launcher,state,free_to_play,gamepad,cloud_saves)
VALUES (730,'Counter-Strike 2','Shooter tactic competitiv, gratuit pe Steam.','Shooter','steam','LICENSE_PENDING',true,NULL,NULL)
ON CONFLICT (app_id) DO NOTHING;
COMMIT;

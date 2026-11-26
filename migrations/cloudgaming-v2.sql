BEGIN;
CREATE TABLE IF NOT EXISTS v2_steam_links (
 account_id bigint PRIMARY KEY REFERENCES accounts ON DELETE CASCADE,
 steam_id text NOT NULL UNIQUE CHECK (steam_id ~ '^[0-9]{17}$'),
 linked_at timestamptz NOT NULL DEFAULT now(),
 library_status text CHECK (library_status IN ('visible','unavailable')),
 library_app_ids integer[] NOT NULL DEFAULT '{}',
 sync_requested_at timestamptz,
 synced_at timestamptz,
 sync_token uuid
);
CREATE TABLE IF NOT EXISTS v2_steam_challenges (
 token_hash text PRIMARY KEY,
 account_id bigint NOT NULL REFERENCES accounts ON DELETE CASCADE,
 login_hash text NOT NULL REFERENCES login_tokens ON DELETE CASCADE,
 expires_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS v2_steam_challenge_account ON v2_steam_challenges(account_id);
CREATE TABLE IF NOT EXISTS v2_steam_nonces (
 nonce text PRIMARY KEY,
 expires_at timestamptz NOT NULL
);
CREATE TABLE IF NOT EXISTS v2_games (
 app_id integer PRIMARY KEY CHECK (app_id > 0),
 title text NOT NULL,
 description text NOT NULL,
 genre text NOT NULL,
 launcher text NOT NULL CHECK (launcher IN ('steam','steam-rockstar')),
 state text NOT NULL CHECK (state IN ('AVAILABLE','TESTING','INSTALLING','UPDATING','MAINTENANCE','UNSUPPORTED','LICENSE_PENDING')),
 rights_reference text,
 validated_at timestamptz,
 image_url text,
 gamepad boolean,
 cloud_saves boolean,
 free_to_play boolean NOT NULL DEFAULT false,
 added_at timestamptz NOT NULL DEFAULT now(),
 CHECK (state <> 'AVAILABLE' OR (validated_at IS NOT NULL AND nullif(btrim(rights_reference),'') IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS v2_game_installations (
 app_id integer NOT NULL REFERENCES v2_games,
 rig text NOT NULL CHECK (rig IN ('rig1','rig2','rig3')),
 build text NOT NULL,
 state text NOT NULL CHECK (state IN ('READY','TESTING','INSTALLING','UPDATING','MAINTENANCE')),
 PRIMARY KEY (app_id,rig)
);
CREATE TABLE IF NOT EXISTS v2_favorites (
 account_id bigint REFERENCES accounts ON DELETE CASCADE,
 app_id integer REFERENCES v2_games ON DELETE CASCADE,
 PRIMARY KEY (account_id,app_id)
);
INSERT INTO v2_games(app_id,title,description,genre,launcher,state) VALUES
 (3240220,'GTA V Enhanced','Ediția Enhanced pentru Windows.','Lume deschisă','steam-rockstar','LICENSE_PENDING'),
 (271590,'GTA V Legacy','Ediția Legacy pentru Windows.','Lume deschisă','steam-rockstar','LICENSE_PENDING')
ON CONFLICT DO NOTHING;
COMMIT;

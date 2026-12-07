CREATE TABLE IF NOT EXISTS session_invites (
    token_hash text PRIMARY KEY CHECK (token_hash ~ '^[0-9a-f]{64}$'),
    account_id integer NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    game_app_id integer NOT NULL,
    rig text NOT NULL CHECK (rig IN ('rig1', 'rig2', 'rig3', 'rig4')),
    gpu text NOT NULL,
    duration_seconds integer NOT NULL CHECK (duration_seconds BETWEEN 1800 AND 14400),
    expires_at timestamptz NOT NULL,
    consumed_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX IF NOT EXISTS session_invites_expiry
    ON session_invites(expires_at)
    WHERE consumed_at IS NULL;

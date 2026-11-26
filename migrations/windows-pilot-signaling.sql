BEGIN;

CREATE TABLE IF NOT EXISTS v2_windows_pilot_signal (
    seat smallint PRIMARY KEY CHECK (seat = 1),
    session_id uuid NOT NULL UNIQUE,
    account_id bigint NOT NULL REFERENCES accounts,
    generation integer NOT NULL DEFAULT 1 CHECK (generation > 0),
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz,
    released_at timestamptz,
    offer text CHECK (octet_length(offer) <= 65536),
    answer text CHECK (octet_length(answer) <= 65536),
    CHECK (answer IS NULL OR offer IS NOT NULL)
);

COMMIT;

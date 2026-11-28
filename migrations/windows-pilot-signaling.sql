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

ALTER TABLE v2_windows_pilot_signal
    ADD COLUMN IF NOT EXISTS media_profile text NOT NULL DEFAULT 'synchronized';

ALTER TABLE v2_windows_pilot_signal
    DROP CONSTRAINT IF EXISTS v2_windows_pilot_signal_media_profile_check,
    ADD CONSTRAINT v2_windows_pilot_signal_media_profile_check
    CHECK (media_profile IN ('golden-performance', 'synchronized', 'video-only', 'separate', 'audio-10ms'));

COMMIT;

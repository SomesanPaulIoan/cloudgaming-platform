BEGIN;
CREATE TABLE IF NOT EXISTS v2_windows_pilot_input (
    session_id uuid NOT NULL REFERENCES v2_windows_pilot_signal(session_id) ON DELETE CASCADE ON UPDATE CASCADE,
    generation integer NOT NULL,
    sequence bigint NOT NULL,
    updated_at timestamptz NOT NULL,
    keys integer[] NOT NULL,
    buttons integer NOT NULL,
    dx integer NOT NULL,
    dy integer NOT NULL,
    PRIMARY KEY(session_id, generation)
);
COMMIT;

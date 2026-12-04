CREATE TABLE IF NOT EXISTS session_stream_telemetry (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    session_id uuid NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    sampled_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    metrics jsonb NOT NULL
);

CREATE INDEX IF NOT EXISTS session_stream_telemetry_session_time
 ON session_stream_telemetry(session_id, sampled_at DESC);

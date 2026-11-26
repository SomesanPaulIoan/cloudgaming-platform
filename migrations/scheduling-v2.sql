-- Additive rollout. Check existing overlaps and obtain approval before deploying.
ALTER TABLE gpu_bookings ADD COLUMN IF NOT EXISTS game_app_id integer;
ALTER TABLE gpu_bookings ADD COLUMN IF NOT EXISTS released_at timestamptz;
ALTER TABLE gpu_bookings ADD COLUMN IF NOT EXISTS flexible boolean NOT NULL DEFAULT false;
ALTER TABLE gpu_bookings ADD COLUMN IF NOT EXISTS request_payload jsonb;
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS protected_until timestamptz;
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS planned_seconds integer;
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS start_request_id uuid;
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS start_request_payload jsonb;
ALTER TABLE browser_rigs ADD COLUMN IF NOT EXISTS equivalence_group text;
CREATE UNIQUE INDEX IF NOT EXISTS scheduling_start_request ON sessions(account_id,start_request_id)
    WHERE start_request_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS scheduling_booking_in_use ON sessions(booking_id)
    WHERE booking_id IS NOT NULL AND protected_until IS NOT NULL
        AND state NOT IN ('COMPLETED','FAILED');
CREATE INDEX IF NOT EXISTS scheduling_due ON gpu_bookings(starts_at)
    WHERE game_app_id IS NOT NULL AND released_at IS NULL;
CREATE TABLE IF NOT EXISTS session_extensions (
    session_id uuid NOT NULL REFERENCES sessions,
    request_id uuid NOT NULL,
    seconds integer NOT NULL CHECK (seconds BETWEEN 1800 AND 14400 AND seconds % 1800 = 0),
    ends_at timestamptz NOT NULL,
    PRIMARY KEY(session_id,request_id)
);
CREATE TABLE IF NOT EXISTS booking_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    booking_id uuid NOT NULL REFERENCES gpu_bookings,
    event text NOT NULL,
    at timestamptz NOT NULL DEFAULT clock_timestamp(),
    detail text
);

CREATE OR REPLACE VIEW session_access_deadline AS
SELECT s.id,
    CASE WHEN s.booking_id IS NOT NULL THEN least(booked.ends_at, booked.released_at)
         ELSE least(s.protected_until, limits.wallet_until, limits.reservation_until)
    END AS paid_until,
    booked.starts_at AS access_from,
    s.protected_until,
    limits.wallet_until,
    limits.reservation_until
FROM sessions s LEFT JOIN gpu_bookings booked ON booked.id=s.booking_id
CROSS JOIN LATERAL (
    SELECT s.ready_at + coalesce((SELECT sum(l.delta)*interval '1 second'
                      FROM ledger l WHERE l.account_id=s.account_id), interval '0 seconds') AS wallet_until,
      (SELECT min(b.starts_at) - CASE WHEN s.protected_until IS NULL AND b.game_app_id IS NULL
                        THEN interval '10 minutes' ELSE interval '5 minutes' END
       FROM gpu_bookings b
       WHERE b.rig=s.rig AND b.released_at IS NULL AND b.ends_at>s.requested_at
       GROUP BY (b.game_app_id IS NULL) ORDER BY 1 LIMIT 1) AS reservation_until
) limits;

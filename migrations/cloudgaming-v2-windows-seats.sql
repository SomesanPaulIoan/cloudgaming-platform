BEGIN;
CREATE TABLE IF NOT EXISTS v2_windows_seats (
 rig text NOT NULL CHECK (rig='rig2'),
 slot text NOT NULL CHECK (slot='01'),
 mode text NOT NULL CHECK (mode IN ('COLD_READY','IDLE_MINING','PREPARING_GAME','GAMING','CLEANUP','MAINTENANCE','FAILED')),
 revision bigint NOT NULL DEFAULT 0 CHECK (revision>=0),
 session_owner uuid,
 changed_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY (rig,slot),
 CHECK (mode IN ('FAILED','CLEANUP') OR (session_owner IS NOT NULL) = (mode IN ('PREPARING_GAME','GAMING')))
);
CREATE TABLE IF NOT EXISTS v2_windows_seat_events (
 rig text NOT NULL,
 slot text NOT NULL,
 revision bigint NOT NULL,
 from_mode text NOT NULL,
 to_mode text NOT NULL,
 session_owner uuid,
 observed_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY (rig,slot,revision),
 FOREIGN KEY (rig,slot) REFERENCES v2_windows_seats
);
INSERT INTO v2_windows_seats(rig,slot,mode) VALUES ('rig2','01','COLD_READY')
ON CONFLICT DO NOTHING;
COMMIT;

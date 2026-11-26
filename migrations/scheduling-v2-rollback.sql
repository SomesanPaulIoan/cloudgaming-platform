-- Run after disabling new admission and draining planned sessions/bookings.
-- Keep all accounting and audit records, including columns added by V2.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM gpu_bookings WHERE game_app_id IS NOT NULL
               AND released_at IS NULL AND ends_at>clock_timestamp())
        OR EXISTS (SELECT 1 FROM sessions WHERE protected_until IS NOT NULL
                   AND state NOT IN ('FAILED','COMPLETED')) THEN
        RAISE EXCEPTION 'Drain scheduling-v2 reservations and sessions before rollback';
    END IF;
END $$;

CREATE OR REPLACE VIEW session_access_deadline AS
SELECT s.id, CASE WHEN s.booking_id IS NOT NULL THEN least(booked.ends_at,booked.released_at)
    ELSE least(s.ready_at + coalesce((SELECT sum(l.delta)*interval '1 second'
                    FROM ledger l WHERE l.account_id=s.account_id), interval '0 seconds'),
      (SELECT min(b.starts_at)-interval '10 minutes' FROM gpu_bookings b
       WHERE b.rig=s.rig AND b.released_at IS NULL AND b.ends_at>s.requested_at))
  END AS paid_until,
    booked.starts_at AS access_from,
    s.protected_until,
    NULL::timestamptz AS wallet_until,
    NULL::timestamptz AS reservation_until
FROM sessions s LEFT JOIN gpu_bookings booked ON booked.id=s.booking_id;

ALTER TABLE gpu_bookings DROP CONSTRAINT IF EXISTS scheduling_no_rig_overlap;
ALTER TABLE gpu_bookings DROP CONSTRAINT IF EXISTS scheduling_no_account_overlap;
DROP INDEX IF EXISTS scheduling_active_rig;

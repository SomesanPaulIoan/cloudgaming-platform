-- Each rig has a single active-session slot. Protect every booking on that rig.
CREATE OR REPLACE VIEW session_access_deadline AS
SELECT s.id, CASE WHEN s.booking_id IS NOT NULL THEN booked.ends_at
    ELSE least(s.ready_at + coalesce((SELECT sum(l.delta)*interval '1 second'
                    FROM ledger l WHERE l.account_id=s.account_id), interval '0 seconds'),
      (SELECT min(b.starts_at)-interval '10 minutes' FROM gpu_bookings b
       WHERE b.rig=s.rig AND b.ends_at>s.requested_at))
  END AS paid_until
FROM sessions s LEFT JOIN gpu_bookings booked ON booked.id=s.booking_id;


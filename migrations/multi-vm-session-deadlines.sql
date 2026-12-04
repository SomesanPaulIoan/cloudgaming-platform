BEGIN;
SET LOCAL lock_timeout = '5s';

CREATE OR REPLACE VIEW session_access_deadline AS
SELECT s.id,
    CASE WHEN s.qa_entitlement_account IS NOT NULL
         THEN least(s.protected_until, limits.reservation_until, qa.expires_at, qa.disabled_at)
         WHEN s.booking_id IS NOT NULL THEN least(booked.ends_at, booked.released_at)
         ELSE least(s.protected_until, limits.wallet_until, limits.reservation_until)
    END AS paid_until,
    booked.starts_at AS access_from,
    s.protected_until,
    limits.wallet_until,
    limits.reservation_until
FROM sessions s LEFT JOIN gpu_bookings booked ON booked.id=s.booking_id
LEFT JOIN qa_session_entitlements qa ON qa.account_id=s.qa_entitlement_account
CROSS JOIN LATERAL (
    SELECT s.ready_at + coalesce((SELECT sum(l.delta)*interval '1 second'
                      FROM ledger l WHERE l.account_id=s.account_id), interval '0 seconds') AS wallet_until,
      (SELECT min(b.starts_at) - CASE WHEN s.protected_until IS NULL AND b.game_app_id IS NULL
                        THEN interval '10 minutes' ELSE interval '5 minutes' END
       FROM gpu_bookings b
       WHERE b.rig=s.rig AND b.released_at IS NULL AND b.ends_at>s.requested_at
         AND (s.gpu IS NULL OR b.gpu IS NULL OR b.gpu=s.gpu OR NOT EXISTS (
             SELECT 1 FROM multi_vm_admission_policy p WHERE p.singleton AND s.rig=ANY(p.rigs)))
       GROUP BY (b.game_app_id IS NULL) ORDER BY 1 LIMIT 1) AS reservation_until
) limits;
COMMIT;

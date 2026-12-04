BEGIN;

ALTER TABLE accounts ADD COLUMN IF NOT EXISTS access_status text NOT NULL DEFAULT 'PENDING'
    CHECK (access_status IN ('PENDING','APPROVED','SUSPENDED','REJECTED'));
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS access_decided_at timestamptz;
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS access_decided_by bigint REFERENCES accounts;
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS access_reason text;

CREATE TABLE IF NOT EXISTS account_access_status_audit (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    account_id bigint NOT NULL REFERENCES accounts ON DELETE CASCADE,
    previous_status text,
    status text NOT NULL,
    reason text NOT NULL,
    decided_by bigint REFERENCES accounts,
    decided_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS account_access_status_audit_account
    ON account_access_status_audit(account_id, decided_at DESC);

CREATE TABLE IF NOT EXISTS account_access_status_bootstrap (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    applied_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE IF NOT EXISTS account_approved_notifications (
    account_id bigint PRIMARY KEY REFERENCES accounts ON DELETE CASCADE,
    queued_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    next_attempt_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    attempts integer NOT NULL DEFAULT 0,
    sent_at timestamptz
);
CREATE INDEX IF NOT EXISTS account_approved_notifications_due
 ON account_approved_notifications(next_attempt_at) WHERE sent_at IS NULL;

-- Existing admins and explicitly approved requests are the only historical
-- accounts approved automatically. All other accounts remain fail-closed.
WITH bootstrap AS (
    INSERT INTO account_access_status_bootstrap(singleton)
    VALUES (true)
    ON CONFLICT DO NOTHING
    RETURNING true
), eligible AS (
    SELECT a.id
    FROM accounts a
    WHERE (a.admin OR EXISTS (
        SELECT 1 FROM account_access_requests r
        WHERE r.account_id=a.id AND r.approved_at IS NOT NULL
    ))
), updated AS (
    UPDATE accounts a
    SET access_status='APPROVED',
        access_decided_at=clock_timestamp(),
        access_decided_by=NULL,
        access_reason='Migrare inițială: administrator sau cerere aprobată'
    FROM eligible e
    WHERE a.id=e.id AND EXISTS (SELECT 1 FROM bootstrap)
    RETURNING a.id,a.access_status
)
INSERT INTO account_access_status_audit(account_id,previous_status,status,reason)
SELECT id,'PENDING',access_status,'Migrare inițială fail-closed' FROM updated;

COMMIT;

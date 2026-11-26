BEGIN;
SET LOCAL lock_timeout = '3s';
ALTER TABLE commerce_invoices
    ADD COLUMN IF NOT EXISTS email_state text NOT NULL DEFAULT 'PENDING'
        CHECK (email_state IN ('PENDING','SENDING','SENT','REVIEW')),
    ADD COLUMN IF NOT EXISTS email_claimed_at timestamptz,
    ADD COLUMN IF NOT EXISTS emailed_at timestamptz,
    ADD COLUMN IF NOT EXISTS email_next_attempt timestamptz NOT NULL DEFAULT now();
COMMIT;

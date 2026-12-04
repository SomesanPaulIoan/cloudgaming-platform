BEGIN;
SET LOCAL lock_timeout = '3s';
ALTER TABLE windows_customer_streams ADD COLUMN IF NOT EXISTS launch_requested boolean NOT NULL DEFAULT false;
ALTER TABLE windows_customer_streams DROP CONSTRAINT IF EXISTS windows_customer_streams_phase_check;
ALTER TABLE windows_customer_streams ADD CONSTRAINT windows_customer_streams_phase_check
    CHECK (phase IN ('auth','game','lobby'));
COMMIT;

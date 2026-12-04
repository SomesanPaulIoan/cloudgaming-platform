BEGIN;
SET LOCAL lock_timeout = '3s';
ALTER TABLE commerce_invoices
  ADD COLUMN IF NOT EXISTS invoice_next_attempt timestamptz NOT NULL DEFAULT now();
COMMIT;

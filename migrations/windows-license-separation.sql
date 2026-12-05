BEGIN;

ALTER TABLE windows_catalog_slots
    ADD COLUMN IF NOT EXISTS windows_licensed boolean,
    ADD COLUMN IF NOT EXISTS license_code text,
    ADD COLUMN IF NOT EXISTS license_edition text,
    ADD COLUMN IF NOT EXISTS license_status integer,
    ADD COLUMN IF NOT EXISTS license_grace_minutes integer,
    ADD COLUMN IF NOT EXISTS license_checked_at timestamptz;

COMMIT;

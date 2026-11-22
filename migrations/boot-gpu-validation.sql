ALTER TABLE browser_rigs
 ADD COLUMN IF NOT EXISTS boot_passthrough_validated boolean NOT NULL DEFAULT false;

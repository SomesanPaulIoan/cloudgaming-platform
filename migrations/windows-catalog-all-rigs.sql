BEGIN;

CREATE TABLE IF NOT EXISTS windows_catalog_slots (
  rig text NOT NULL,
  gpu text NOT NULL,
  state text NOT NULL CHECK (state IN ('idle','busy','fault')),
  apps integer[] NOT NULL DEFAULT ARRAY[3240220,730],
  detail text,
  last_seen timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (rig,gpu)
);

ALTER TABLE windows_catalog_slots
  ADD COLUMN IF NOT EXISTS apps integer[] NOT NULL DEFAULT ARRAY[3240220,730];

COMMIT;

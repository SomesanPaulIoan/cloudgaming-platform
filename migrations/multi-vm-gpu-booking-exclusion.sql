-- Install the per-GPU invariant before changing any per-rig admission policy.
-- Existing unreleased bookings are validated by PostgreSQL.
BEGIN;

CREATE EXTENSION IF NOT EXISTS btree_gist;

ALTER TABLE gpu_bookings ADD CONSTRAINT scheduling_no_gpu_overlap
    EXCLUDE USING gist (
        rig WITH =,
        gpu WITH =,
        tstzrange(starts_at, ends_at, '[)') WITH &&
    )
    WHERE (released_at IS NULL);

COMMIT;

-- Apply after scheduling-v2-exclusion.sql and multi-vm-gpu-booking-exclusion.sql.
-- The controller must keep per-rig admission enabled for the other rigs.
BEGIN;
SET LOCAL lock_timeout = '5s';

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT FROM pg_constraint
        WHERE conrelid = 'gpu_bookings'::regclass
          AND conname = 'scheduling_no_gpu_overlap' AND contype = 'x' AND convalidated
    ) THEN
        RAISE EXCEPTION 'Per-GPU booking exclusion must be installed first';
    END IF;
END;
$$;

ALTER TABLE gpu_bookings DROP CONSTRAINT scheduling_no_rig_overlap;
ALTER TABLE gpu_bookings ADD CONSTRAINT scheduling_no_rig_overlap
    EXCLUDE USING gist (rig WITH =, tstzrange(starts_at, ends_at, '[)') WITH &&)
    WHERE (released_at IS NULL AND rig <> 'rig4');

DROP INDEX scheduling_active_rig;
CREATE UNIQUE INDEX scheduling_active_rig ON sessions(rig)
    WHERE rig IS NOT NULL AND rig <> 'rig4' AND state NOT IN ('COMPLETED','FAILED');

COMMIT;

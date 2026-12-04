-- Drain and stop multi-VM admission on Rig 4 before applying this rollback.
-- Existing rows are checked atomically. Conflicts abort without changing data.
BEGIN;
SET LOCAL lock_timeout = '5s';

ALTER TABLE gpu_bookings DROP CONSTRAINT scheduling_no_rig_overlap;
ALTER TABLE gpu_bookings ADD CONSTRAINT scheduling_no_rig_overlap
    EXCLUDE USING gist (rig WITH =, tstzrange(starts_at, ends_at, '[)') WITH &&)
    WHERE (released_at IS NULL);

DROP INDEX scheduling_active_rig;
CREATE UNIQUE INDEX scheduling_active_rig ON sessions(rig)
    WHERE rig IS NOT NULL AND state NOT IN ('COMPLETED','FAILED');

COMMIT;

-- Optional second gate. Requires permission for btree_gist and a quiet maintenance window.
-- PostgreSQL rejects this migration if unreleased historical rows overlap.
CREATE EXTENSION IF NOT EXISTS btree_gist;
ALTER TABLE gpu_bookings ADD CONSTRAINT scheduling_no_rig_overlap
    EXCLUDE USING gist (rig WITH =, tstzrange(starts_at, ends_at, '[)') WITH &&)
    WHERE (released_at IS NULL);
ALTER TABLE gpu_bookings ADD CONSTRAINT scheduling_no_account_overlap
    EXCLUDE USING gist (account_id WITH =, tstzrange(starts_at, ends_at, '[)') WITH &&)
    WHERE (released_at IS NULL);

-- Enforce the current one-VM worker contract even for callers outside the scheduler.
-- Operators must check current assigned rows before enabling.
CREATE UNIQUE INDEX IF NOT EXISTS scheduling_active_rig ON sessions(rig)
    WHERE rig IS NOT NULL AND state NOT IN ('COMPLETED','FAILED');

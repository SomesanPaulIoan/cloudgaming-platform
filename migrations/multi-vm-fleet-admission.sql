-- Apply after multi-vm-rig4-admission.sql. Run the function as the schema
-- owner, with the affected rigs drained and controller admission withdrawn.
BEGIN;
SET LOCAL lock_timeout = '5s';

CREATE TABLE multi_vm_admission_policy (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    rigs text[] NOT NULL
);
INSERT INTO multi_vm_admission_policy(rigs) VALUES (ARRAY['rig4']);
REVOKE ALL ON multi_vm_admission_policy FROM PUBLIC;

CREATE FUNCTION set_multi_vm_admission(selected text[]) RETURNS void
LANGUAGE plpgsql
SET search_path FROM CURRENT
AS $$
DECLARE
    prior text[];
BEGIN
    IF selected IS NULL OR EXISTS (
        SELECT FROM unnest(selected) AS slot(rig)
        WHERE slot.rig IS NULL OR slot.rig NOT IN ('rig1','rig2','rig3','rig4')
    ) OR cardinality(selected) <> (SELECT count(DISTINCT rig) FROM unnest(selected) AS slot(rig))
    THEN
        RAISE EXCEPTION 'Invalid multi-VM rig selection';
    END IF;

    PERFORM set_config('lock_timeout', '5s', true);
    LOCK TABLE sessions, gpu_bookings IN ACCESS EXCLUSIVE MODE;
    SELECT rigs INTO STRICT prior FROM multi_vm_admission_policy WHERE singleton FOR UPDATE;
    IF selected @> prior AND prior @> selected THEN
        RETURN;
    END IF;
    IF EXISTS (
        SELECT FROM sessions
        WHERE (rig = ANY(selected)) <> (rig = ANY(prior))
          AND state NOT IN ('FAILED','COMPLETED')
    ) THEN
        RAISE EXCEPTION 'Drain affected rigs before changing admission policy';
    END IF;

    IF NOT EXISTS (
        SELECT FROM pg_constraint WHERE conrelid = 'gpu_bookings'::regclass
        AND conname = 'scheduling_no_gpu_overlap' AND contype = 'x' AND convalidated
    ) OR NOT EXISTS (
        SELECT FROM pg_constraint WHERE conrelid = 'gpu_bookings'::regclass
        AND conname = 'scheduling_no_account_overlap' AND contype = 'x' AND convalidated
    ) OR NOT EXISTS (
        SELECT FROM pg_index WHERE indrelid = 'sessions'::regclass
        AND indexrelid = 'gpu_active'::regclass AND indisunique AND indisvalid
    ) OR NOT EXISTS (
        SELECT FROM pg_index WHERE indrelid = 'sessions'::regclass
        AND indexrelid = 'account_active'::regclass AND indisunique AND indisvalid
    ) THEN
        RAISE EXCEPTION 'GPU and account protections must be installed first';
    END IF;

    ALTER TABLE gpu_bookings DROP CONSTRAINT scheduling_no_rig_overlap;
    EXECUTE format(
        'ALTER TABLE gpu_bookings ADD CONSTRAINT scheduling_no_rig_overlap
         EXCLUDE USING gist (rig WITH =, tstzrange(starts_at, ends_at, ''[)'') WITH &&)
         WHERE (released_at IS NULL AND rig <> ALL (%L::text[]))', selected);
    DROP INDEX scheduling_active_rig;
    EXECUTE format(
        'CREATE UNIQUE INDEX scheduling_active_rig ON sessions(rig)
         WHERE rig IS NOT NULL AND rig <> ALL (%L::text[])
         AND state NOT IN (''COMPLETED'',''FAILED'')', selected);
    UPDATE multi_vm_admission_policy SET rigs = selected WHERE singleton;
END;
$$;
REVOKE ALL ON FUNCTION set_multi_vm_admission(text[]) FROM PUBLIC;
COMMIT;

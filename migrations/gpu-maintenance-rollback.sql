BEGIN;
SET LOCAL lock_timeout = '3s';

LOCK TABLE browser_rigs IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM browser_rigs WHERE maintenance_owner IS NOT NULL) THEN
        RAISE EXCEPTION 'Release all maintenance holds after hardware verification first';
    END IF;
END
$$;
DROP TRIGGER guard_gpu_session ON sessions;
DROP TRIGGER guard_gpu_booking ON gpu_bookings;
DROP TRIGGER mask_gpu_maintenance ON browser_rigs;
DROP FUNCTION guard_gpu_maintenance();
DROP FUNCTION mask_gpu_maintenance();
DROP FUNCTION acquire_gpu_maintenance(text,text,uuid);
DROP FUNCTION release_gpu_maintenance(text,text,uuid);
ALTER TABLE browser_rigs DROP COLUMN maintenance_owner;
COMMIT;

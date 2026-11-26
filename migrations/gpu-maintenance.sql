BEGIN;
SET LOCAL lock_timeout = '3s';

ALTER TABLE browser_rigs ADD COLUMN IF NOT EXISTS maintenance_owner uuid;

CREATE FUNCTION mask_gpu_maintenance() RETURNS trigger
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
    IF NEW.maintenance_owner IS NOT NULL THEN
        NEW.available := false;
    END IF;
    RETURN NEW;
END
$$;
CREATE TRIGGER mask_gpu_maintenance BEFORE UPDATE ON browser_rigs
FOR EACH ROW EXECUTE FUNCTION mask_gpu_maintenance();

CREATE FUNCTION guard_gpu_maintenance() RETURNS trigger
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
DECLARE
    device record;
BEGIN
    IF TG_TABLE_NAME = 'sessions' THEN
        IF NEW.state IN ('FAILED', 'COMPLETED') OR NEW.rig IS NULL THEN
            RETURN NEW;
        END IF;
    ELSE
        IF NEW.released_at IS NOT NULL OR NEW.ends_at <= clock_timestamp() THEN
            RETURN NEW;
        END IF;
    END IF;

    -- Lock the slot row even when it is not in maintenance. A rig-scoped
    -- legacy session conflicts with every held GPU on that rig.
    FOR device IN SELECT maintenance_owner FROM browser_rigs
        WHERE rig = NEW.rig AND (NEW.gpu IS NULL OR gpu = NEW.gpu)
        ORDER BY gpu FOR NO KEY UPDATE
    LOOP
        IF device.maintenance_owner IS NOT NULL THEN
            RAISE EXCEPTION USING ERRCODE = '23P01',
                CONSTRAINT = 'gpu_maintenance_exclusive',
                MESSAGE = 'GPU is reserved for maintenance';
        END IF;
    END LOOP;
    RETURN NEW;
END
$$;

CREATE TRIGGER guard_gpu_session BEFORE INSERT OR UPDATE OF rig, gpu, state ON sessions
FOR EACH ROW EXECUTE FUNCTION guard_gpu_maintenance();
CREATE TRIGGER guard_gpu_booking BEFORE INSERT OR UPDATE OF rig, gpu, released_at, ends_at ON gpu_bookings
FOR EACH ROW EXECUTE FUNCTION guard_gpu_maintenance();

CREATE FUNCTION acquire_gpu_maintenance(target_rig text, target_gpu text, owner_token uuid)
RETURNS boolean LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
DECLARE
    current_owner uuid;
BEGIN
    IF owner_token IS NULL OR current_setting('transaction_isolation') <> 'read committed' THEN
        RAISE EXCEPTION 'A maintenance owner and READ COMMITTED transaction are required';
    END IF;
    SELECT maintenance_owner INTO STRICT current_owner FROM browser_rigs
      WHERE rig = target_rig AND gpu = target_gpu FOR UPDATE;
    IF current_owner IS NOT NULL THEN
        RETURN current_owner = owner_token;
    END IF;
    IF EXISTS (
        SELECT FROM sessions WHERE rig = target_rig AND (gpu = target_gpu OR gpu IS NULL)
        AND state NOT IN ('FAILED','COMPLETED')
    ) OR EXISTS (
        SELECT FROM gpu_bookings WHERE rig = target_rig AND gpu = target_gpu
        AND released_at IS NULL AND ends_at > clock_timestamp()
    ) THEN
        RETURN false;
    END IF;
    UPDATE browser_rigs SET maintenance_owner = owner_token, available = false
      WHERE rig = target_rig AND gpu = target_gpu;
    RETURN true;
END
$$;

CREATE FUNCTION release_gpu_maintenance(target_rig text, target_gpu text, owner_token uuid)
RETURNS boolean LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
    UPDATE browser_rigs SET maintenance_owner = NULL, available = false
      WHERE rig = target_rig AND gpu = target_gpu AND maintenance_owner = owner_token;
    RETURN FOUND;
END
$$;
REVOKE ALL ON FUNCTION acquire_gpu_maintenance(text,text,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION release_gpu_maintenance(text,text,uuid) FROM PUBLIC;
COMMIT;

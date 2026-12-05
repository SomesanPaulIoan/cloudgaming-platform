BEGIN;
SET LOCAL lock_timeout = '3s';

ALTER TABLE windows_customer_streams
    ALTER CONSTRAINT windows_customer_streams_session_id_fkey DEFERRABLE INITIALLY DEFERRED;
ALTER TABLE browser_rigs ADD COLUMN IF NOT EXISTS windows_catalog boolean NOT NULL DEFAULT false;

CREATE OR REPLACE FUNCTION guard_gpu_maintenance() RETURNS trigger
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
DECLARE
    device record;
    windows_lease boolean := false;
BEGIN
    IF TG_TABLE_NAME = 'sessions' THEN
        IF NEW.state IN ('FAILED', 'COMPLETED') OR NEW.rig IS NULL THEN
            RETURN NEW;
        END IF;
        IF NEW.gpu IS NOT NULL AND NEW.game_app_id IN (
                271590, 3240220, 730, 990080, 1091500, 1174180) THEN
            IF TG_OP = 'INSERT' THEN
                windows_lease := true;
            ELSE
                windows_lease := NEW.rig = OLD.rig AND NEW.gpu = OLD.gpu;
            END IF;
            windows_lease := windows_lease AND EXISTS (
                SELECT FROM windows_customer_streams WHERE session_id = NEW.id
            );
        END IF;
    ELSE
        IF NEW.released_at IS NOT NULL OR NEW.ends_at <= clock_timestamp() THEN
            RETURN NEW;
        END IF;
    END IF;

    -- Lock the slot row even when it is not in maintenance. A rig-scoped
    -- legacy session conflicts with every held GPU on that rig.
    FOR device IN SELECT maintenance_owner, windows_catalog FROM browser_rigs
        WHERE rig = NEW.rig AND (NEW.gpu IS NULL OR gpu = NEW.gpu)
        ORDER BY gpu FOR NO KEY UPDATE
    LOOP
        IF device.maintenance_owner IS NOT NULL AND NOT (windows_lease AND device.windows_catalog) THEN
            RAISE EXCEPTION USING ERRCODE = '23P01',
                CONSTRAINT = 'gpu_maintenance_exclusive',
                MESSAGE = 'GPU is reserved for maintenance';
        END IF;
    END LOOP;
    RETURN NEW;
END
$$;

COMMIT;

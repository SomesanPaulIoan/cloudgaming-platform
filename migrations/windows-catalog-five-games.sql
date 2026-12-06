BEGIN;
SET LOCAL lock_timeout = '3s';

CREATE OR REPLACE FUNCTION guard_gpu_maintenance()
RETURNS trigger
LANGUAGE plpgsql
SET search_path TO '$user', 'public'
AS $function$
DECLARE
    device record;
    windows_lease boolean := false;
BEGIN
    IF TG_TABLE_NAME = 'sessions' THEN
        IF NEW.state IN ('FAILED', 'COMPLETED') OR NEW.rig IS NULL THEN
            RETURN NEW;
        END IF;
        IF NEW.gpu IS NOT NULL AND NEW.game_app_id IN (
                271590, 3240220, 730, 990080, 1091500, 1174180,
                570, 2357570, 578080, 236390, 230410) THEN
            -- windows_customer_streams is inserted after its parent session.
            -- On INSERT, the catalog title itself identifies the dedicated
            -- Windows lease; later updates still require the stream row.
            windows_lease := TG_OP = 'INSERT' OR EXISTS (
                SELECT FROM windows_customer_streams WHERE session_id = NEW.id
            );
        END IF;
    ELSE
        IF NEW.released_at IS NOT NULL OR NEW.ends_at <= clock_timestamp() THEN
            RETURN NEW;
        END IF;
    END IF;

    FOR device IN SELECT maintenance_owner, windows_catalog FROM browser_rigs
        WHERE rig = NEW.rig AND (NEW.gpu IS NULL OR gpu = NEW.gpu)
        ORDER BY gpu FOR NO KEY UPDATE
    LOOP
        IF device.maintenance_owner IS NOT NULL
                AND NOT (windows_lease AND device.windows_catalog) THEN
            RAISE EXCEPTION USING ERRCODE = '23P01',
                CONSTRAINT = 'gpu_maintenance_exclusive',
                MESSAGE = 'GPU is reserved for maintenance';
        END IF;
    END LOOP;
    RETURN NEW;
END;
$function$;

COMMIT;

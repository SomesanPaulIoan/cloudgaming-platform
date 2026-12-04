BEGIN;
CREATE TABLE IF NOT EXISTS asset_health (
    asset_kind text NOT NULL CHECK (asset_kind IN ('GPU','VM')),
    asset_id text NOT NULL,
    rig text NOT NULL,
    state text NOT NULL CHECK (state IN
        ('AVAILABLE','RESERVED','PREPARING','IN_USE','DEGRADED','RECOVERING',
         'MAINTENANCE','QUARANTINED','OFFLINE')),
    reason text,
    observed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY(asset_kind,asset_id)
);
CREATE INDEX IF NOT EXISTS asset_health_state ON asset_health(state,rig);
COMMIT;

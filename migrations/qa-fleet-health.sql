BEGIN;
CREATE TABLE IF NOT EXISTS qa_fleet_health (
    rig text NOT NULL CHECK (rig IN ('rig1','rig2','rig3','rig4')),
    device text NOT NULL CHECK (device = 'host' OR device ~ '^GPU-[a-f0-9-]{36}$'),
    state text NOT NULL CHECK (state IN ('HEALTHY','DEGRADED','QUARANTINED','UNTESTED')),
    evidence text NOT NULL CHECK (length(evidence) BETWEEN 1 AND 512),
    measured_at timestamptz NOT NULL,
    valid_until timestamptz NOT NULL CHECK (valid_until > measured_at),
    PRIMARY KEY (rig,device)
);
COMMIT;

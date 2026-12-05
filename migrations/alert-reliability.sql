BEGIN;

CREATE TABLE IF NOT EXISTS alert_component_state (
    scope text PRIMARY KEY,
    component_kind text NOT NULL,
    rig text,
    status text NOT NULL DEFAULT 'HEALTHY'
        CHECK (status IN ('HEALTHY','SUSPECT','OPEN','RECOVERING','MAINTENANCE')),
    consecutive_failures integer NOT NULL DEFAULT 0,
    consecutive_successes integer NOT NULL DEFAULT 0,
    first_failure_at timestamptz,
    first_success_at timestamptz,
    last_failure_at timestamptz,
    last_success_at timestamptz,
    last_probe_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    suspect_since timestamptz,
    incident_id uuid REFERENCES incidents,
    last_incident_resolved_at timestamptz,
    flap_count integer NOT NULL DEFAULT 0,
    flap_window_started_at timestamptz,
    last_reminder_at timestamptz,
    evidence jsonb NOT NULL DEFAULT '{}'::jsonb,
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS alert_component_incident
 ON alert_component_state(incident_id);
ALTER TABLE alert_component_state ADD COLUMN IF NOT EXISTS first_success_at timestamptz;
ALTER TABLE alert_component_state ADD COLUMN IF NOT EXISTS last_incident_resolved_at timestamptz;
ALTER TABLE alert_component_state ADD COLUMN IF NOT EXISTS flap_count integer NOT NULL DEFAULT 0;
ALTER TABLE alert_component_state ADD COLUMN IF NOT EXISTS flap_window_started_at timestamptz;
ALTER TABLE alert_component_state ADD COLUMN IF NOT EXISTS last_reminder_at timestamptz;

CREATE TABLE IF NOT EXISTS system_heartbeats (
    name text PRIMARY KEY,
    first_seen_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    last_seen_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    detail jsonb NOT NULL DEFAULT '{}'::jsonb
);

CREATE TABLE IF NOT EXISTS alert_maintenance_window (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    scope text NOT NULL CHECK (
        scope = 'global' OR
        scope ~ '^rig:[a-z0-9-]+$' OR
        scope ~ '^slot:[a-z0-9-]+:GPU-[0-9a-f-]{36}$'),
    starts_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    ends_at timestamptz NOT NULL,
    reason text NOT NULL CHECK (length(reason) BETWEEN 3 AND 500),
    created_by bigint REFERENCES accounts,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK (ends_at > starts_at)
);
CREATE INDEX IF NOT EXISTS alert_maintenance_active
 ON alert_maintenance_window(scope, starts_at, ends_at);

CREATE TABLE IF NOT EXISTS alert_policy (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    heartbeat_timeout_seconds integer NOT NULL DEFAULT 60
        CHECK (heartbeat_timeout_seconds BETWEEN 20 AND 300),
    failure_grace_seconds integer NOT NULL DEFAULT 240
        CHECK (failure_grace_seconds BETWEEN 0 AND 3600),
    failure_sweeps integer NOT NULL DEFAULT 3
        CHECK (failure_sweeps BETWEEN 1 AND 12),
    recovery_grace_seconds integer NOT NULL DEFAULT 60
        CHECK (recovery_grace_seconds BETWEEN 0 AND 600),
    recovery_sweeps integer NOT NULL DEFAULT 3
        CHECK (recovery_sweeps BETWEEN 1 AND 12),
    reminder_seconds integer NOT NULL DEFAULT 3600
        CHECK (reminder_seconds BETWEEN 900 AND 86400),
    flap_window_seconds integer NOT NULL DEFAULT 1800
        CHECK (flap_window_seconds BETWEEN 300 AND 21600),
    startup_grace_seconds integer NOT NULL DEFAULT 180
        CHECK (startup_grace_seconds BETWEEN 0 AND 1800),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
INSERT INTO alert_policy(singleton) VALUES (true) ON CONFLICT DO NOTHING;
ALTER TABLE alert_policy
 DROP CONSTRAINT IF EXISTS alert_policy_failure_grace_seconds_check;
ALTER TABLE alert_policy
 ADD CONSTRAINT alert_policy_failure_grace_seconds_check
 CHECK (failure_grace_seconds BETWEEN 0 AND 3600);
CREATE TABLE IF NOT EXISTS alert_policy_audit (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    previous_value jsonb NOT NULL,
    new_value jsonb NOT NULL,
    changed_by bigint NOT NULL REFERENCES accounts,
    changed_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

ALTER TABLE incidents ADD COLUMN IF NOT EXISTS parent_incident_id uuid REFERENCES incidents;
ALTER TABLE incidents ADD COLUMN IF NOT EXISTS test_mode boolean NOT NULL DEFAULT false;
ALTER TABLE incidents ADD COLUMN IF NOT EXISTS last_reminded_at timestamptz;
CREATE INDEX IF NOT EXISTS incidents_parent
 ON incidents(parent_incident_id) WHERE parent_incident_id IS NOT NULL;

ALTER TABLE incident_notifications
 DROP CONSTRAINT IF EXISTS incident_notifications_event_check;
ALTER TABLE incident_notifications
 ADD CONSTRAINT incident_notifications_event_check
 CHECK (event IN ('OPENED','REMINDER','RESOLVED'));

COMMIT;

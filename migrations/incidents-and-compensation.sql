BEGIN;

CREATE TABLE IF NOT EXISTS incidents (
    id uuid PRIMARY KEY,
    opened_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    resolved_at timestamptz,
    severity text NOT NULL CHECK (severity IN ('INFO','WARNING','ERROR','CRITICAL')),
    status text NOT NULL CHECK (status IN ('OPEN','RECOVERING','RESOLVED')),
    category text NOT NULL,
    incident_key text NOT NULL UNIQUE,
    title text NOT NULL,
    summary text NOT NULL,
    rig text,
    gpu text,
    vm text,
    session_id uuid REFERENCES sessions,
    affected_users integer NOT NULL DEFAULT 0,
    interrupted_sessions integer NOT NULL DEFAULT 0,
    capacity_lost integer NOT NULL DEFAULT 0,
    capacity_remaining integer,
    refund_seconds bigint NOT NULL DEFAULT 0,
    bonus_seconds bigint NOT NULL DEFAULT 0,
    automated_actions text,
    recovery_attempts integer NOT NULL DEFAULT 0,
    recovery_result text,
    recommended_action text,
    evidence jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS incidents_status_opened ON incidents(status, opened_at DESC);

CREATE TABLE IF NOT EXISTS compensation_rules (
    code text PRIMARY KEY,
    cause_class text NOT NULL,
    description text NOT NULL,
    bonus_seconds integer NOT NULL CHECK (bonus_seconds BETWEEN 0 AND 14400),
    enabled boolean NOT NULL DEFAULT true,
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
INSERT INTO compensation_rules(code,cause_class,description,bonus_seconds)
VALUES
 ('SESSION_NOT_STARTED','PLATFORM','Sesiunea nu a devenit utilizabilă',3600),
 ('SESSION_PREMATURE_TECHNICAL','PLATFORM','Sesiune închisă prematur din cauză tehnică',3600),
 ('SESSION_PREMATURE_UNKNOWN','UNKNOWN','Sesiune închisă prematur, cauză necunoscută',3600),
 ('BOOKING_PLATFORM_FAILURE','PLATFORM','Rezervare neonorată din vina platformei',3600)
ON CONFLICT (code) DO NOTHING;

CREATE TABLE IF NOT EXISTS compensation_claims (
    id uuid PRIMARY KEY,
    incident_id uuid NOT NULL REFERENCES incidents,
    account_id bigint NOT NULL REFERENCES accounts,
    session_id uuid REFERENCES sessions,
    booking_id uuid REFERENCES gpu_bookings,
    rule_code text NOT NULL REFERENCES compensation_rules(code),
    cause_class text NOT NULL CHECK (cause_class IN ('PLATFORM','EXTERNAL','GAME','USER','UNKNOWN')),
    refund_seconds integer NOT NULL DEFAULT 0 CHECK (refund_seconds >= 0),
    bonus_seconds integer NOT NULL DEFAULT 0 CHECK (bonus_seconds >= 0),
    status text NOT NULL CHECK (status IN ('PROPOSED','APPROVED','POSTED','NOTIFIED','VOID')),
    reason text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    posted_at timestamptz,
    UNIQUE NULLS NOT DISTINCT (session_id, booking_id, account_id, rule_code)
);
CREATE INDEX IF NOT EXISTS compensation_claims_incident ON compensation_claims(incident_id, account_id);
CREATE TABLE IF NOT EXISTS compensation_rule_audit (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code text NOT NULL,
    previous_bonus_seconds integer NOT NULL,
    bonus_seconds integer NOT NULL,
    changed_by bigint NOT NULL REFERENCES accounts,
    changed_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

ALTER TABLE ledger ADD COLUMN IF NOT EXISTS funding_type text;
ALTER TABLE ledger ADD COLUMN IF NOT EXISTS incident_id uuid REFERENCES incidents;
ALTER TABLE ledger ADD COLUMN IF NOT EXISTS claim_id uuid REFERENCES compensation_claims;
CREATE INDEX IF NOT EXISTS ledger_claim ON ledger(claim_id);

CREATE TABLE IF NOT EXISTS compensation_notifications (
    claim_id uuid PRIMARY KEY REFERENCES compensation_claims ON DELETE CASCADE,
    queued_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    next_attempt_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    attempts integer NOT NULL DEFAULT 0,
    sent_at timestamptz
);
CREATE INDEX IF NOT EXISTS compensation_notifications_due
 ON compensation_notifications(next_attempt_at) WHERE sent_at IS NULL;

CREATE TABLE IF NOT EXISTS incident_notifications (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    incident_id uuid NOT NULL REFERENCES incidents,
    event text NOT NULL CHECK (event IN ('OPENED','RESOLVED')),
    queued_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    next_attempt_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    attempts integer NOT NULL DEFAULT 0,
    sent_at timestamptz,
    UNIQUE (incident_id, event)
);
CREATE INDEX IF NOT EXISTS incident_notifications_due
 ON incident_notifications(next_attempt_at) WHERE sent_at IS NULL;

COMMIT;

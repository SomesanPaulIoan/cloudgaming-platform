CREATE TABLE IF NOT EXISTS accounts (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 username text UNIQUE NOT NULL, password text NOT NULL,
 admin boolean NOT NULL DEFAULT false
);
CREATE TABLE IF NOT EXISTS login_tokens (
 token_hash text PRIMARY KEY, account_id bigint NOT NULL REFERENCES accounts,
 expires_at timestamptz NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
 id uuid PRIMARY KEY, account_id bigint NOT NULL REFERENCES accounts,
 rig text, gpu text, state text NOT NULL, reason text,
 requested_at timestamptz NOT NULL DEFAULT now(), ready_at timestamptz,
 ended_at timestamptz, billed integer NOT NULL DEFAULT 0,
 UNIQUE(account_id,id)
);
CREATE UNIQUE INDEX IF NOT EXISTS account_active ON sessions(account_id)
 WHERE state NOT IN ('COMPLETED','FAILED');
CREATE UNIQUE INDEX IF NOT EXISTS gpu_active ON sessions(rig,gpu)
 WHERE state NOT IN ('COMPLETED','FAILED') AND gpu IS NOT NULL;
CREATE TABLE IF NOT EXISTS events (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 session_id uuid NOT NULL REFERENCES sessions, state text NOT NULL, detail text,
 at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS ledger (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 account_id bigint NOT NULL REFERENCES accounts,
 delta integer NOT NULL CHECK(delta <> 0), kind text NOT NULL CHECK(kind IN
 ('CREDIT','SESSION','ADJUSTMENT','COMPENSATION','CORRECTION')),
 reason text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
 session_id uuid REFERENCES sessions, request_id uuid NOT NULL,
 UNIQUE(account_id,request_id), UNIQUE(session_id,kind)
);
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS charge_until timestamptz;
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS disconnect_deadline timestamptz;

CREATE TABLE IF NOT EXISTS browser_rigs (
 rig text NOT NULL,
 gpu text NOT NULL,
 available boolean NOT NULL DEFAULT false,
 heartbeat timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY (rig, gpu)
);
CREATE TABLE IF NOT EXISTS browser_streams (
 session_id uuid PRIMARY KEY REFERENCES sessions ON DELETE CASCADE,
 socket_id uuid,
 last_seen timestamptz
);
ALTER TABLE browser_streams ADD COLUMN IF NOT EXISTS transport text NOT NULL DEFAULT 'websocket'
    CHECK (transport IN ('websocket','webrtc'));
CREATE TABLE IF NOT EXISTS browser_grants (
 token_hash text PRIMARY KEY,
 session_id uuid NOT NULL REFERENCES browser_streams ON DELETE CASCADE,
 login_hash text NOT NULL REFERENCES login_tokens(token_hash) ON DELETE CASCADE,
 kind text NOT NULL CHECK (kind IN ('ticket','lease')),
 expires_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS browser_session_grants ON browser_grants(session_id);

ALTER TABLE accounts ADD COLUMN IF NOT EXISTS email text UNIQUE;
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS email_verified_at timestamptz;
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS terms_version text;
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS terms_accepted_at timestamptz;
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS created_at timestamptz NOT NULL DEFAULT now();
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS phone_number text;
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS access_state text NOT NULL DEFAULT 'APPROVED';
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS access_updated_at timestamptz NOT NULL DEFAULT now();
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS approved_at timestamptz;
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS approved_by bigint REFERENCES accounts(id);
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS rejected_at timestamptz;
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS rejected_by bigint REFERENCES accounts(id);
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS rejection_reason text;
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS suspended_at timestamptz;
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS suspended_by bigint REFERENCES accounts(id);
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS suspension_reason text;
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS access_status text NOT NULL DEFAULT 'PENDING'
    CHECK (access_status IN ('PENDING','APPROVED','SUSPENDED','REJECTED'));
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS access_decided_at timestamptz;
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS access_decided_by bigint REFERENCES accounts;
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS access_reason text;
CREATE TABLE IF NOT EXISTS account_access_status_audit (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    account_id bigint NOT NULL REFERENCES accounts ON DELETE CASCADE,
    previous_status text,
    status text NOT NULL,
    reason text NOT NULL,
    decided_by bigint REFERENCES accounts,
    decided_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS account_access_status_audit_account
    ON account_access_status_audit(account_id, decided_at DESC);
CREATE TABLE IF NOT EXISTS account_access_status_bootstrap (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    applied_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE IF NOT EXISTS account_email_verifications (
 account_id bigint PRIMARY KEY REFERENCES accounts ON DELETE CASCADE,
 token_hash text UNIQUE NOT NULL,
 expires_at timestamptz NOT NULL,
 sent_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS account_identities (
 provider text NOT NULL,
 subject text NOT NULL,
 account_id bigint NOT NULL REFERENCES accounts ON DELETE CASCADE,
 PRIMARY KEY(provider,subject),
 UNIQUE(account_id,provider)
);
CREATE TABLE IF NOT EXISTS contact_messages (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 email text NOT NULL,
 message text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS contact_email_created ON contact_messages(email, created_at);

ALTER TABLE sessions ADD COLUMN IF NOT EXISTS compute_profile text NOT NULL DEFAULT 'standard'
 CHECK (compute_profile IN ('standard','performance'));
CREATE INDEX IF NOT EXISTS session_event_order ON events(session_id,id);
CREATE TABLE IF NOT EXISTS public_login_limits (
 bucket text NOT NULL,
 period bigint NOT NULL,
 attempts integer NOT NULL,
 PRIMARY KEY (bucket,period)
);
ALTER TABLE browser_rigs ADD COLUMN IF NOT EXISTS performance_enabled boolean NOT NULL DEFAULT false;
ALTER TABLE browser_rigs ADD COLUMN IF NOT EXISTS windows_catalog boolean NOT NULL DEFAULT false;
ALTER TABLE browser_rigs ADD COLUMN IF NOT EXISTS maintenance_owner uuid;
ALTER TABLE browser_streams ADD COLUMN IF NOT EXISTS guest_disk_available bigint;
ALTER TABLE browser_streams ADD COLUMN IF NOT EXISTS guest_disk_checked_at timestamptz;

CREATE TABLE IF NOT EXISTS gpu_inventory (
 rig text NOT NULL,
 gpu text NOT NULL,
 pci_bdf text NOT NULL,
 model text NOT NULL,
 last_audited_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY (rig,gpu),
 UNIQUE (rig,pci_bdf)
);

ALTER TABLE gpu_inventory ADD COLUMN IF NOT EXISTS boot_vga boolean;
ALTER TABLE gpu_inventory ADD COLUMN IF NOT EXISTS iommu_group integer;
ALTER TABLE gpu_inventory ADD COLUMN IF NOT EXISTS temperature_c integer;
ALTER TABLE gpu_inventory ADD COLUMN IF NOT EXISTS power_w numeric;
ALTER TABLE gpu_inventory ADD COLUMN IF NOT EXISTS utilization_pct integer;

CREATE TABLE IF NOT EXISTS gpu_bookings (
 id uuid PRIMARY KEY,
 account_id bigint NOT NULL REFERENCES accounts,
 rig text NOT NULL,
 gpu text NOT NULL,
 starts_at timestamptz NOT NULL,
 ends_at timestamptz NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),
 FOREIGN KEY (rig,gpu) REFERENCES browser_rigs(rig,gpu),
 CHECK (ends_at>starts_at)
);
CREATE INDEX IF NOT EXISTS gpu_booking_window ON gpu_bookings(rig,gpu,starts_at,ends_at);
CREATE INDEX IF NOT EXISTS account_booking_window ON gpu_bookings(account_id,starts_at,ends_at);
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS booking_id uuid REFERENCES gpu_bookings;
CREATE TABLE IF NOT EXISTS game_library_builds (
 rig text NOT NULL, app_id integer NOT NULL, build text NOT NULL,
 physical_bytes bigint NOT NULL CHECK (physical_bytes>0),
 sha256 text NOT NULL, state text NOT NULL CHECK (state IN ('INSTALLED','READY')),
 PRIMARY KEY(rig,app_id,build)
);

CREATE TABLE IF NOT EXISTS catalog_titles (
 app_id integer PRIMARY KEY,
 state text NOT NULL CHECK (state IN
   ('INSTALLED','AUTHENTICATION_REQUIRED','TESTING','READY','INCOMPATIBLE')),
 commercial_authorized boolean NOT NULL DEFAULT false,
 free_to_play boolean NOT NULL DEFAULT false,
 cover_path text,
 updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE IF NOT EXISTS game_save_versions (
 id uuid PRIMARY KEY, account_id bigint NOT NULL REFERENCES accounts,
 app_id integer NOT NULL, session_id uuid REFERENCES sessions,
 parent_id uuid REFERENCES game_save_versions, build text NOT NULL, rig text NOT NULL,
 size_bytes bigint NOT NULL CHECK(size_bytes>0), sha256 text NOT NULL,
 status text NOT NULL CHECK(status IN ('COMMITTED','CONFLICT')),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS game_save_owner ON game_save_versions(account_id,app_id,created_at);
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS game_app_id integer;
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS download_hold_until timestamptz;
CREATE TABLE IF NOT EXISTS game_save_grants (
 token_hash text PRIMARY KEY, session_id uuid NOT NULL REFERENCES sessions,
 expires_at timestamptz NOT NULL
);
CREATE TABLE IF NOT EXISTS account_access_requests (
 account_id bigint PRIMARY KEY REFERENCES accounts ON DELETE CASCADE,
 message text NOT NULL CHECK (char_length(message) BETWEEN 1 AND 1000),
 requested_at timestamptz NOT NULL DEFAULT now(),
 approved_at timestamptz,
 approved_by bigint REFERENCES accounts
);
CREATE TABLE IF NOT EXISTS account_google_attempts (
 state_hash text PRIMARY KEY,
 nonce text NOT NULL,
 verifier text NOT NULL,
 message text,
 terms_version text,
 expires_at timestamptz NOT NULL DEFAULT now() + interval '10 minutes'
);
ALTER TABLE browser_rigs
 ADD COLUMN IF NOT EXISTS boot_passthrough_validated boolean NOT NULL DEFAULT false;
CREATE TABLE IF NOT EXISTS access_request_notifications (
 account_id bigint PRIMARY KEY REFERENCES account_access_requests(account_id) ON DELETE CASCADE,
 queued_at timestamptz NOT NULL DEFAULT now(),
 next_attempt_at timestamptz NOT NULL DEFAULT now(),
 attempts integer NOT NULL DEFAULT 0,
 sent_at timestamptz
);
CREATE INDEX IF NOT EXISTS access_request_notifications_due
 ON access_request_notifications (next_attempt_at) WHERE sent_at IS NULL;
CREATE TABLE IF NOT EXISTS account_approved_notifications (
    account_id bigint PRIMARY KEY REFERENCES accounts ON DELETE CASCADE,
    queued_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    next_attempt_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    attempts integer NOT NULL DEFAULT 0,
    sent_at timestamptz
);
CREATE INDEX IF NOT EXISTS account_approved_notifications_due
 ON account_approved_notifications(next_attempt_at) WHERE sent_at IS NULL;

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

CREATE TABLE IF NOT EXISTS waitlist_entries (
    id uuid PRIMARY KEY,
    account_id bigint NOT NULL REFERENCES accounts ON DELETE CASCADE,
    game_app_id integer NOT NULL,
    priority integer NOT NULL DEFAULT 0,
    status text NOT NULL DEFAULT 'WAITING'
        CHECK (status IN ('WAITING','OFFERED','EXPIRED','CANCELLED','STARTED')),
    rig text,
    gpu text,
    requested_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    offered_at timestamptz,
    offer_expires_at timestamptz,
    started_at timestamptz
);
ALTER TABLE waitlist_entries ALTER COLUMN status SET DEFAULT 'WAITING';
CREATE UNIQUE INDEX IF NOT EXISTS waitlist_one_active_per_account
 ON waitlist_entries(account_id) WHERE status IN ('WAITING','OFFERED');
CREATE INDEX IF NOT EXISTS waitlist_order
 ON waitlist_entries(game_app_id,priority DESC,requested_at,id)
 WHERE status='WAITING';
CREATE TABLE IF NOT EXISTS waitlist_notifications (
    entry_id uuid PRIMARY KEY REFERENCES waitlist_entries ON DELETE CASCADE,
    queued_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    next_attempt_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    attempts integer NOT NULL DEFAULT 0,
    sent_at timestamptz
);
CREATE INDEX IF NOT EXISTS waitlist_notifications_due
 ON waitlist_notifications(next_attempt_at) WHERE sent_at IS NULL;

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
CREATE OR REPLACE VIEW session_transition_timings AS
SELECT session_id,state,at,
       lag(at) OVER (PARTITION BY session_id ORDER BY id) AS previous_at,
       EXTRACT(epoch FROM at-lag(at) OVER (PARTITION BY session_id ORDER BY id))::double precision
           AS duration_seconds
FROM events;
-- Additive rollout. Check existing overlaps and obtain approval before deploying.
ALTER TABLE gpu_bookings ADD COLUMN IF NOT EXISTS game_app_id integer;
ALTER TABLE gpu_bookings ADD COLUMN IF NOT EXISTS released_at timestamptz;
ALTER TABLE gpu_bookings ADD COLUMN IF NOT EXISTS flexible boolean NOT NULL DEFAULT false;
ALTER TABLE gpu_bookings ADD COLUMN IF NOT EXISTS request_payload jsonb;
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS protected_until timestamptz;
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS planned_seconds integer;
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS start_request_id uuid;
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS start_request_payload jsonb;
ALTER TABLE browser_rigs ADD COLUMN IF NOT EXISTS equivalence_group text;
CREATE UNIQUE INDEX IF NOT EXISTS scheduling_start_request ON sessions(account_id,start_request_id)
    WHERE start_request_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS scheduling_booking_in_use ON sessions(booking_id)
    WHERE booking_id IS NOT NULL AND protected_until IS NOT NULL
        AND state NOT IN ('COMPLETED','FAILED');
CREATE INDEX IF NOT EXISTS scheduling_due ON gpu_bookings(starts_at)
    WHERE game_app_id IS NOT NULL AND released_at IS NULL;
CREATE TABLE IF NOT EXISTS session_extensions (
    session_id uuid NOT NULL REFERENCES sessions,
    request_id uuid NOT NULL,
    seconds integer NOT NULL CHECK (seconds BETWEEN 1800 AND 14400 AND seconds % 1800 = 0),
    ends_at timestamptz NOT NULL,
    PRIMARY KEY(session_id,request_id)
);
CREATE TABLE IF NOT EXISTS booking_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    booking_id uuid NOT NULL REFERENCES gpu_bookings,
    event text NOT NULL,
    at timestamptz NOT NULL DEFAULT clock_timestamp(),
    detail text
);

CREATE TABLE IF NOT EXISTS qa_session_entitlements (
    account_id bigint PRIMARY KEY REFERENCES accounts(id),
    expires_at timestamptz NOT NULL,
    remaining_starts integer NOT NULL CHECK (remaining_starts BETWEEN 0 AND 8),
    disabled_at timestamptz
);
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS qa_entitlement_account bigint
    REFERENCES qa_session_entitlements(account_id)
    CHECK (qa_entitlement_account IS NULL OR
           (qa_entitlement_account = account_id AND booking_id IS NULL));

-- Fleet installations manage this view with the scheduler migrations.
DO $bootstrap$
BEGIN
IF to_regclass('multi_vm_admission_policy') IS NULL THEN
CREATE OR REPLACE VIEW session_access_deadline AS
SELECT s.id,
    CASE WHEN s.qa_entitlement_account IS NOT NULL
         THEN least(s.protected_until, limits.reservation_until, qa.expires_at, qa.disabled_at)
         WHEN s.booking_id IS NOT NULL THEN least(booked.ends_at, booked.released_at)
         ELSE least(s.protected_until, limits.wallet_until, limits.reservation_until)
    END AS paid_until,
    booked.starts_at AS access_from,
    s.protected_until,
    limits.wallet_until,
    limits.reservation_until
FROM sessions s LEFT JOIN gpu_bookings booked ON booked.id=s.booking_id
LEFT JOIN qa_session_entitlements qa ON qa.account_id=s.qa_entitlement_account
CROSS JOIN LATERAL (
    SELECT s.ready_at + coalesce((SELECT sum(l.delta)*interval '1 second'
                      FROM ledger l WHERE l.account_id=s.account_id), interval '0 seconds') AS wallet_until,
      (SELECT min(b.starts_at) - CASE WHEN s.protected_until IS NULL AND b.game_app_id IS NULL
                        THEN interval '10 minutes' ELSE interval '5 minutes' END
       FROM gpu_bookings b
       WHERE b.rig=s.rig AND b.released_at IS NULL AND b.ends_at>s.requested_at
       GROUP BY (b.game_app_id IS NULL) ORDER BY 1 LIMIT 1) AS reservation_until
) limits;
END IF;
END;
$bootstrap$;
CREATE TABLE IF NOT EXISTS windows_customer_streams (
    session_id uuid PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE,
    candidate_ipv4 inet NOT NULL CHECK (family(candidate_ipv4)=4 AND masklen(candidate_ipv4)=32),
    lan boolean NOT NULL DEFAULT false,
    generation integer NOT NULL DEFAULT 1 CHECK (generation > 0),
    offer text,
    answer text,
    login_hash text,
    revoked_at timestamptz,
    CHECK (answer IS NULL OR offer IS NOT NULL),
    CHECK ((answer IS NULL) = (login_hash IS NULL)),
    CHECK (revoked_at IS NULL OR (offer IS NULL AND answer IS NULL))
);
CREATE TABLE IF NOT EXISTS session_stream_telemetry (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    session_id uuid NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    sampled_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    metrics jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS session_stream_telemetry_session_time
 ON session_stream_telemetry(session_id, sampled_at DESC);
CREATE TABLE IF NOT EXISTS windows_catalog_slots (
    rig text NOT NULL,
    gpu text NOT NULL,
    state text NOT NULL CHECK (state IN ('idle','busy','fault')),
    apps integer[] NOT NULL DEFAULT ARRAY[3240220,730],
    detail text,
    windows_licensed boolean,
    license_code text,
    license_edition text,
    license_status integer,
    license_grace_minutes integer,
    license_checked_at timestamptz,
    last_seen timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (rig,gpu)
);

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
                271590, 3240220, 730, 990080, 1091500, 1174180) THEN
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
        IF device.maintenance_owner IS NOT NULL AND NOT (windows_lease AND device.windows_catalog) THEN
            RAISE EXCEPTION USING ERRCODE = '23P01',
                CONSTRAINT = 'gpu_maintenance_exclusive',
                MESSAGE = 'GPU is reserved for maintenance';
        END IF;
    END LOOP;
    RETURN NEW;
END;
$function$;

DROP TRIGGER IF EXISTS guard_gpu_session ON sessions;
CREATE TRIGGER guard_gpu_session
 BEFORE INSERT OR UPDATE OF rig, gpu, state ON sessions
 FOR EACH ROW EXECUTE FUNCTION guard_gpu_maintenance();

DROP TRIGGER IF EXISTS guard_gpu_booking ON gpu_bookings;
CREATE TRIGGER guard_gpu_booking
 BEFORE INSERT OR UPDATE OF rig, gpu, released_at, ends_at ON gpu_bookings
 FOR EACH ROW EXECUTE FUNCTION guard_gpu_maintenance();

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
CREATE TABLE IF NOT EXISTS windows_catalog_slots (
    rig text NOT NULL,
    gpu text NOT NULL,
    state text NOT NULL CHECK (state IN ('idle','busy','fault')),
    apps integer[] NOT NULL DEFAULT ARRAY[3240220,730],
    detail text,
    last_seen timestamptz NOT NULL DEFAULT now(),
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
 state text NOT NULL CHECK (state IN ('INSTALLED','AUTHENTICATION_REQUIRED','TESTING','READY','INCOMPATIBLE','MAINTENANCE')),
 commercial_authorized boolean NOT NULL DEFAULT false,
 free_to_play boolean NOT NULL DEFAULT false,
 cover_path text,
 updated_at timestamptz NOT NULL DEFAULT now()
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
 message text CHECK (message IS NULL OR char_length(message) BETWEEN 1 AND 1000),
 requested_at timestamptz NOT NULL DEFAULT now(),
 approved_at timestamptz,
 approved_by bigint REFERENCES accounts,
 updated_at timestamptz NOT NULL DEFAULT now(),
 rejected_at timestamptz,
 rejected_by bigint REFERENCES accounts,
 rejection_reason text
);
CREATE TABLE IF NOT EXISTS platform_settings (
 singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
 beta_registration_mode boolean NOT NULL DEFAULT true,
 require_phone_number boolean NOT NULL DEFAULT true,
 require_manual_approval boolean NOT NULL DEFAULT true,
 enable_feedback_contact boolean NOT NULL DEFAULT true,
 updated_at timestamptz NOT NULL DEFAULT now(),
 updated_by bigint REFERENCES accounts(id)
);
INSERT INTO platform_settings(singleton) VALUES (true) ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS platform_settings_audit (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 actor_account_id bigint REFERENCES accounts(id),
 before_value jsonb NOT NULL,
 after_value jsonb NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS account_admin_audit (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 account_id bigint NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
 actor_account_id bigint NOT NULL REFERENCES accounts(id),
 action text NOT NULL CHECK (action IN ('APPROVE','REJECT','SUSPEND','RESTORE','RESEND_APPROVAL_EMAIL')),
 detail jsonb NOT NULL DEFAULT '{}'::jsonb,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS account_lifecycle_emails (
 account_id bigint NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
 kind text NOT NULL CHECK (kind IN ('APPROVAL','COMMERCIAL_WELCOME')),
 state text NOT NULL DEFAULT 'PENDING'
   CHECK (state IN ('PENDING','SENDING','SENT','REVIEW')),
 attempts integer NOT NULL DEFAULT 0,
 next_attempt_at timestamptz NOT NULL DEFAULT now(),
 claimed_at timestamptz,
 sent_at timestamptz,
 last_error text,
 created_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(account_id,kind)
);
CREATE INDEX IF NOT EXISTS account_lifecycle_emails_due
 ON account_lifecycle_emails(next_attempt_at)
 WHERE state IN ('PENDING','REVIEW');
CREATE TABLE IF NOT EXISTS account_wait_sessions (
 token_hash text PRIMARY KEY,
 account_id bigint NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
 expires_at timestamptz NOT NULL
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
    session_id uuid PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED,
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

ALTER TABLE windows_customer_streams ADD COLUMN IF NOT EXISTS phase text NOT NULL
    DEFAULT 'game' CHECK (phase IN ('auth','game','lobby'));

ALTER TABLE windows_customer_streams ADD COLUMN IF NOT EXISTS observed_frame boolean NOT NULL DEFAULT false;
ALTER TABLE windows_customer_streams ADD COLUMN IF NOT EXISTS retry_requested boolean NOT NULL DEFAULT false;
ALTER TABLE windows_customer_streams ADD COLUMN IF NOT EXISTS launch_requested boolean NOT NULL DEFAULT false;

-- Administrator-only Developer Full Access validation VM.
ALTER TABLE windows_catalog_slots
    DROP CONSTRAINT IF EXISTS windows_catalog_slots_policy_check;
ALTER TABLE windows_catalog_slots
    ADD CONSTRAINT windows_catalog_slots_policy_check
    CHECK (policy IN ('GAMING_AND_MINING','MINING_ONLY','MAINTENANCE','UNAVAILABLE','DEVELOPER'));

CREATE TABLE IF NOT EXISTS developer_vms (
    id uuid PRIMARY KEY,
    rig text NOT NULL,
    gpu text NOT NULL,
    owner_account_id bigint NOT NULL REFERENCES accounts(id),
    name text NOT NULL DEFAULT 'Developer Full Access',
    state text NOT NULL CHECK (state IN
        ('REQUESTED','STARTING','RUNNING','RESTARTING','STOPPING','STOPPED','FAILED')),
    lease_id uuid,
    generation integer NOT NULL DEFAULT 1 CHECK (generation > 0),
    candidate_ipv4 inet CHECK (candidate_ipv4 IS NULL OR
        (family(candidate_ipv4)=4 AND masklen(candidate_ipv4)=32)),
    lan boolean NOT NULL DEFAULT false,
    offer text,
    answer text,
    observed_frame boolean NOT NULL DEFAULT false,
    retry_requested boolean NOT NULL DEFAULT false,
    restart_requested boolean NOT NULL DEFAULT false,
    stop_requested boolean NOT NULL DEFAULT false,
    detail text,
    last_error text,
    metrics jsonb NOT NULL DEFAULT '{}'::jsonb,
    metrics_at timestamptz,
    started_at timestamptz,
    ready_at timestamptz,
    stopped_at timestamptz,
    last_seen timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (rig, gpu),
    FOREIGN KEY (rig, gpu) REFERENCES gpu_inventory(rig, gpu),
    CHECK (answer IS NULL OR offer IS NOT NULL)
);

CREATE INDEX IF NOT EXISTS developer_vms_owner
    ON developer_vms(owner_account_id, updated_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS developer_vms_one_active_per_gpu
    ON developer_vms(rig, gpu)
    WHERE state IN ('REQUESTED','STARTING','RUNNING','RESTARTING','STOPPING');

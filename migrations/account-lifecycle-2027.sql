BEGIN;
SET LOCAL lock_timeout = '3s';

ALTER TABLE accounts ADD COLUMN IF NOT EXISTS created_at timestamptz NOT NULL DEFAULT now();
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS phone_number text;
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS access_state text;
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS access_updated_at timestamptz NOT NULL DEFAULT now();
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS approved_at timestamptz;
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS approved_by bigint REFERENCES accounts(id);
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS rejected_at timestamptz;
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS rejected_by bigint REFERENCES accounts(id);
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS rejection_reason text;
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS suspended_at timestamptz;
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS suspended_by bigint REFERENCES accounts(id);
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS suspension_reason text;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'accounts'::regclass
          AND conname = 'accounts_phone_number_format'
    ) THEN
        ALTER TABLE accounts ADD CONSTRAINT accounts_phone_number_format
            CHECK (phone_number IS NULL OR phone_number ~ '^\+[1-9][0-9]{7,14}$');
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'accounts'::regclass
          AND conname = 'accounts_access_state_valid'
    ) THEN
        ALTER TABLE accounts ADD CONSTRAINT accounts_access_state_valid
            CHECK (access_state IS NULL OR access_state IN
                ('EMAIL_UNVERIFIED','PENDING_APPROVAL','APPROVED','REJECTED','SUSPENDED'));
    END IF;
END;
$$;

ALTER TABLE account_access_requests ALTER COLUMN message DROP NOT NULL;
ALTER TABLE account_access_requests ADD COLUMN IF NOT EXISTS updated_at timestamptz NOT NULL DEFAULT now();
ALTER TABLE account_access_requests ADD COLUMN IF NOT EXISTS rejected_at timestamptz;
ALTER TABLE account_access_requests ADD COLUMN IF NOT EXISTS rejected_by bigint REFERENCES accounts(id);
ALTER TABLE account_access_requests ADD COLUMN IF NOT EXISTS rejection_reason text;

CREATE TABLE IF NOT EXISTS platform_settings (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    beta_registration_mode boolean NOT NULL DEFAULT true,
    require_phone_number boolean NOT NULL DEFAULT true,
    require_manual_approval boolean NOT NULL DEFAULT true,
    enable_feedback_contact boolean NOT NULL DEFAULT true,
    updated_at timestamptz NOT NULL DEFAULT now(),
    updated_by bigint REFERENCES accounts(id)
);
INSERT INTO platform_settings(singleton)
VALUES (true)
ON CONFLICT (singleton) DO NOTHING;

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

CREATE TABLE IF NOT EXISTS catalog_titles (
    app_id integer PRIMARY KEY,
    state text NOT NULL CHECK (state IN
        ('INSTALLED','AUTHENTICATION_REQUIRED','TESTING','READY','INCOMPATIBLE','MAINTENANCE')),
    commercial_authorized boolean NOT NULL DEFAULT false,
    free_to_play boolean NOT NULL DEFAULT false,
    cover_path text,
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS account_wait_sessions_expiry
    ON account_wait_sessions(expires_at);

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='accounts'
          AND column_name='access_status'
    ) THEN
        EXECUTE $migration$
            UPDATE accounts a
            SET access_state = CASE
                    WHEN a.email_verified_at IS NULL THEN 'EMAIL_UNVERIFIED'
                    WHEN a.access_status='APPROVED' THEN 'APPROVED'
                    WHEN a.access_status='REJECTED' THEN 'REJECTED'
                    WHEN a.access_status='SUSPENDED' THEN 'SUSPENDED'
                    ELSE 'PENDING_APPROVAL'
                END,
                access_updated_at=COALESCE(a.access_decided_at,now()),
                approved_at=CASE WHEN a.access_status='APPROVED'
                    THEN COALESCE(a.access_decided_at,a.email_verified_at) END,
                approved_by=CASE WHEN a.access_status='APPROVED'
                    THEN a.access_decided_by END
            WHERE a.access_state IS NULL
        $migration$;
    ELSE
        UPDATE accounts a
        SET access_state = CASE
                WHEN a.email_verified_at IS NULL THEN 'EMAIL_UNVERIFIED'
                WHEN a.admin OR EXISTS (
                    SELECT 1 FROM account_access_requests r
                    WHERE r.account_id = a.id AND r.rejected_at IS NOT NULL
                ) THEN CASE WHEN a.admin THEN 'APPROVED' ELSE 'REJECTED' END
                WHEN EXISTS (
                    SELECT 1 FROM account_access_requests r
                    WHERE r.account_id = a.id AND r.approved_at IS NOT NULL
                ) THEN 'APPROVED'
                WHEN EXISTS (
                    SELECT 1 FROM account_access_requests r
                    WHERE r.account_id = a.id
                ) THEN 'PENDING_APPROVAL'
                ELSE 'APPROVED'
            END,
            access_updated_at = now(),
            approved_at = CASE
                WHEN a.email_verified_at IS NOT NULL AND (
                    a.admin OR NOT EXISTS (
                        SELECT 1 FROM account_access_requests r
                        WHERE r.account_id = a.id AND r.approved_at IS NULL
                    )
                ) THEN COALESCE(a.approved_at, a.email_verified_at)
                ELSE a.approved_at
            END
        WHERE a.access_state IS NULL;
    END IF;
END;
$$;

ALTER TABLE accounts ALTER COLUMN access_state SET DEFAULT 'EMAIL_UNVERIFIED';
ALTER TABLE accounts ALTER COLUMN access_state SET NOT NULL;

CREATE INDEX IF NOT EXISTS accounts_access_state_created
    ON accounts(access_state, created_at DESC);

COMMIT;

BEGIN;
CREATE TABLE IF NOT EXISTS commerce_orders (
 id uuid PRIMARY KEY, account_id bigint NOT NULL REFERENCES accounts,
 request_id uuid NOT NULL, hours integer NOT NULL, amount integer NOT NULL,
 currency text NOT NULL DEFAULT 'RON' CHECK (currency='RON'),
 CHECK ((hours,amount) IN ((2,1000),(10,4000),(50,15000),(100,25000))),
 external_id uuid UNIQUE, checkout_url text,
 state text NOT NULL DEFAULT 'PENDING' CHECK (state IN ('PENDING','CREATING','AWAITING_CONFIRMATION','PAID','FAILED','CANCELLED','EXPIRED','REFUNDED','REVIEW')),
 billing jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
 paid_at timestamptz, before_seconds bigint, after_seconds bigint,
 product_code text NOT NULL DEFAULT 'STANDARD' CHECK (product_code IN ('STANDARD','FOUNDER')),
 stock_reserved_until timestamptz, cancel_reason text, refunded_at timestamptz,
 next_check timestamptz NOT NULL DEFAULT now(), UNIQUE(account_id,request_id)
);
CREATE INDEX IF NOT EXISTS commerce_due ON commerce_orders(next_check)
 WHERE state IN ('AWAITING_CONFIRMATION','CREATING');
CREATE TABLE IF NOT EXISTS commerce_events (
 digest text PRIMARY KEY, external_id uuid NOT NULL, event text NOT NULL,
 received_at timestamptz NOT NULL DEFAULT now(), duplicates integer NOT NULL DEFAULT 0,
 processed_at timestamptz
);
CREATE TABLE IF NOT EXISTS commerce_invoices (
 order_id uuid PRIMARY KEY REFERENCES commerce_orders,
 state text NOT NULL DEFAULT 'PENDING' CHECK(state IN ('PENDING','SENDING','ISSUED','REVIEW')),
 series text, number text, provider_id text, issued_at timestamptz,
 started_at timestamptz, UNIQUE(series,number)
);
CREATE TABLE IF NOT EXISTS commerce_otp (
 id uuid PRIMARY KEY, account_id bigint NOT NULL REFERENCES accounts,
 phone_hash text NOT NULL, ip_hash text NOT NULL, verifier text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(), expires_at timestamptz NOT NULL,
 attempts integer NOT NULL DEFAULT 0, sent boolean NOT NULL DEFAULT false,
 consumed_at timestamptz
);
CREATE INDEX IF NOT EXISTS commerce_otp_account ON commerce_otp(account_id,created_at DESC);
CREATE INDEX IF NOT EXISTS commerce_otp_phone ON commerce_otp(phone_hash,created_at DESC);
CREATE INDEX IF NOT EXISTS commerce_otp_ip ON commerce_otp(ip_hash,created_at DESC);
CREATE TABLE IF NOT EXISTS commerce_verified_phones (
 account_id bigint PRIMARY KEY REFERENCES accounts, phone_hash text NOT NULL,
 verified_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS commerce_trials (
 account_id bigint PRIMARY KEY REFERENCES accounts, phone_hash text UNIQUE NOT NULL,
 redemption_id uuid UNIQUE NOT NULL, awarded_at timestamptz NOT NULL DEFAULT now(),
 before_seconds bigint NOT NULL, after_seconds bigint NOT NULL
);
COMMIT;

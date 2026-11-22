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

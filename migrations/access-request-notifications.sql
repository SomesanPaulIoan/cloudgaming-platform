CREATE TABLE IF NOT EXISTS access_request_notifications (
 account_id bigint PRIMARY KEY REFERENCES account_access_requests(account_id) ON DELETE CASCADE,
 queued_at timestamptz NOT NULL DEFAULT now(),
 next_attempt_at timestamptz NOT NULL DEFAULT now(),
 attempts integer NOT NULL DEFAULT 0,
 sent_at timestamptz
);
CREATE INDEX IF NOT EXISTS access_request_notifications_due
 ON access_request_notifications (next_attempt_at) WHERE sent_at IS NULL;

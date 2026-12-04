BEGIN;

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

COMMIT;

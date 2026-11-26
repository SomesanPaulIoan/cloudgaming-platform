BEGIN;
SET LOCAL lock_timeout = '3s';

CREATE TABLE IF NOT EXISTS owner_event_notifications (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    contact_id bigint UNIQUE REFERENCES contact_messages(id) ON DELETE CASCADE,
    order_id uuid UNIQUE REFERENCES commerce_orders(id) ON DELETE CASCADE,
    attempts integer NOT NULL DEFAULT 0,
    next_attempt_at timestamptz NOT NULL DEFAULT now(),
    sent_at timestamptz,
    CHECK (num_nonnulls(contact_id,order_id) = 1)
);

CREATE INDEX IF NOT EXISTS owner_event_notifications_due
    ON owner_event_notifications(next_attempt_at,id) WHERE sent_at IS NULL;

CREATE OR REPLACE FUNCTION enqueue_owner_contact_notification() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO owner_event_notifications(contact_id) VALUES (NEW.id) ON CONFLICT DO NOTHING;
    RETURN NEW;
END
$$;

CREATE OR REPLACE FUNCTION enqueue_owner_order_notification() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO owner_event_notifications(order_id) VALUES (NEW.id) ON CONFLICT DO NOTHING;
    RETURN NEW;
END
$$;

DROP TRIGGER IF EXISTS notify_owner_on_contact ON contact_messages;
CREATE TRIGGER notify_owner_on_contact AFTER INSERT ON contact_messages
FOR EACH ROW EXECUTE FUNCTION enqueue_owner_contact_notification();

DROP TRIGGER IF EXISTS notify_owner_on_paid_order ON commerce_orders;
CREATE TRIGGER notify_owner_on_paid_order AFTER UPDATE OF state ON commerce_orders
FOR EACH ROW WHEN (NEW.state = 'PAID' AND OLD.state IS DISTINCT FROM NEW.state)
EXECUTE FUNCTION enqueue_owner_order_notification();

COMMIT;

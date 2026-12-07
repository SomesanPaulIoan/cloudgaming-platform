BEGIN;
SET LOCAL lock_timeout = '3s';

ALTER TABLE commerce_orders ADD COLUMN IF NOT EXISTS product_code text NOT NULL DEFAULT 'STANDARD';
ALTER TABLE commerce_orders ADD COLUMN IF NOT EXISTS stock_reserved_until timestamptz;
ALTER TABLE commerce_orders ADD COLUMN IF NOT EXISTS cancel_reason text;
ALTER TABLE commerce_orders ADD COLUMN IF NOT EXISTS refunded_at timestamptz;

DO $$
DECLARE constraint_name text;
BEGIN
    FOR constraint_name IN
        SELECT conname FROM pg_constraint
        WHERE conrelid='commerce_orders'::regclass AND contype='c'
          AND conname <> 'commerce_orders_product_amount'
          AND pg_get_constraintdef(oid) LIKE '%hours%'
          AND pg_get_constraintdef(oid) LIKE '%amount%'
    LOOP
        EXECUTE format('ALTER TABLE commerce_orders DROP CONSTRAINT %I', constraint_name);
    END LOOP;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid='commerce_orders'::regclass
          AND conname='commerce_orders_product_amount'
    ) THEN
        ALTER TABLE commerce_orders ADD CONSTRAINT commerce_orders_product_amount CHECK (
            (product_code='STANDARD' AND (hours,amount) IN
                ((2,1000),(10,4000),(50,15000),(100,25000)))
            OR
            (product_code='FOUNDER' AND hours=10 AND amount=2900)
        );
    END IF;
END;
$$;

DO $$
DECLARE constraint_name text;
BEGIN
    FOR constraint_name IN
        SELECT conname FROM pg_constraint
        WHERE conrelid='commerce_orders'::regclass AND contype='c'
          AND pg_get_constraintdef(oid) LIKE '%AWAITING_CONFIRMATION%'
    LOOP
        EXECUTE format('ALTER TABLE commerce_orders DROP CONSTRAINT %I', constraint_name);
    END LOOP;
    ALTER TABLE commerce_orders ADD CONSTRAINT commerce_orders_state_valid CHECK
        (state IN ('PENDING','CREATING','AWAITING_CONFIRMATION','PAID','FAILED',
                   'CANCELLED','EXPIRED','REFUNDED','REVIEW'));
END;
$$;

CREATE TABLE IF NOT EXISTS founder_pack_settings (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    enabled boolean NOT NULL DEFAULT true,
    purchase_limit integer NOT NULL DEFAULT 100 CHECK (purchase_limit=100),
    hours integer NOT NULL DEFAULT 10 CHECK (hours=10),
    price_amount integer NOT NULL DEFAULT 2900 CHECK (price_amount=2900),
    regular_amount integer NOT NULL DEFAULT 4000 CHECK (regular_amount=4000),
    updated_at timestamptz NOT NULL DEFAULT now(),
    updated_by bigint REFERENCES accounts(id)
);
INSERT INTO founder_pack_settings(singleton) VALUES (true) ON CONFLICT DO NOTHING;

CREATE TABLE IF NOT EXISTS founder_pack_slots (
    slot_no integer PRIMARY KEY CHECK (slot_no BETWEEN 1 AND 100),
    order_id uuid UNIQUE REFERENCES commerce_orders(id),
    reserved_until timestamptz,
    awarded_at timestamptz,
    updated_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO founder_pack_slots(slot_no)
SELECT generate_series(1,100)
ON CONFLICT (slot_no) DO NOTHING;

CREATE TABLE IF NOT EXISTS founder_pack_awards (
    slot_no integer PRIMARY KEY REFERENCES founder_pack_slots(slot_no),
    order_id uuid NOT NULL UNIQUE REFERENCES commerce_orders(id),
    account_id bigint NOT NULL REFERENCES accounts(id),
    awarded_at timestamptz NOT NULL DEFAULT now(),
    revoked_at timestamptz,
    revoke_reason text
);
CREATE UNIQUE INDEX IF NOT EXISTS founder_pack_one_active_per_account
    ON founder_pack_awards(account_id)
    WHERE revoked_at IS NULL;

CREATE TABLE IF NOT EXISTS founder_pack_audit (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    actor_account_id bigint NOT NULL REFERENCES accounts(id),
    action text NOT NULL,
    detail jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS founder_pack_active_reservations
    ON founder_pack_slots(reserved_until)
    WHERE awarded_at IS NULL AND order_id IS NOT NULL;

COMMIT;

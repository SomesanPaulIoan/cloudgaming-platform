-- Isolated, administrator-only Windows desktop validation mode.
-- The commercial catalog and mining scheduler remain unchanged. A dedicated
-- slot is marked DEVELOPER and is never offered by private_slots().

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

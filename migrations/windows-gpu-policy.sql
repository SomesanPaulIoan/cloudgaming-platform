BEGIN;

ALTER TABLE windows_catalog_slots
    ADD COLUMN IF NOT EXISTS policy text NOT NULL DEFAULT 'GAMING_AND_MINING';

ALTER TABLE windows_catalog_slots
    DROP CONSTRAINT IF EXISTS windows_catalog_slots_policy_check;
ALTER TABLE windows_catalog_slots
    ADD CONSTRAINT windows_catalog_slots_policy_check
    CHECK (policy IN ('GAMING_AND_MINING','MINING_ONLY','MAINTENANCE','UNAVAILABLE'));

ALTER TABLE gpu_inventory
    ADD COLUMN IF NOT EXISTS policy text NOT NULL DEFAULT 'GAMING_AND_MINING';
ALTER TABLE gpu_inventory
    DROP CONSTRAINT IF EXISTS gpu_inventory_policy_check;
ALTER TABLE gpu_inventory
    ADD CONSTRAINT gpu_inventory_policy_check
    CHECK (policy IN ('GAMING_AND_MINING','MINING_ONLY','MAINTENANCE','UNAVAILABLE'));

-- The Rig 3 bifurcated x16 -> x8/x8 pair (42:00.0 + 43:00.0) shares one IOMMU
-- group without ACS isolation, so neither device can be assigned to a customer
-- VM independently. Varianta B: keep both host-bound for mining only.
INSERT INTO windows_catalog_slots (rig,gpu,state,apps,policy,last_seen)
VALUES ('rig3','GPU-8473b220-75da-33f4-79f5-a1c442d95226','fault',
        ARRAY[3240220,730],'MINING_ONLY',clock_timestamp())
ON CONFLICT (rig,gpu) DO UPDATE SET policy='MINING_ONLY';

UPDATE windows_catalog_slots
   SET policy='MINING_ONLY'
 WHERE rig='rig3' AND gpu IN (
       'GPU-281bcb28-66ac-20fa-7a28-ac0a064b755f',
       'GPU-8473b220-75da-33f4-79f5-a1c442d95226');

INSERT INTO gpu_inventory (rig,gpu,pci_bdf,model,policy,last_audited_at)
VALUES ('rig3','GPU-8473b220-75da-33f4-79f5-a1c442d95226','0000:43:00.0',
        'RTX 5080','MINING_ONLY',clock_timestamp())
ON CONFLICT (rig,gpu) DO UPDATE SET policy='MINING_ONLY';

UPDATE gpu_inventory
   SET policy='MINING_ONLY'
 WHERE rig='rig3' AND gpu IN (
       'GPU-281bcb28-66ac-20fa-7a28-ac0a064b755f',
       'GPU-8473b220-75da-33f4-79f5-a1c442d95226');

COMMIT;

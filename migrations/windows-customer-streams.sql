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

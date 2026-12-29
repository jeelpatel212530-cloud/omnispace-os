-- The OmniSpace database: the only description of its tables. Safe to run again at any time.
-- The app runs it at start-up; scripts/run_migrations.py and Alembic run the same file.
-- A local SQLite file uses the first part only (backend/database.py changes a few type names).

-- What institutions own, one row per record. body is NULL once a record is deleted.
CREATE TABLE IF NOT EXISTS omnispace_records (
    id BIGSERIAL PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    collection TEXT NOT NULL,
    record_id TEXT NOT NULL,
    body JSONB,
    seq BIGINT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (tenant_id, collection, record_id)
);
CREATE INDEX IF NOT EXISTS omnispace_records_by_seq ON omnispace_records (tenant_id, seq);

-- Logs: rows are only added, and removed when they pass the institution's retention.
CREATE TABLE IF NOT EXISTS omnispace_logs (
    id BIGSERIAL PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    collection TEXT NOT NULL,
    body JSONB NOT NULL,
    seq BIGINT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS omnispace_logs_by_seq ON omnispace_logs (tenant_id, seq);
CREATE INDEX IF NOT EXISTS omnispace_logs_by_age ON omnispace_logs (tenant_id, collection, id);

-- Sensor readings added up per room and hour, in the institution's own time (backend/occupancy.py).
CREATE TABLE IF NOT EXISTS omnispace_occupancy_hours (
    tenant_id TEXT NOT NULL,
    space_id TEXT NOT NULL,
    day TEXT NOT NULL,
    hour INTEGER NOT NULL,
    readings BIGINT NOT NULL,
    devices BIGINT NOT NULL,
    booked BIGINT NOT NULL,
    booked_empty BIGINT NOT NULL,
    booked_devices BIGINT NOT NULL,
    most_devices BIGINT NOT NULL,
    PRIMARY KEY (tenant_id, day, space_id, hour)
);

-- Classes, repairs, visitor passes and guest codes that are long over (backend/archive.py).
CREATE TABLE IF NOT EXISTS omnispace_archive (
    tenant_id TEXT NOT NULL,
    collection TEXT NOT NULL,
    record_id TEXT NOT NULL,
    body JSONB NOT NULL,
    over_since TEXT NOT NULL,
    PRIMARY KEY (tenant_id, collection, record_id)
);
CREATE INDEX IF NOT EXISTS omnispace_archive_by_age ON omnispace_archive (tenant_id, collection, over_since, record_id);

-- Pictures, videos and sounds that institutions show in their buildings in 3D, as base64 text (backend/own_files.py).
CREATE TABLE IF NOT EXISTS omnispace_files (
    tenant_id TEXT NOT NULL,
    file_id TEXT NOT NULL,
    data TEXT NOT NULL,
    PRIMARY KEY (tenant_id, file_id)
);

-- The number of the last saved change per institution. epoch goes up when its data was replaced as a whole.
CREATE TABLE IF NOT EXISTS omnispace_versions (
    tenant_id TEXT PRIMARY KEY,
    seq BIGINT NOT NULL,
    epoch BIGINT NOT NULL DEFAULT 0
);

-- Up to December 2026 everything was one text in this table. It is kept as a safety copy and never written.
CREATE TABLE IF NOT EXISTS omnispace_state_store (
    state_key TEXT PRIMARY KEY,
    payload JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- People and sign-in.
CREATE TABLE IF NOT EXISTS omnispace_users (
    email TEXT PRIMARY KEY,
    sub TEXT NOT NULL,
    name TEXT NOT NULL,
    picture TEXT NOT NULL DEFAULT '',
    tenant_id TEXT NOT NULL DEFAULT 'horizon-univ',
    role TEXT NOT NULL DEFAULT 'STANDARD_USER',
    provider TEXT NOT NULL DEFAULT 'google_oidc',
    last_login_at TEXT NOT NULL,
    show_role_publicly BOOLEAN NOT NULL DEFAULT TRUE,
    account_id TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS omnispace_revoked_tokens (
    jti TEXT PRIMARY KEY,
    exp BIGINT NOT NULL,
    reason TEXT NOT NULL DEFAULT 'logout',
    revoked_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS omnispace_role_switch_state (
    email TEXT PRIMARY KEY,
    enabled BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS omnispace_kiosk_tokens (
    token_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    space_id TEXT NOT NULL,
    zone_id TEXT NOT NULL DEFAULT '',
    token_hash TEXT NOT NULL,
    label TEXT NOT NULL DEFAULT 'Room Kiosk',
    revoked BOOLEAN NOT NULL DEFAULT FALSE,
    revoked_reason TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TIMESTAMPTZ NOT NULL
);

-- Answers already given to a request a tablet may send twice.
CREATE TABLE IF NOT EXISTS omnispace_idempotency_keys (
    tenant_id TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    route TEXT NOT NULL DEFAULT '',
    response_json JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (tenant_id, idempotency_key)
);

-- Requests per person or address in the last minute, as a fingerprint, so that limits count for all workers together.
CREATE UNLOGGED TABLE IF NOT EXISTS omnispace_request_counts (
    who TEXT NOT NULL,
    worker TEXT NOT NULL,
    slot BIGINT NOT NULL,
    hits INTEGER NOT NULL,
    PRIMARY KEY (who, slot, worker)
);

-- Which process runs a background job, so that only one does.
CREATE TABLE IF NOT EXISTS omnispace_scheduler_leases (
    job_name TEXT PRIMARY KEY,
    holder_id TEXT NOT NULL,
    acquired_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TIMESTAMPTZ NOT NULL,
    last_run_at TIMESTAMPTZ,
    last_status TEXT NOT NULL DEFAULT 'idle'
);

-- PostgreSQL only from here --

ALTER TABLE omnispace_users ADD COLUMN IF NOT EXISTS show_role_publicly BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE omnispace_users ADD COLUMN IF NOT EXISTS account_id TEXT NOT NULL DEFAULT '';

-- Row-level security. The app names the institution with
--   SELECT set_config('app.current_tenant_id', '<institution>', true)
-- and from then on, in that transaction, PostgreSQL hides and refuses every other institution's rows.
-- FORCE applies this to the owner of the tables too. Only a superuser or a BYPASSRLS role escapes it,
-- which is why the app must not connect as one (/health/ready reports it).
DO $$
DECLARE
    t TEXT;
    named CONSTANT TEXT := 'COALESCE(current_setting(''app.current_tenant_id'', true), '''')';
BEGIN
    -- An institution's data: nothing is visible until an institution is named.
    FOREACH t IN ARRAY ARRAY['omnispace_records', 'omnispace_logs', 'omnispace_occupancy_hours', 'omnispace_archive', 'omnispace_files'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS one_institution ON %I', t);
        EXECUTE format('CREATE POLICY one_institution ON %I USING (tenant_id = %s) WITH CHECK (tenant_id = %s)', t, named, named);
    END LOOP;
    -- Looked up at sign-in, before the institution is known: open until an institution is named.
    FOREACH t IN ARRAY ARRAY['omnispace_users', 'omnispace_kiosk_tokens', 'omnispace_idempotency_keys'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS one_institution ON %I', t);
        EXECUTE format('CREATE POLICY one_institution ON %I USING (%s IN ('''', tenant_id)) WITH CHECK (%s IN ('''', tenant_id))', t, named, named);
    END LOOP;
    -- The old single texts hold every institution's data together: closed as soon as an institution is named.
    FOREACH t IN ARRAY ARRAY['omnispace_state_store', 'omnispace_db_snapshots'] LOOP
        CONTINUE WHEN to_regclass(t) IS NULL;
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS nobody_named ON %I', t);
        EXECUTE format('CREATE POLICY nobody_named ON %I USING (%s = '''')', t, named);
    END LOOP;
END $$;

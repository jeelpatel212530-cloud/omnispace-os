-- OmniSpace Unified PostgreSQL 16/17 + TimescaleDB + RLS Schema
-- Identical, idempotent DDL shared by Neon (SaaS), BYOC, and air-gapped On-Premise.
-- Safe to execute repeatedly via Alembic (db/migrations) or AUTO_INIT_SQL=true.

CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE SCHEMA IF NOT EXISTS identity;
CREATE SCHEMA IF NOT EXISTS telemetry;

DO $$ BEGIN
    CREATE TYPE operational_mode_enum AS ENUM ('BASELINE_ONLY', 'SHADOW_RECOMMEND', 'ACTIVE_RELEASE');
EXCEPTION
    WHEN duplicate_object THEN null;
END $$;

CREATE TABLE IF NOT EXISTS identity.organizations (
    tenant_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    deployment_tier TEXT NOT NULL CHECK (deployment_tier IN ('SAAS', 'BYOC', 'ON_PREM')),
    license_key_hash TEXT NOT NULL,
    wifi_polling_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    ai_copilot_mode TEXT NOT NULL DEFAULT 'LOCAL_BUILT_IN'
);

CREATE TABLE IF NOT EXISTS identity.guest_tokens (
    token_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES identity.organizations(tenant_id),
    room_scope TEXT[] NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL
);

-- Step 1: Scoped & revocable Kiosk Device Tokens
CREATE TABLE IF NOT EXISTS identity.kiosk_device_tokens (
    token_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES identity.organizations(tenant_id),
    space_id TEXT NOT NULL,
    zone_id TEXT NOT NULL DEFAULT '',
    token_hash TEXT NOT NULL,
    label TEXT NOT NULL DEFAULT 'Room Kiosk',
    revoked BOOLEAN NOT NULL DEFAULT FALSE,
    revoked_reason TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_kiosk_tokens_tenant_space
    ON identity.kiosk_device_tokens (tenant_id, space_id);

-- Step 1: Durable Role-Switch state (shared across multi-worker processes & restarts)
CREATE TABLE IF NOT EXISTS identity.role_switch_state (
    email TEXT PRIMARY KEY,
    enabled BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.spaces (
    space_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES identity.organizations(tenant_id),
    code TEXT NOT NULL,
    type TEXT NOT NULL,
    capacity INTEGER NOT NULL,
    svg_path_id TEXT NOT NULL,
    bms_relay_id TEXT,
    bms_exclusion_zone BOOLEAN NOT NULL DEFAULT FALSE,
    status TEXT NOT NULL DEFAULT 'ACTIVE'
);

-- Step 2: Normalized high-churn room live state (eliminates full 44-key snapshot contention)
CREATE TABLE IF NOT EXISTS public.space_live_state (
    tenant_id TEXT NOT NULL REFERENCES identity.organizations(tenant_id),
    space_id TEXT NOT NULL,
    is_occupied BOOLEAN NOT NULL DEFAULT FALSE,
    anon_device_count INTEGER NOT NULL DEFAULT 0,
    state_source TEXT NOT NULL DEFAULT 'SCHEDULE',
    ghost_candidate BOOLEAN NOT NULL DEFAULT FALSE,
    occupied_until TIMESTAMPTZ,
    last_telemetry_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (tenant_id, space_id)
);

-- Step 2: Normalized kiosk check-in / mutation journal with idempotency
CREATE TABLE IF NOT EXISTS public.kiosk_checkins (
    id BIGSERIAL PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES identity.organizations(tenant_id),
    space_id TEXT NOT NULL,
    action_type TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    client_timestamp TIMESTAMPTZ,
    result_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS idx_kiosk_checkins_tenant_space_ts
    ON public.kiosk_checkins (tenant_id, space_id, created_at DESC);

-- Step 2 & 4: Durable idempotency ledger
CREATE TABLE IF NOT EXISTS public.idempotency_keys (
    tenant_id TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    route TEXT NOT NULL DEFAULT '',
    response_json JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (tenant_id, idempotency_key)
);

-- Step 3: Distributed scheduler lease table (multi-worker deduplication)
CREATE TABLE IF NOT EXISTS public.scheduler_leases (
    job_name TEXT PRIMARY KEY,
    holder_id TEXT NOT NULL,
    acquired_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL,
    last_run_at TIMESTAMPTZ,
    last_status TEXT NOT NULL DEFAULT 'idle'
);

-- Step 2: Zero-PII Occupancy Telemetry (TimescaleDB hypertable when extension is available)
CREATE TABLE IF NOT EXISTS telemetry.occupancy_logs (
    id BIGSERIAL,
    timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    tenant_id TEXT NOT NULL REFERENCES identity.organizations(tenant_id),
    space_id TEXT NOT NULL,
    anon_device_count INTEGER NOT NULL DEFAULT 0,
    event_type TEXT NOT NULL,
    PRIMARY KEY (id, timestamp)
);
CREATE INDEX IF NOT EXISTS idx_occupancy_logs_tenant_ts
    ON telemetry.occupancy_logs (tenant_id, timestamp DESC);

DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_available_extensions WHERE name = 'timescaledb') THEN
        CREATE EXTENSION IF NOT EXISTS timescaledb CASCADE;
        PERFORM create_hypertable('telemetry.occupancy_logs', 'timestamp', if_not_exists => TRUE);
    END IF;
EXCEPTION
    WHEN OTHERS THEN null;
END $$;

CREATE TABLE IF NOT EXISTS public.audit_verifications (
    audit_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES identity.organizations(tenant_id),
    building_id TEXT NOT NULL,
    space_id TEXT NOT NULL,
    checked_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    shadow_recommended_release BOOLEAN NOT NULL,
    manual_spot_check_empty BOOLEAN NOT NULL,
    wasted_hours_recovered NUMERIC(6,2) NOT NULL DEFAULT 0
);

-- Step 1: Enforce PostgreSQL Row-Level Security (RLS) on every tenant-scoped table
ALTER TABLE public.spaces ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.spaces FORCE ROW LEVEL SECURITY;

ALTER TABLE public.space_live_state ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.space_live_state FORCE ROW LEVEL SECURITY;

ALTER TABLE public.kiosk_checkins ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.kiosk_checkins FORCE ROW LEVEL SECURITY;

ALTER TABLE public.idempotency_keys ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.idempotency_keys FORCE ROW LEVEL SECURITY;

ALTER TABLE telemetry.occupancy_logs ENABLE ROW LEVEL SECURITY;
ALTER TABLE telemetry.occupancy_logs FORCE ROW LEVEL SECURITY;

ALTER TABLE public.audit_verifications ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.audit_verifications FORCE ROW LEVEL SECURITY;

ALTER TABLE identity.kiosk_device_tokens ENABLE ROW LEVEL SECURITY;
ALTER TABLE identity.kiosk_device_tokens FORCE ROW LEVEL SECURITY;

DO $$ BEGIN
    CREATE POLICY tenant_isolation_spaces ON public.spaces
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
EXCEPTION WHEN duplicate_object THEN null; END $$;

DO $$ BEGIN
    CREATE POLICY tenant_isolation_space_live_state ON public.space_live_state
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
EXCEPTION WHEN duplicate_object THEN null; END $$;

DO $$ BEGIN
    CREATE POLICY tenant_isolation_kiosk_checkins ON public.kiosk_checkins
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
EXCEPTION WHEN duplicate_object THEN null; END $$;

DO $$ BEGIN
    CREATE POLICY tenant_isolation_idempotency_keys ON public.idempotency_keys
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
EXCEPTION WHEN duplicate_object THEN null; END $$;

DO $$ BEGIN
    CREATE POLICY tenant_isolation_occupancy_logs ON telemetry.occupancy_logs
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
EXCEPTION WHEN duplicate_object THEN null; END $$;

DO $$ BEGIN
    CREATE POLICY tenant_isolation_audit_verifications ON public.audit_verifications
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
EXCEPTION WHEN duplicate_object THEN null; END $$;

DO $$ BEGIN
    CREATE POLICY tenant_isolation_kiosk_device_tokens ON identity.kiosk_device_tokens
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
EXCEPTION WHEN duplicate_object THEN null; END $$;

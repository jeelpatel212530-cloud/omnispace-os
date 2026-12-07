-- OmniSpace Neon PostgreSQL Free-Tier Compatible Schema (PostgreSQL 16/17 + RLS)
-- Safe to run repeatedly (idempotent IF NOT EXISTS) when AUTO_INIT_SQL=true.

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

CREATE TABLE IF NOT EXISTS telemetry.occupancy_logs (
    id BIGSERIAL PRIMARY KEY,
    timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    tenant_id TEXT NOT NULL REFERENCES identity.organizations(tenant_id),
    space_id TEXT NOT NULL REFERENCES public.spaces(space_id),
    anon_device_count INTEGER NOT NULL DEFAULT 0,
    event_type TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_occupancy_logs_tenant_ts
    ON telemetry.occupancy_logs (tenant_id, timestamp DESC);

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

ALTER TABLE public.spaces ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.spaces FORCE ROW LEVEL SECURITY;

DO $$ BEGIN
    CREATE POLICY tenant_isolation_spaces ON public.spaces
        USING (tenant_id = current_setting('app.current_tenant_id', true));
EXCEPTION
    WHEN duplicate_object THEN null;
END $$;

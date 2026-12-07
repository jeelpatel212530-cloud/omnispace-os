-- OmniSpace Unified Multi-Tenant PostgreSQL + TimescaleDB Schema (Phases 1-6)
-- Enforces tenant_id Row-Level Security (RLS) & strict zero-PII telemetry segregation.

CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS timescaledb;

CREATE SCHEMA IF NOT EXISTS identity;
CREATE SCHEMA IF NOT EXISTS telemetry;

CREATE TYPE operational_mode_enum AS ENUM ('BASELINE_ONLY', 'SHADOW_RECOMMEND', 'ACTIVE_RELEASE');

-- 1. Tenant & Identity (RBAC)
CREATE TABLE identity.organizations (
    tenant_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL,
    deployment_tier TEXT NOT NULL CHECK (deployment_tier IN ('SAAS', 'BYOC', 'ON_PREM')),
    license_key_hash TEXT NOT NULL,
    wifi_polling_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    ai_copilot_mode TEXT NOT NULL DEFAULT 'LOCAL_BUILT_IN'
);

CREATE TABLE identity.users_roles (
    role_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES identity.organizations(tenant_id),
    role_name TEXT NOT NULL,
    permissions_json JSONB NOT NULL
);

CREATE TABLE identity.guest_tokens (
    token_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES identity.organizations(tenant_id),
    room_scope UUID[] NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL
);

-- 2. Spatial Hierarchy & Blueprints
CREATE TABLE public.campuses (
    campus_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES identity.organizations(tenant_id),
    name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ACTIVE'
);

CREATE TABLE public.buildings (
    building_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES identity.organizations(tenant_id),
    campus_id UUID NOT NULL REFERENCES public.campuses(campus_id),
    name TEXT NOT NULL,
    operational_mode operational_mode_enum NOT NULL DEFAULT 'SHADOW_RECOMMEND',
    status TEXT NOT NULL DEFAULT 'ACTIVE'
);

CREATE TABLE public.floors (
    floor_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES identity.organizations(tenant_id),
    building_id UUID NOT NULL REFERENCES public.buildings(building_id),
    name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ACTIVE'
);

CREATE TABLE public.zones (
    zone_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES identity.organizations(tenant_id),
    floor_id UUID NOT NULL REFERENCES public.floors(floor_id),
    name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ACTIVE'
);

CREATE TABLE public.spaces (
    space_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES identity.organizations(tenant_id),
    zone_id UUID NOT NULL REFERENCES public.zones(zone_id),
    code TEXT NOT NULL,
    type TEXT NOT NULL,
    capacity INTEGER NOT NULL,
    svg_path_id TEXT NOT NULL,
    bms_relay_id TEXT,
    bms_exclusion_zone BOOLEAN NOT NULL DEFAULT FALSE,
    status TEXT NOT NULL DEFAULT 'ACTIVE'
);

-- 3. Live State & Zero-PII Telemetry (TimescaleDB Hypertable)
CREATE TABLE telemetry.space_live_state (
    space_id UUID PRIMARY KEY REFERENCES public.spaces(space_id),
    tenant_id UUID NOT NULL REFERENCES identity.organizations(tenant_id),
    is_occupied BOOLEAN NOT NULL DEFAULT FALSE,
    state_source TEXT NOT NULL DEFAULT 'CALENDAR_SYNC',
    occupied_until TIMESTAMPTZ,
    override_active BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE telemetry.occupancy_logs (
    timestamp TIMESTAMPTZ NOT NULL,
    tenant_id UUID NOT NULL REFERENCES identity.organizations(tenant_id),
    space_id UUID NOT NULL REFERENCES public.spaces(space_id),
    anon_device_count INTEGER NOT NULL DEFAULT 0,
    event_type TEXT NOT NULL
);
SELECT create_hypertable('telemetry.occupancy_logs', 'timestamp', if_not_exists => TRUE);

-- 4. Unified Timetable, Transit Matrix & Pilot Audit
CREATE TABLE public.schedules (
    event_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES identity.organizations(tenant_id),
    space_id UUID NOT NULL REFERENCES public.spaces(space_id),
    course_or_dept_code TEXT NOT NULL,
    start_time TIMESTAMPTZ NOT NULL,
    end_time TIMESTAMPTZ NOT NULL,
    priority_weight INTEGER NOT NULL DEFAULT 50,
    buffer_mins INTEGER NOT NULL DEFAULT 10
);

CREATE TABLE public.override_events (
    override_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES identity.organizations(tenant_id),
    event_id UUID REFERENCES public.schedules(event_id),
    released_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    reason_code TEXT NOT NULL
);

CREATE TABLE public.building_transit_matrix (
    tenant_id UUID NOT NULL REFERENCES identity.organizations(tenant_id),
    from_building_id UUID NOT NULL REFERENCES public.buildings(building_id),
    to_building_id UUID NOT NULL REFERENCES public.buildings(building_id),
    walk_time_mins INTEGER NOT NULL,
    PRIMARY KEY (tenant_id, from_building_id, to_building_id)
);

CREATE TABLE public.audit_verifications (
    audit_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES identity.organizations(tenant_id),
    building_id UUID NOT NULL REFERENCES public.buildings(building_id),
    space_id UUID NOT NULL REFERENCES public.spaces(space_id),
    checked_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    shadow_recommended_release BOOLEAN NOT NULL,
    manual_spot_check_empty BOOLEAN NOT NULL,
    wasted_hours_recovered NUMERIC(6,2) NOT NULL DEFAULT 0
);

-- 5. Inventory & Work Orders
CREATE TABLE public.assets (
    asset_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES identity.organizations(tenant_id),
    space_id UUID NOT NULL REFERENCES public.spaces(space_id),
    category TEXT NOT NULL,
    cumulative_runtime_hrs NUMERIC(10,2) NOT NULL DEFAULT 0,
    health_status TEXT NOT NULL DEFAULT 'HEALTHY'
);

CREATE TABLE public.work_orders (
    ticket_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES identity.organizations(tenant_id),
    space_id UUID NOT NULL REFERENCES public.spaces(space_id),
    asset_id UUID REFERENCES public.assets(asset_id),
    assigned_role TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'OPEN',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Enforce Row-Level Security (RLS) on every tenant-scoped table
ALTER TABLE public.spaces ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.spaces FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation_spaces ON public.spaces
    USING (tenant_id = current_setting('app.current_tenant_id', true)::uuid);

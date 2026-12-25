"""
OmniSpace Platform Governance, Organisational Isolation & Voluntary Service Provider Engine.

Enforces the fundamental architectural principle:
    "The Master Owner owns and controls the platform, not the organisations operating on it."

3-Tier Hierarchy:
1. Platform & Service Provider Level (Organisational Privacy Firewall Applies):
   - MASTER_OWNER: Exclusive authority to add, appoint, manage, suspend, or remove
     PLATFORM_ADMIN and ON_PREM_ADMIN accounts; manages the Service Provider Team roster.
     Immutable: no administrator can modify, demote, suspend, remove, or override
     the Master Owner.
   - MASTER_ADMIN (Service Provider Team): Authorised team members under the Master Owner.
   - Organisational Privacy Firewall: ONLY MASTER_OWNER and MASTER_ADMIN (the Master Owner's
     team) have ZERO default access to any organisation's private data, records, members,
     or internal activities unless voluntarily appointed by that organisation.
2. Organisation Level (Affiliated Admins & Strict Cross-Org Isolation):
   - CENTRAL_ADMIN, PLATFORM_ADMIN, and ON_PREM_ADMIN are affiliated with their individual
     organisation and have full independent access to their OWN organisation's workspace
     (manage workspace, add/update/remove teachers/managers/members with ZERO Master Owner
     notifications, and voluntarily appoint/revoke a Service Provider), while remaining
     strictly blocked (HTTP 403) from accessing any OTHER organisation.
   - PLATFORM_ADMIN / ON_PREM_ADMIN also retain full privacy control over their own email,
     contact details (opt-in sharing with Master Owner, default OFF), and residential address
     (permanently private from Master Owner).
3. Service Provider Level (Voluntary Org-Initiated Opt-In):
   - Each Organisation's affiliated admin may voluntarily appoint the Master Owner or an
     authorised MASTER_ADMIN / Service Provider team member, granting ONLY explicitly
     selected scoped permissions, and may modify or revoke that grant at any time.
"""

from __future__ import annotations

import copy
import os
import uuid
from typing import Any, Dict, List, Optional

from backend.core import (
    OmniSpaceStore,
    PermissionDeniedError,
    TenantIsolationError,
    iso_now,
)


PLATFORM_ADMIN_TYPES = {"PLATFORM_ADMIN", "ON_PREM_ADMIN"}
# Strictly blocked from organisation private data by default (unless voluntarily appointed)
SERVICE_PROVIDER_ROLES = {"MASTER_OWNER", "MASTER_ADMIN"}
# Affiliated with their own individual organisation: full own-org access, strict 403 cross-org
ORG_AFFILIATED_ADMIN_ROLES = {"CENTRAL_ADMIN", "PLATFORM_ADMIN", "ON_PREM_ADMIN"}
ORG_MEMBER_ROLES = {
    "CENTRAL_ADMIN": "Organisation Admin",
    "FACILITY_MANAGER": "Manager",
    "INSTRUCTOR": "Teacher",
    "STANDARD_USER": "Authorised Member",
}

ORG_MEMBER_DEFAULT_PERMISSIONS: Dict[str, List[str]] = {
    "CENTRAL_ADMIN": [
        "manage_workspace",
        "manage_members",
        "assign_roles",
        "manage_internal_data",
        "appoint_org_admins",
        "manage_service_provider",
    ],
    "FACILITY_MANAGER": [
        "manage_spaces",
        "manage_work_orders",
        "view_internal_schedule",
        "scan_qr",
    ],
    "INSTRUCTOR": [
        "view_internal_schedule",
        "manage_own_classes",
        "early_release_room",
        "scan_qr",
    ],
    "STANDARD_USER": [
        "view_available_spaces",
        "wayfinding_navigation",
    ],
}

# Granular permissions an Organisation Admin can voluntarily grant to a Service Provider
SERVICE_PROVIDER_PERMISSION_CATALOG: Dict[str, str] = {
    "technical_support": "Platform troubleshooting & infrastructure diagnostics",
    "deployment_config": "Configure SSO, storage, and connector integrations",
    "read_anonymized_metrics": "View aggregated, zero-PII space utilization metrics",
    "schedule_assistance": "Assist with timetable/ICS imports when requested",
    "view_org_members": "View organisation member roster (explicit opt-in only)",
}

DEFAULT_ROLE_BADGES: Dict[str, Dict[str, Any]] = {
    "MASTER_OWNER": {
        "role": "MASTER_OWNER",
        "label": "Master Owner",
        "emblem_name": "Shadow Wolf",
        "logo_url": "/static/badges/shadow-wolf.svg",
        "default_logo_url": "/static/badges/shadow-wolf.svg",
        "tier": "Platform Owner",
        "customizable": True,
    },
    "MASTER_ADMIN": {
        "role": "MASTER_ADMIN",
        "label": "Master Admin",
        "emblem_name": "Service Provider Crest",
        "logo_url": "/static/badges/master-admin.svg",
        "default_logo_url": "/static/badges/master-admin.svg",
        "tier": "Service Provider Team",
        "customizable": True,
    },
    "PLATFORM_ADMIN": {
        "role": "PLATFORM_ADMIN",
        "label": "Platform Admin",
        "emblem_name": "Cloud Control Shield",
        "logo_url": "/static/badges/platform-admin.svg",
        "default_logo_url": "/static/badges/platform-admin.svg",
        "tier": "Affiliated Org Admin",
        "customizable": False,
    },
    "ON_PREM_ADMIN": {
        "role": "ON_PREM_ADMIN",
        "label": "On-Prem Admin",
        "emblem_name": "Edge Fortress Shield",
        "logo_url": "/static/badges/on-prem-admin.svg",
        "default_logo_url": "/static/badges/on-prem-admin.svg",
        "tier": "Affiliated Org Admin",
        "customizable": False,
    },
    "CENTRAL_ADMIN": {
        "role": "CENTRAL_ADMIN",
        "label": "Org Admin",
        "emblem_name": "Institutional Crown",
        "logo_url": "/static/badges/org-admin.svg",
        "default_logo_url": "/static/badges/org-admin.svg",
        "tier": "Organisation Level",
        "customizable": False,
    },
    "FACILITY_MANAGER": {
        "role": "FACILITY_MANAGER",
        "label": "Manager",
        "emblem_name": "Operations Gear",
        "logo_url": "/static/badges/manager.svg",
        "default_logo_url": "/static/badges/manager.svg",
        "tier": "Organisation Level",
        "customizable": False,
    },
    "INSTRUCTOR": {
        "role": "INSTRUCTOR",
        "label": "Teacher",
        "emblem_name": "Academic Crest",
        "logo_url": "/static/badges/teacher.svg",
        "default_logo_url": "/static/badges/teacher.svg",
        "tier": "Organisation Level",
        "customizable": False,
    },
    "STANDARD_USER": {
        "role": "STANDARD_USER",
        "label": "Member",
        "emblem_name": "Verified Member",
        "logo_url": "/static/badges/member.svg",
        "default_logo_url": "/static/badges/member.svg",
        "tier": "Organisation Level",
        "customizable": False,
    },
}

ALLOWED_LOGO_PREFIXES = (
    "/static/badges/",
    "https://",
    "data:image/png;base64,",
    "data:image/jpeg;base64,",
    "data:image/jpg;base64,",
    "data:image/webp;base64,",
    "data:image/svg+xml;base64,",
)


# ------------------------------------------------------------------
# Section 6: Granular Custom Role Permission Catalog (Org-Scoped Only)
# ------------------------------------------------------------------
ORG_CUSTOM_PERMISSION_CATALOG: List[Dict[str, Any]] = [
    {
        "key": "view_specific_info",
        "category": "Information & Records",
        "label": "View specific information",
        "description": "View assigned class, batch, or department details and schedules.",
        "module": "Assigned Class & Dept Info",
    },
    {
        "key": "add_new_info",
        "category": "Information & Records",
        "label": "Add new information",
        "description": "Create new records, notices, or class/department updates.",
        "module": "Information & Records",
    },
    {
        "key": "edit_existing_info",
        "category": "Information & Records",
        "label": "Edit existing information",
        "description": "Modify existing records or announcements within assigned scope.",
        "module": "Information & Records",
    },
    {
        "key": "delete_info",
        "category": "Information & Records",
        "label": "Delete information",
        "description": "Delete records or announcements within assigned scope.",
        "module": "Information & Records",
    },
    {
        "key": "approve_reject_requests",
        "category": "Requests & Tasks",
        "label": "Approve or reject requests",
        "description": "Approve or decline room, leave, or internal member requests.",
        "module": "Requests & Approvals",
    },
    {
        "key": "manage_assigned_tasks",
        "category": "Requests & Tasks",
        "label": "Manage assigned tasks",
        "description": "Create, assign, and track class or departmental activities and tasks.",
        "module": "Assigned Tasks & Activities",
    },
    {
        "key": "manage_assigned_classes_depts",
        "category": "Classes, Departments & Attendance",
        "label": "Manage assigned classes or departments",
        "description": "Coordinate sections, timetables, and operations for assigned classes/departments only.",
        "module": "Classes & Departments",
    },
    {
        "key": "view_attendance_records",
        "category": "Classes, Departments & Attendance",
        "label": "View attendance records",
        "description": "View attendance logs and participation summaries for assigned groups.",
        "module": "Attendance Records",
    },
    {
        "key": "manage_attendance",
        "category": "Classes, Departments & Attendance",
        "label": "Manage attendance",
        "description": "Submit, update, or verify attendance records for assigned classes.",
        "module": "Attendance Management",
    },
    {
        "key": "view_exam_records",
        "category": "Examinations & Assessments",
        "label": "View examination records",
        "description": "View exam schedules, seating plans, and assessment logs.",
        "module": "Examination Records",
    },
    {
        "key": "manage_exam_activities",
        "category": "Examinations & Assessments",
        "label": "Manage examination-related activities",
        "description": "Coordinate exam halls, invigilation rosters, and assessment workflows.",
        "module": "Examination Coordination",
    },
    {
        "key": "communicate_selected_members",
        "category": "Communication & Analytics",
        "label": "Communicate with selected members",
        "description": "Send announcements or messages to assigned classmates, teachers, or teams.",
        "module": "Group Communications",
    },
    {
        "key": "access_reports_analytics",
        "category": "Communication & Analytics",
        "label": "Access reports and analytics",
        "description": "View operational reports and space/attendance analytics for assigned scope.",
        "module": "Reports & Analytics",
    },
    {
        "key": "invite_manage_members",
        "category": "Member Administration (Explicit Opt-In)",
        "label": "Invite or manage other members",
        "description": "Invite or manage members within this organisation (explicit opt-in; never grants platform or cross-org authority).",
        "module": "Member Management",
    },
]

ORG_CUSTOM_PERMISSION_KEYS = {p["key"] for p in ORG_CUSTOM_PERMISSION_CATALOG}
ORG_CUSTOM_PERMISSION_BY_KEY = {p["key"]: p for p in ORG_CUSTOM_PERMISSION_CATALOG}

# Hard-blocked platform/cross-org escalation keys that can NEVER exist in any org custom role
FORBIDDEN_CUSTOM_ROLE_PERMISSIONS = {
    "modify_master_owner",
    "override_master_owner",
    "manage_master_admins",
    "manage_platform_admins",
    "cross_org_access",
    "access_other_organisations",
    "modify_platform_settings",
}


def _normalize_custom_role_permissions(raw_perms: Optional[Dict[str, Any]]) -> Dict[str, str]:
    """
    Normalizes every catalog permission to tri-state 'ALLOW' | 'DENY' | 'INHERIT'.
    - Omitted permissions default to 'INHERIT' so they can inherit from a parent role
      or fall through cleanly to Priority 8 (Default Deny) without triggering Priority 4
      (Explicit Role DENY) across unrelated roles in multi-role assignments.
    - Blocks any forbidden platform/cross-org escalation or unknown permission key.
    """
    normalized = {k: "INHERIT" for k in ORG_CUSTOM_PERMISSION_KEYS}
    if not raw_perms:
        return normalized
    if not isinstance(raw_perms, dict):
        raise ValueError("permissions must be a mapping of permission_key -> 'ALLOW' | 'DENY' | 'INHERIT' (or boolean).")
    for k, v in raw_perms.items():
        key = str(k).strip()
        if key in FORBIDDEN_CUSTOM_ROLE_PERMISSIONS:
            raise PermissionDeniedError(
                f"Security Policy Violation: Custom roles cannot grant platform or cross-organisation permission '{key}'."
            )
        if key not in ORG_CUSTOM_PERMISSION_KEYS:
            raise PermissionDeniedError(
                f"Security Policy Violation: Unknown or unauthorized permission '{key}' cannot be granted in an organisational custom role."
            )
        if isinstance(v, bool):
            normalized[key] = "ALLOW" if v else "DENY"
        else:
            val = str(v).strip().upper()
            if val not in {"ALLOW", "DENY", "INHERIT"}:
                raise ValueError(f"Permission '{key}' must be 'ALLOW', 'DENY', or 'INHERIT'.")
            normalized[key] = val
    return normalized


def build_default_org_custom_roles(organizations: Dict[str, Dict[str, Any]], now: str) -> Dict[str, Dict[str, Dict[str, Any]]]:
    """Seeds realistic organisation-specific custom roles with parent-child inheritance (CR -> ACR, HOD, Exam Coordinator, etc.)."""
    roles: Dict[str, Dict[str, Dict[str, Any]]] = {tid: {} for tid in organizations}
    if "horizon-univ" in roles:
        roles["horizon-univ"] = {
            "crole-cr": {
                "role_id": "crole-cr",
                "tenant_id": "horizon-univ",
                "name": "Class Representative (CR)",
                "description": "Student representative for an assigned class section. Can view class info, submit attendance updates, communicate with classmates, and coordinate class tasks — zero access to other classes, org settings, or admin controls.",
                "scope_label": "Assigned Class Only (CS-2026 Section A)",
                "parent_role_id": None,
                "status": "ACTIVE",
                "permissions": _normalize_custom_role_permissions({
                    "view_specific_info": "ALLOW",
                    "view_attendance_records": "ALLOW",
                    "manage_attendance": "ALLOW",
                    "communicate_selected_members": "ALLOW",
                    "manage_assigned_tasks": "ALLOW",
                    "delete_info": "DENY",
                    "invite_manage_members": "DENY",
                }),
                "created_by_role": "CENTRAL_ADMIN",
                "created_at": now,
                "updated_at": now,
            },
            "crole-jcr": {
                "role_id": "crole-jcr",
                "tenant_id": "horizon-univ",
                "name": "Junior Class Representative (JCR)",
                "description": "Child role inheriting class view, attendance, communication, and task permissions from Class Representative (CR), while explicitly restricting approvals, exam activities, and deletions.",
                "scope_label": "Assigned Class Only (CS-2026 Section A — Junior Rep)",
                "parent_role_id": "crole-cr",
                "status": "ACTIVE",
                "permissions": _normalize_custom_role_permissions({
                    "approve_reject_requests": "DENY",
                    "delete_info": "DENY",
                    "manage_exam_activities": "DENY",
                }),
                "created_by_role": "CENTRAL_ADMIN",
                "created_at": now,
                "updated_at": now,
            },
            "crole-hod": {
                "role_id": "crole-hod",
                "tenant_id": "horizon-univ",
                "name": "Head of Department (HOD)",
                "description": "Departmental academic lead with approval, timetable, attendance, exam visibility, and analytics authority strictly within their assigned department.",
                "scope_label": "Computer Science Department",
                "parent_role_id": None,
                "status": "ACTIVE",
                "permissions": _normalize_custom_role_permissions({
                    "view_specific_info": "ALLOW",
                    "add_new_info": "ALLOW",
                    "edit_existing_info": "ALLOW",
                    "approve_reject_requests": "ALLOW",
                    "manage_assigned_classes_depts": "ALLOW",
                    "view_attendance_records": "ALLOW",
                    "view_exam_records": "ALLOW",
                    "communicate_selected_members": "ALLOW",
                    "manage_assigned_tasks": "ALLOW",
                    "access_reports_analytics": "ALLOW",
                }),
                "created_by_role": "CENTRAL_ADMIN",
                "created_at": now,
                "updated_at": now,
            },
            "crole-exam": {
                "role_id": "crole-exam",
                "tenant_id": "horizon-univ",
                "name": "Examination Coordinator",
                "description": "Coordinates exam halls, schedules, and assessment workflows without modifying org settings or member rosters.",
                "scope_label": "East Academic Block Examinations",
                "parent_role_id": None,
                "status": "ACTIVE",
                "permissions": _normalize_custom_role_permissions({
                    "view_specific_info": "ALLOW",
                    "approve_reject_requests": "ALLOW",
                    "view_exam_records": "ALLOW",
                    "manage_exam_activities": "ALLOW",
                    "communicate_selected_members": "ALLOW",
                    "access_reports_analytics": "ALLOW",
                }),
                "created_by_role": "CENTRAL_ADMIN",
                "created_at": now,
                "updated_at": now,
            },
        }
    if "apex-coaching" in roles:
        roles["apex-coaching"] = {
            "crole-att": {
                "role_id": "crole-att",
                "tenant_id": "apex-coaching",
                "name": "Attendance Manager",
                "description": "Manages daily batch attendance records and parent/student attendance alerts.",
                "scope_label": "JEE / NEET Batches",
                "parent_role_id": None,
                "status": "ACTIVE",
                "permissions": _normalize_custom_role_permissions({
                    "view_specific_info": "ALLOW",
                    "view_attendance_records": "ALLOW",
                    "manage_attendance": "ALLOW",
                    "communicate_selected_members": "ALLOW",
                    "access_reports_analytics": "ALLOW",
                }),
                "created_by_role": "CENTRAL_ADMIN",
                "created_at": now,
                "updated_at": now,
            },
            "crole-sr-teacher": {
                "role_id": "crole-sr-teacher",
                "tenant_id": "apex-coaching",
                "name": "Senior Teacher",
                "description": "Senior faculty lead for assigned coaching batches with syllabus, attendance, and test oversight.",
                "scope_label": "Physics & Biology Batches",
                "parent_role_id": None,
                "status": "ACTIVE",
                "permissions": _normalize_custom_role_permissions({
                    "view_specific_info": "ALLOW",
                    "add_new_info": "ALLOW",
                    "edit_existing_info": "ALLOW",
                    "manage_assigned_classes_depts": "ALLOW",
                    "view_attendance_records": "ALLOW",
                    "view_exam_records": "ALLOW",
                    "communicate_selected_members": "ALLOW",
                    "manage_assigned_tasks": "ALLOW",
                }),
                "created_by_role": "CENTRAL_ADMIN",
                "created_at": now,
                "updated_at": now,
            },
        }
    return roles


def build_default_role_badges() -> Dict[str, Dict[str, Any]]:
    return copy.deepcopy(DEFAULT_ROLE_BADGES)


def build_default_governance_state(organizations: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """Create initial persistent governance state with privacy-by-default settings."""
    owner_email = os.getenv("MASTER_OWNER_EMAIL", "").strip().lower()
    now = iso_now()

    master_owner = {
        "owner_id": "master-owner-root",
        "display_name": "Jeel Patel (Master Owner)",
        "role": "MASTER_OWNER",
        "email": owner_email,
        "protected": True,
        "immutable_guard": "NO_ADMIN_OVERRIDE",
        "created_at": now,
    }

    # Platform & On-Premise Administrators (privacy-by-default: opt-in email/contact)
    platform_admins: Dict[str, Dict[str, Any]] = {
        "padm-01": {
            "admin_id": "padm-01",
            "display_name": "Aarav Mehta",
            "admin_type": "PLATFORM_ADMIN",
            "status": "ACTIVE",
            "org_id": "horizon-univ",
            "org_name": "Horizon University (East Academic Block)",
            "deployment_scope": "Cloud SaaS & BYOC Control Plane",
            "email": "aarav.mehta@horizon.edu",
            "phone": "+91-98250-11223",
            "residential_address": "14 Satellite Park, Ahmedabad, GJ",
            "share_email_with_owner": True,     # Voluntarily shared email
            "share_contact_with_owner": False,  # Kept phone private
            "keep_address_private": True,       # Always private from Master Owner
            "appointed_at": now,
            "updated_at": now,
        },
        "padm-02": {
            "admin_id": "padm-02",
            "display_name": "Priya Nair",
            "admin_type": "ON_PREM_ADMIN",
            "status": "ACTIVE",
            "org_id": "apex-coaching",
            "org_name": "Apex JEE/NEET Coaching Institute (Ahmedabad)",
            "deployment_scope": "On-Premise Edge Node (SG Highway)",
            "email": "priya.nair@apexcoaching.in",
            "phone": "+91-98980-44556",
            "residential_address": "8B Bodakdev Enclave, Ahmedabad, GJ",
            "share_email_with_owner": False,    # Kept email private by default
            "share_contact_with_owner": False,  # Kept phone private by default
            "keep_address_private": True,       # Always private from Master Owner
            "appointed_at": now,
            "updated_at": now,
        },
    }

    # Chosen Master Admins (exclusively appointed/managed/removed by Master Owner;
    # cannot touch Master Owner or peer Master Admins, can manage Platform & On-Prem Admins below them)
    master_admins: Dict[str, Dict[str, Any]] = {
        "madm-01": {
            "master_admin_id": "madm-01",
            "provider_id": "sp-team-infra",
            "display_name": "Rohan Kulkarni",
            "email": "rohan.kulkarni@omnispace.io",
            "title": "Chosen Master Admin — Deployment & Security Engineer",
            "role": "MASTER_ADMIN",
            "status": "ACTIVE",
            "appointed_by": "MASTER_OWNER",
            "appointed_at": now,
            "updated_at": now,
        },
        "madm-02": {
            "master_admin_id": "madm-02",
            "provider_id": "sp-team-ops",
            "display_name": "Ananya Deshmukh",
            "email": "ananya.deshmukh@omnispace.io",
            "title": "Chosen Master Admin — Institutional Onboarding Specialist",
            "role": "MASTER_ADMIN",
            "status": "ACTIVE",
            "appointed_by": "MASTER_OWNER",
            "appointed_at": now,
            "updated_at": now,
        },
    }

    # Service Provider Team (Master Owner + chosen Master Admins organisations may optionally appoint)
    service_provider_team: Dict[str, Dict[str, Any]] = {
        "sp-master-owner": {
            "provider_id": "sp-master-owner",
            "display_name": "Jeel Patel (Master Owner)",
            "title": "Original Platform Owner & Principal Architect",
            "is_master_owner": True,
            "status": "ACTIVE",
            "added_at": now,
        },
        "sp-team-infra": {
            "provider_id": "sp-team-infra",
            "display_name": "Rohan Kulkarni",
            "title": "Chosen Master Admin — Deployment & Security Engineer",
            "is_master_owner": False,
            "status": "ACTIVE",
            "added_at": now,
        },
        "sp-team-ops": {
            "provider_id": "sp-team-ops",
            "display_name": "Ananya Deshmukh",
            "title": "Chosen Master Admin — Institutional Onboarding Specialist",
            "is_master_owner": False,
            "status": "ACTIVE",
            "added_at": now,
        },
    }

    # Independent Organisation Workspaces (strictly isolated; ZERO Master Owner notifications)
    org_workspaces: Dict[str, Dict[str, Any]] = {}
    for tid, org in organizations.items():
        org_workspaces[tid] = {
            "tenant_id": tid,
            "workspace_name": f"{org.get('name', tid)} Private Workspace",
            "allow_additional_org_admins": True,
            "max_org_admins": 5,
            "privacy_shield_enabled": True,
            "master_owner_default_access": "BLOCKED",
            "notify_master_owner_on_member_changes": False,
            "internal_notes": "Strictly isolated institutional workspace. Internal records and member rosters are private to this organisation.",
            "updated_at": now,
        }

    # Tenant-Isolated Organisation Members (completely invisible to Master Owner by default)
    org_members: Dict[str, List[Dict[str, Any]]] = {
        "horizon-univ": [
            {
                "member_id": "mem-hz-01",
                "tenant_id": "horizon-univ",
                "display_name": "Dr. Kavita Sharma",
                "email": "kavita.sharma@horizon.edu",
                "role": "CENTRAL_ADMIN",
                "department": "Registrar & Campus Administration",
                "permissions": list(ORG_MEMBER_DEFAULT_PERMISSIONS["CENTRAL_ADMIN"]),
                "status": "ACTIVE",
                "created_at": now,
            },
            {
                "member_id": "mem-hz-02",
                "tenant_id": "horizon-univ",
                "display_name": "Prof. Vikram Rao",
                "email": "vikram.rao@horizon.edu",
                "role": "INSTRUCTOR",
                "department": "Computer Science",
                "permissions": list(ORG_MEMBER_DEFAULT_PERMISSIONS["INSTRUCTOR"]),
                "status": "ACTIVE",
                "created_at": now,
            },
            {
                "member_id": "mem-hz-03",
                "tenant_id": "horizon-univ",
                "display_name": "Neha Joshi",
                "email": "neha.joshi@horizon.edu",
                "role": "FACILITY_MANAGER",
                "department": "East Block Operations",
                "permissions": list(ORG_MEMBER_DEFAULT_PERMISSIONS["FACILITY_MANAGER"]),
                "status": "ACTIVE",
                "created_at": now,
            },
        ],
        "apex-coaching": [
            {
                "member_id": "mem-ap-01",
                "tenant_id": "apex-coaching",
                "display_name": "Siddharth Patel",
                "email": "siddharth@apexcoaching.in",
                "role": "CENTRAL_ADMIN",
                "department": "Academic Director",
                "permissions": list(ORG_MEMBER_DEFAULT_PERMISSIONS["CENTRAL_ADMIN"]),
                "status": "ACTIVE",
                "created_at": now,
            },
            {
                "member_id": "mem-ap-02",
                "tenant_id": "apex-coaching",
                "display_name": "Dr. Meera Iyer",
                "email": "meera.iyer@apexcoaching.in",
                "role": "INSTRUCTOR",
                "department": "NEET Biology Faculty",
                "permissions": list(ORG_MEMBER_DEFAULT_PERMISSIONS["INSTRUCTOR"]),
                "status": "ACTIVE",
                "created_at": now,
            },
        ],
    }

    # Voluntary Service Provider Appointments (none by default — strict privacy-by-default)
    org_service_provider_grants: Dict[str, Dict[str, Any]] = {}

    # Platform-level audit log (strictly platform admin changes ONLY — ZERO org member/activity events)
    platform_audit_log: List[Dict[str, Any]] = [
        {
            "id": "paud-boot",
            "timestamp": now,
            "actor_role": "MASTER_OWNER",
            "action": "PLATFORM_GOVERNANCE_INITIALIZED",
            "summary": "3-tier RBAC & Organisational Privacy Firewall initialized (default org access: BLOCKED).",
        }
    ]

    # Org-private activity log (isolated per tenant_id, NEVER visible to Master Owner by default)
    org_private_activity: Dict[str, List[Dict[str, Any]]] = {
        tid: [
            {
                "id": f"oact-{tid}-init",
                "timestamp": now,
                "action": "WORKSPACE_CREATED",
                "summary": "Independent organisation workspace initialized with Privacy Shield active.",
            }
        ]
        for tid in organizations
    }

    return {
        "master_owner": master_owner,
        "master_admins": master_admins,
        "platform_admins": platform_admins,
        "service_provider_team": service_provider_team,
        "org_workspaces": org_workspaces,
        "org_members": org_members,
        "org_service_provider_grants": org_service_provider_grants,
        "platform_audit_log": platform_audit_log,
        "org_private_activity": org_private_activity,
        "org_custom_roles": build_default_org_custom_roles(organizations, now),
        "org_permission_history": {
            tid: [
                {
                    "id": f"phist-{tid}-init",
                    "timestamp": now,
                    "actor_role": "CENTRAL_ADMIN",
                    "action": "CUSTOM_ROLES_INITIALIZED",
                    "summary": "Organisation custom role & granular permission engine initialized (isolated from Master Owner).",
                }
            ]
            for tid in organizations
        },
        "role_badges": build_default_role_badges(),
    }


class GovernanceEngine:
    """Enforces strict 3-tier Platform vs Organisation RBAC, Privacy Firewall, and Voluntary Service Provider Grants."""

    def __init__(self, store: OmniSpaceStore) -> None:
        self.store = store
        self._ensure_state()

    def _ensure_state(self) -> Dict[str, Any]:
        gov = getattr(self.store, "governance_state", None)
        if not isinstance(gov, dict) or "master_owner" not in gov:
            gov = build_default_governance_state(self.store.organizations)
            self.store.governance_state = gov
        if "master_admins" not in gov or not isinstance(gov.get("master_admins"), dict):
            now = iso_now()
            seeded_ma: Dict[str, Dict[str, Any]] = {}
            idx = 1
            for pid, sp in gov.get("service_provider_team", {}).items():
                if sp.get("is_master_owner"):
                    continue
                mid = f"madm-{idx:02d}"
                seeded_ma[mid] = {
                    "master_admin_id": mid,
                    "provider_id": pid,
                    "display_name": sp.get("display_name", mid),
                    "email": "",
                    "title": sp.get("title", "Chosen Master Admin"),
                    "role": "MASTER_ADMIN",
                    "status": sp.get("status", "ACTIVE"),
                    "appointed_by": "MASTER_OWNER",
                    "appointed_at": sp.get("added_at", now),
                    "updated_at": now,
                }
                idx += 1
            gov["master_admins"] = seeded_ma
        badges = gov.setdefault("role_badges", build_default_role_badges())
        for role_key, default_meta in DEFAULT_ROLE_BADGES.items():
            if role_key not in badges:
                badges[role_key] = copy.deepcopy(default_meta)
        # Ensure every registered organization has an isolated workspace entry
        for tid, org in self.store.organizations.items():
            if tid not in gov["org_workspaces"]:
                gov["org_workspaces"][tid] = {
                    "tenant_id": tid,
                    "workspace_name": f"{org.get('name', tid)} Private Workspace",
                    "allow_additional_org_admins": True,
                    "max_org_admins": 5,
                    "privacy_shield_enabled": True,
                    "master_owner_default_access": "BLOCKED",
                    "notify_master_owner_on_member_changes": False,
                    "internal_notes": "Strictly isolated institutional workspace.",
                    "updated_at": iso_now(),
                }
            gov["org_workspaces"][tid].setdefault("allow_multiple_custom_roles", True)
            gov["org_workspaces"][tid].setdefault("org_security_restrictions", [])
            gov["org_members"].setdefault(tid, [])
            for m in gov["org_members"][tid]:
                m.setdefault("custom_role_ids", [])
                m.setdefault("individual_permissions", {})
            gov["org_private_activity"].setdefault(tid, [])
        if "org_custom_roles" not in gov or not isinstance(gov.get("org_custom_roles"), dict):
            gov["org_custom_roles"] = build_default_org_custom_roles(self.store.organizations, iso_now())
        if "org_permission_history" not in gov or not isinstance(gov.get("org_permission_history"), dict):
            gov["org_permission_history"] = {tid: [] for tid in self.store.organizations}
        for tid in self.store.organizations:
            gov["org_custom_roles"].setdefault(tid, {})
            for r in gov["org_custom_roles"][tid].values():
                r.setdefault("parent_role_id", None)
            gov["org_permission_history"].setdefault(tid, [])
        return gov

    def _log_platform_event(self, actor_role: str, action: str, summary: str) -> None:
        """Records ONLY platform-level administration events (never org member or private org events)."""
        gov = self._ensure_state()
        gov["platform_audit_log"].insert(0, {
            "id": f"paud-{str(uuid.uuid4())[:8]}",
            "timestamp": iso_now(),
            "actor_role": actor_role,
            "action": action,
            "summary": summary,
        })
        gov["platform_audit_log"] = gov["platform_audit_log"][:100]

    def _log_org_private_event(self, tenant_id: str, action: str, summary: str) -> None:
        """Records private organisation activity strictly inside that org's isolated log (ZERO Master Owner notification)."""
        gov = self._ensure_state()
        log = gov["org_private_activity"].setdefault(tenant_id, [])
        log.insert(0, {
            "id": f"oact-{str(uuid.uuid4())[:8]}",
            "timestamp": iso_now(),
            "action": action,
            "summary": summary,
        })
        gov["org_private_activity"][tenant_id] = log[:100]

    # ------------------------------------------------------------------
    # Guard Helpers
    # ------------------------------------------------------------------
    def assert_master_owner(self, actor_role: str) -> None:
        if actor_role != "MASTER_OWNER":
            raise PermissionDeniedError(
                f"Platform Governance Violation: Role '{actor_role}' is denied. Exclusive MASTER_OWNER authority required."
            )

    def assert_master_level(self, actor_role: str) -> None:
        if actor_role not in SERVICE_PROVIDER_ROLES:
            raise PermissionDeniedError(
                f"Hierarchy Violation: Role '{actor_role}' is denied. Only MASTER_OWNER or a chosen MASTER_ADMIN can manage admins below them."
            )

    def assert_immutable_master_owner(self, target_id: str, actor_role: str, attempted_action: str) -> None:
        gov = self._ensure_state()
        owner = gov["master_owner"]
        if str(target_id).strip().lower() in {
            owner["owner_id"].lower(),
            owner["email"].lower(),
            "master_owner",
            "master-owner",
        }:
            raise PermissionDeniedError(
                f"Immutable Master Owner Protection: Role '{actor_role}' cannot {attempted_action} "
                f"the Master Owner account or override Master Owner privileges."
            )

    def sanitize_admin_for_master_owner(self, admin: Dict[str, Any]) -> Dict[str, Any]:
        """
        Privacy-by-Default Projection for Master Owner:
        - Always shows display_name, admin_type, status, org affiliation, deployment_scope.
        - Shows email ONLY if admin voluntarily enabled share_email_with_owner.
        - Shows phone/contact ONLY if admin voluntarily enabled share_contact_with_owner.
        - NEVER exposes residential_address to Master Owner.
        """
        share_email = bool(admin.get("share_email_with_owner", False))
        share_contact = bool(admin.get("share_contact_with_owner", False))
        return {
            "admin_id": admin["admin_id"],
            "display_name": admin["display_name"],
            "admin_type": admin["admin_type"],
            "status": admin["status"],
            "org_id": admin["org_id"],
            "org_name": admin["org_name"],
            "deployment_scope": admin.get("deployment_scope", ""),
            "share_email_with_owner": share_email,
            "share_contact_with_owner": share_contact,
            "email": admin.get("email", "") if share_email else "Private (Not Shared)",
            "phone": admin.get("phone", "") if share_contact else "Private (Not Shared)",
            "residential_address": "Private (Always Protected)",
            "appointed_at": admin.get("appointed_at"),
            "updated_at": admin.get("updated_at"),
        }

    # ------------------------------------------------------------------
    # 1. Master Owner (Platform Owner) Operations
    # ------------------------------------------------------------------
    def get_master_owner_dashboard(self, actor_role: str) -> Dict[str, Any]:
        """
        Returns ONLY platform-level governance data to Master Owner:
        - Master Owner profile & immutability status
        - All registered Platform & On-Premise Admins (with privacy-filtered contact details)
        - Service Provider Team roster
        - High-level Organisation Privacy-Shield Registry (ID, name, tier, voluntary provider status ONLY —
          ZERO member rosters, ZERO internal records, ZERO private org data!)
        - Platform-level audit log (ZERO org member events)
        """
        self.assert_master_owner(actor_role)
        gov = self._ensure_state()

        sanitized_admins = [
            self.sanitize_admin_for_master_owner(a)
            for a in gov["platform_admins"].values()
        ]

        # High-level platform registry ONLY (strictly zero private org records or member counts/names)
        org_registry = []
        for tid, org in self.store.organizations.items():
            grant = gov["org_service_provider_grants"].get(tid)
            active_grant = grant if (grant and grant.get("status") == "ACTIVE") else None
            ws = gov["org_workspaces"].get(tid, {})
            org_registry.append({
                "tenant_id": tid,
                "name": org.get("name", tid),
                "deployment_tier": org.get("deployment_tier", "SAAS"),
                "privacy_shield_enabled": bool(ws.get("privacy_shield_enabled", True)),
                "private_data_access": (
                    f"VOLUNTARY_GRANT ({', '.join(active_grant['granted_permissions'])})"
                    if active_grant
                    else "BLOCKED (Isolated Organisation)"
                ),
                "appointed_service_provider": (
                    active_grant["provider_name"] if active_grant else "None Appointed"
                ),
            })

        return {
            "master_owner": copy.deepcopy(gov["master_owner"]),
            "fundamental_principle": "You own and control the platform, not the organisations operating on it.",
            "master_admins": sorted(copy.deepcopy(list(gov["master_admins"].values())), key=lambda x: x["master_admin_id"]),
            "platform_admins": sorted(sanitized_admins, key=lambda x: x["admin_id"]),
            "service_provider_team": list(gov["service_provider_team"].values()),
            "organisation_registry": org_registry,
            "platform_audit_log": gov["platform_audit_log"][:25],
            "privacy_boundaries": {
                "can_manage_master_admins": True,
                "can_manage_platform_admins": True,
                "can_view_org_private_data": False,
                "can_view_org_members_by_default": False,
                "receives_org_member_notifications": False,
                "can_view_admin_residential_address": False,
            },
        }

    # ------------------------------------------------------------------
    # 1B. Dedicated Personal Admin Control (Master Owner & Chosen Master Admin)
    # ------------------------------------------------------------------
    def get_personal_admin_control(self, actor_role: str) -> Dict[str, Any]:
        """
        Dedicated Personal Admin Control payload for MASTER_OWNER and chosen MASTER_ADMIN:
        - MASTER_OWNER: Full exclusive control over chosen MASTER_ADMINs AND admins below them
          (PLATFORM_ADMIN, ON_PREM_ADMIN). Immutable against all admins.
        - MASTER_ADMIN: Full control over admins below them (PLATFORM_ADMIN, ON_PREM_ADMIN).
          Strictly blocked from touching MASTER_OWNER or adding/suspending/removing peer MASTER_ADMINs.
        - All lower roles: Blocked (HTTP 403).
        """
        self.assert_master_level(actor_role)
        gov = self._ensure_state()
        sanitized_lower = sorted(
            [self.sanitize_admin_for_master_owner(a) for a in gov["platform_admins"].values()],
            key=lambda x: x["admin_id"],
        )
        master_admins_list = sorted(
            copy.deepcopy(list(gov["master_admins"].values())),
            key=lambda x: x["master_admin_id"],
        )
        is_owner = actor_role == "MASTER_OWNER"
        return {
            "actor_role": actor_role,
            "console_title": (
                "Master Owner — Personal Admin Control (Shadow Wolf)"
                if is_owner
                else "Master Admin — Personal Admin Control"
            ),
            "command_tier": "TIER_0_MASTER_OWNER" if is_owner else "TIER_1_MASTER_ADMIN",
            "badge": copy.deepcopy(gov["role_badges"].get(actor_role, {})),
            "master_owner": copy.deepcopy(gov["master_owner"]),
            "capabilities": {
                "can_choose_or_remove_master_admins": is_owner,
                "can_manage_lower_admins": True,
                "can_touch_master_owner": False,
                "can_modify_peer_master_admins": is_owner,
                "org_private_data_blocked_by_default": True,
            },
            "master_admins": master_admins_list,
            "lower_admins": sanitized_lower,
            "platform_audit_log": gov["platform_audit_log"][:15],
        }

    def add_master_admin(
        self,
        actor_role: str,
        display_name: str,
        email: str = "",
        title: str = "Chosen Master Admin — Service Provider Team",
    ) -> Dict[str, Any]:
        """Exclusively allows MASTER_OWNER to choose/appoint a new MASTER_ADMIN."""
        self.assert_master_owner(actor_role)
        clean_name = display_name.strip()
        if not clean_name:
            raise ValueError("Master Admin display_name is required.")
        gov = self._ensure_state()
        mid = f"madm-{str(uuid.uuid4())[:6]}"
        pid = f"sp-{str(uuid.uuid4())[:6]}"
        now = iso_now()
        clean_title = title.strip() or "Chosen Master Admin — Service Provider Team"
        record = {
            "master_admin_id": mid,
            "provider_id": pid,
            "display_name": clean_name,
            "email": email.strip().lower(),
            "title": clean_title,
            "role": "MASTER_ADMIN",
            "status": "ACTIVE",
            "appointed_by": "MASTER_OWNER",
            "appointed_at": now,
            "updated_at": now,
        }
        gov["master_admins"][mid] = record
        gov["service_provider_team"][pid] = {
            "provider_id": pid,
            "display_name": clean_name,
            "title": clean_title,
            "is_master_owner": False,
            "status": "ACTIVE",
            "added_at": now,
        }
        self._log_platform_event(
            actor_role,
            "MASTER_ADMIN_CHOSEN",
            f"Master Owner chose {clean_name} as MASTER_ADMIN ({clean_title}).",
        )
        return copy.deepcopy(record)

    def update_master_admin_status(
        self,
        actor_role: str,
        master_admin_id: str,
        status: str,
    ) -> Dict[str, Any]:
        """Exclusively allows MASTER_OWNER to suspend or reactivate a chosen MASTER_ADMIN."""
        self.assert_immutable_master_owner(master_admin_id, actor_role, f"change status to {status} for")
        self.assert_master_owner(actor_role)
        norm_status = status.strip().upper()
        if norm_status not in {"ACTIVE", "SUSPENDED"}:
            raise ValueError("status must be 'ACTIVE' or 'SUSPENDED'.")
        gov = self._ensure_state()
        ma = gov["master_admins"].get(master_admin_id)
        if not ma:
            raise TenantIsolationError(f"Chosen Master Admin '{master_admin_id}' not found.")
        ma["status"] = norm_status
        ma["updated_at"] = iso_now()
        pid = ma.get("provider_id")
        if pid and pid in gov["service_provider_team"]:
            gov["service_provider_team"][pid]["status"] = norm_status
        self._log_platform_event(
            actor_role,
            f"MASTER_ADMIN_{norm_status}",
            f"Master Owner set chosen MASTER_ADMIN {ma['display_name']} status to {norm_status}.",
        )
        return copy.deepcopy(ma)

    def remove_master_admin(self, actor_role: str, master_admin_id: str) -> Dict[str, Any]:
        """Exclusively allows MASTER_OWNER to remove a chosen MASTER_ADMIN."""
        self.assert_immutable_master_owner(master_admin_id, actor_role, "remove")
        self.assert_master_owner(actor_role)
        gov = self._ensure_state()
        ma = gov["master_admins"].pop(master_admin_id, None)
        if not ma:
            raise TenantIsolationError(f"Chosen Master Admin '{master_admin_id}' not found.")
        pid = ma.get("provider_id")
        if pid:
            gov["service_provider_team"].pop(pid, None)
            for grant in gov["org_service_provider_grants"].values():
                if grant.get("provider_id") == pid and grant.get("status") == "ACTIVE":
                    grant["status"] = "REVOKED"
                    grant["revoked_at"] = iso_now()
        self._log_platform_event(
            actor_role,
            "MASTER_ADMIN_REMOVED",
            f"Master Owner removed chosen MASTER_ADMIN {ma['display_name']}.",
        )
        return {"removed": True, "master_admin_id": master_admin_id, "display_name": ma["display_name"]}

    def add_platform_admin(
        self,
        actor_role: str,
        display_name: str,
        admin_type: str,
        org_id: str,
        deployment_scope: str = "Platform Infrastructure",
        email: str = "",
        phone: str = "",
        share_email_with_owner: bool = False,
        share_contact_with_owner: bool = False,
    ) -> Dict[str, Any]:
        self.assert_master_level(actor_role)
        norm_type = admin_type.strip().upper()
        if norm_type not in PLATFORM_ADMIN_TYPES:
            raise ValueError(f"admin_type must be one of {sorted(PLATFORM_ADMIN_TYPES)}.")
        clean_name = display_name.strip()
        if not clean_name:
            raise ValueError("Administrator display_name is required.")

        org = self.store.organizations.get(org_id)
        org_name = org["name"] if org else org_id.strip() or "Independent Deployment"

        gov = self._ensure_state()
        admin_id = f"padm-{str(uuid.uuid4())[:6]}"
        now = iso_now()
        record = {
            "admin_id": admin_id,
            "display_name": clean_name,
            "admin_type": norm_type,
            "status": "ACTIVE",
            "org_id": org_id,
            "org_name": org_name,
            "deployment_scope": deployment_scope.strip() or "Platform Infrastructure",
            "email": email.strip().lower(),
            "phone": phone.strip(),
            "residential_address": "",
            "share_email_with_owner": bool(share_email_with_owner),
            "share_contact_with_owner": bool(share_contact_with_owner),
            "keep_address_private": True,
            "appointed_by": actor_role,
            "appointed_at": now,
            "updated_at": now,
        }
        gov["platform_admins"][admin_id] = record
        self._log_platform_event(
            actor_role,
            "PLATFORM_ADMIN_APPOINTED",
            f"{actor_role} appointed {clean_name} as {norm_type} (Affiliation: {org_name}).",
        )
        return self.sanitize_admin_for_master_owner(record)

    def update_platform_admin_status(
        self,
        actor_role: str,
        admin_id: str,
        status: str,
    ) -> Dict[str, Any]:
        self.assert_immutable_master_owner(admin_id, actor_role, f"change status to {status} for")
        gov = self._ensure_state()
        if admin_id in gov["master_admins"]:
            raise PermissionDeniedError(
                "Hierarchy Violation: Chosen Master Admins can only be modified by the MASTER_OWNER via Master Admin controls."
            )
        self.assert_master_level(actor_role)
        norm_status = status.strip().upper()
        if norm_status not in {"ACTIVE", "SUSPENDED"}:
            raise ValueError("status must be 'ACTIVE' or 'SUSPENDED'.")
        admin = gov["platform_admins"].get(admin_id)
        if not admin:
            raise TenantIsolationError(f"Platform administrator '{admin_id}' not found.")
        admin["status"] = norm_status
        admin["updated_at"] = iso_now()
        self._log_platform_event(
            actor_role,
            f"PLATFORM_ADMIN_{norm_status}",
            f"{actor_role} set {admin['display_name']} ({admin['admin_type']}) status to {norm_status}.",
        )
        return self.sanitize_admin_for_master_owner(admin)

    def remove_platform_admin(self, actor_role: str, admin_id: str) -> Dict[str, Any]:
        self.assert_immutable_master_owner(admin_id, actor_role, "remove")
        gov = self._ensure_state()
        if admin_id in gov["master_admins"]:
            raise PermissionDeniedError(
                "Hierarchy Violation: Chosen Master Admins can only be removed by the MASTER_OWNER."
            )
        self.assert_master_level(actor_role)
        admin = gov["platform_admins"].pop(admin_id, None)
        if not admin:
            raise TenantIsolationError(f"Platform administrator '{admin_id}' not found.")
        self._log_platform_event(
            actor_role,
            "PLATFORM_ADMIN_REMOVED",
            f"{actor_role} removed {admin['display_name']} ({admin['admin_type']}, Affiliation: {admin['org_name']}).",
        )
        return {"removed": True, "admin_id": admin_id, "display_name": admin["display_name"]}

    def attempt_modify_master_owner(self, actor_role: str, action: str = "modify") -> None:
        """Explicit guard endpoint proving NO administrator can modify, demote, or override Master Owner."""
        raise PermissionDeniedError(
            f"Immutable Master Owner Protection: Role '{actor_role}' is strictly forbidden from "
            f"attempting to '{action}' the Master Owner account or privileges."
        )

    def add_service_provider_team_member(
        self,
        actor_role: str,
        display_name: str,
        title: str,
    ) -> Dict[str, Any]:
        self.assert_master_owner(actor_role)
        clean_name = display_name.strip()
        if not clean_name:
            raise ValueError("Service provider team member display_name is required.")
        gov = self._ensure_state()
        pid = f"sp-{str(uuid.uuid4())[:6]}"
        member = {
            "provider_id": pid,
            "display_name": clean_name,
            "title": title.strip() or "Authorised Service Provider Specialist",
            "is_master_owner": False,
            "status": "ACTIVE",
            "added_at": iso_now(),
        }
        gov["service_provider_team"][pid] = member
        self._log_platform_event(
            actor_role,
            "SERVICE_PROVIDER_TEAM_ADDED",
            f"Added {clean_name} to the authorised Service Provider team roster.",
        )
        return copy.deepcopy(member)

    # ------------------------------------------------------------------
    # 2. Platform / On-Prem Admin Self-Privacy Controls
    # ------------------------------------------------------------------
    def get_admin_self_profile(self, actor_role: str, admin_id: str) -> Dict[str, Any]:
        """Allows a Platform/On-Prem Admin to inspect their own full private settings (blocked for Master Owner)."""
        if actor_role not in PLATFORM_ADMIN_TYPES:
            raise PermissionDeniedError(
                f"Privacy Protection: Only the administrator themselves (PLATFORM_ADMIN / ON_PREM_ADMIN) "
                f"can view their private contact & residential address settings. Role '{actor_role}' is blocked."
            )
        gov = self._ensure_state()
        admin = gov["platform_admins"].get(admin_id)
        if not admin:
            raise TenantIsolationError(f"Platform administrator '{admin_id}' not found.")
        return copy.deepcopy(admin)

    def update_admin_privacy_settings(
        self,
        actor_role: str,
        admin_id: str,
        share_email_with_owner: Optional[bool] = None,
        share_contact_with_owner: Optional[bool] = None,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        residential_address: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Admins control their own voluntary sharing with Master Owner.
        Master Owner CANNOT force-enable sharing or read residential_address.
        """
        if actor_role not in PLATFORM_ADMIN_TYPES:
            raise PermissionDeniedError(
                f"Privacy Protection: Role '{actor_role}' cannot modify an administrator's personal privacy settings."
            )
        gov = self._ensure_state()
        admin = gov["platform_admins"].get(admin_id)
        if not admin:
            raise TenantIsolationError(f"Platform administrator '{admin_id}' not found.")

        if share_email_with_owner is not None:
            admin["share_email_with_owner"] = bool(share_email_with_owner)
        if share_contact_with_owner is not None:
            admin["share_contact_with_owner"] = bool(share_contact_with_owner)
        if email is not None:
            admin["email"] = email.strip().lower()
        if phone is not None:
            admin["phone"] = phone.strip()
        if residential_address is not None:
            admin["residential_address"] = residential_address.strip()
        # Residential address is permanently private from Master Owner
        admin["keep_address_private"] = True
        admin["updated_at"] = iso_now()

        return {
            "self_view": copy.deepcopy(admin),
            "master_owner_view": self.sanitize_admin_for_master_owner(admin),
        }

    # ------------------------------------------------------------------
    # 3. Organisational Privacy Firewall & Independent Org Workspace
    # ------------------------------------------------------------------
    def _assert_org_workspace_access(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        required_permission: str,
        provider_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Enforces strict Organisational Privacy & Isolation:
        - Affiliated Organisation Admins (CENTRAL_ADMIN, PLATFORM_ADMIN, ON_PREM_ADMIN)
          have full authority strictly within their OWN affiliated organisation.
        - Cross-org access (actor_tenant_id != target_tenant_id) is strictly denied (HTTP 403).
        - ONLY MASTER_OWNER and MASTER_ADMIN (the Master Owner's Service Provider team)
          are blocked by the Organisational Privacy Firewall by default.
        - Access for MASTER_OWNER / MASTER_ADMIN is permitted ONLY when an active,
          voluntary org-initiated grant exists AND includes `required_permission`.
        """
        self.store._assert_tenant(target_tenant_id)
        gov = self._ensure_state()

        # Case A: Affiliated Organisation Admins operating inside their OWN organisation
        if actor_role in ORG_AFFILIATED_ADMIN_ROLES:
            if actor_tenant_id != target_tenant_id:
                raise PermissionDeniedError(
                    f"Organisational Isolation Violation: {actor_role} affiliated with '{actor_tenant_id}' "
                    f"cannot access private workspace of '{target_tenant_id}'."
                )
            return {"access_mode": "ORG_ADMIN", "granted_permissions": ["*"]}

        # Case B: Master Owner & Master Admin (Service Provider Team) — Organisational Privacy Firewall
        if actor_role in SERVICE_PROVIDER_ROLES:
            effective_provider = provider_id or (
                "sp-master-owner" if actor_role == "MASTER_OWNER" else "sp-team-infra"
            )
            grant = gov["org_service_provider_grants"].get(target_tenant_id)
            if (
                grant
                and grant.get("status") == "ACTIVE"
                and effective_provider
                and grant.get("provider_id") == effective_provider
            ):
                if required_permission in grant.get("granted_permissions", []):
                    return {
                        "access_mode": "VOLUNTARY_SERVICE_PROVIDER",
                        "provider_id": effective_provider,
                        "granted_permissions": list(grant["granted_permissions"]),
                    }
                raise PermissionDeniedError(
                    f"Scoped Service Provider Restriction: Organisation '{target_tenant_id}' appointed "
                    f"'{grant['provider_name']}' with permissions {grant['granted_permissions']}, "
                    f"which does NOT include '{required_permission}'."
                )
            raise PermissionDeniedError(
                f"Organisational Privacy Firewall: Role '{actor_role}' (Master Owner / Service Provider Team) "
                f"does NOT have access to organisation '{target_tenant_id}' private data, members, or internal records. "
                f"Platform ownership does not grant organisational data access unless voluntarily appointed."
            )

        # Case C: Non-admin org members cannot access admin workspace management
        raise PermissionDeniedError(
            f"Role '{actor_role}' does not have Organisation Admin workspace privileges."
        )

    def get_org_workspace(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        provider_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Returns the isolated Organisation Workspace:
        - Full workspace + members + private activity for the org's own affiliated admins
          (CENTRAL_ADMIN, PLATFORM_ADMIN, ON_PREM_ADMIN).
        - Strictly scoped subset for a voluntarily appointed Master Owner / Master Admin.
        - HTTP 403 PermissionDeniedError for MASTER_OWNER and MASTER_ADMIN by default,
          and for any admin attempting cross-org access.
        """
        gov = self._ensure_state()
        required = "view_org_members" if actor_role in SERVICE_PROVIDER_ROLES else "manage_workspace"
        # Allow a voluntarily appointed Master Owner / Master Admin with ANY active permission to see only their granted scope
        if actor_role in SERVICE_PROVIDER_ROLES:
            grant = gov["org_service_provider_grants"].get(target_tenant_id)
            effective_provider = provider_id or (
                "sp-master-owner" if actor_role == "MASTER_OWNER" else "sp-team-infra"
            )
            if not (grant and grant.get("status") == "ACTIVE" and grant.get("provider_id") == effective_provider):
                # Trigger the standard privacy firewall error
                self._assert_org_workspace_access(
                    actor_role, actor_tenant_id, target_tenant_id, required, provider_id
                )
            perms = list(grant.get("granted_permissions", []))
            ws = copy.deepcopy(gov["org_workspaces"][target_tenant_id])
            payload: Dict[str, Any] = {
                "access_mode": "VOLUNTARY_SERVICE_PROVIDER",
                "tenant_id": target_tenant_id,
                "workspace": {
                    "workspace_name": ws["workspace_name"],
                    "privacy_shield_enabled": ws["privacy_shield_enabled"],
                },
                "active_service_provider_grant": copy.deepcopy(grant),
                "granted_permissions": perms,
                "members": copy.deepcopy(gov["org_members"][target_tenant_id]) if "view_org_members" in perms else [],
                "members_redacted": "view_org_members" not in perms,
                "private_activity": [],
                "private_activity_redacted": True,
                "service_provider_catalog": SERVICE_PROVIDER_PERMISSION_CATALOG,
                "available_service_providers": list(gov["service_provider_team"].values()),
            }
            return payload

        self._assert_org_workspace_access(
            actor_role, actor_tenant_id, target_tenant_id, "manage_workspace", provider_id
        )
        grant = gov["org_service_provider_grants"].get(target_tenant_id)
        active_grant = copy.deepcopy(grant) if (grant and grant.get("status") == "ACTIVE") else None
        return {
            "access_mode": "ORG_ADMIN",
            "tenant_id": target_tenant_id,
            "workspace": copy.deepcopy(gov["org_workspaces"][target_tenant_id]),
            "members": copy.deepcopy(gov["org_members"][target_tenant_id]),
            "members_redacted": False,
            "private_activity": copy.deepcopy(gov["org_private_activity"][target_tenant_id][:20]),
            "private_activity_redacted": False,
            "active_service_provider_grant": active_grant,
            "service_provider_catalog": SERVICE_PROVIDER_PERMISSION_CATALOG,
            "available_service_providers": list(gov["service_provider_team"].values()),
            "role_labels": ORG_MEMBER_ROLES,
            "zero_master_owner_notification": True,
        }

    def find_invitation(self, email: str) -> Optional[Dict[str, str]]:
        """Return the organisation and role an active member was invited with, or None."""
        wanted = str(email or "").strip().lower()
        gov = self._ensure_state()
        for tenant_id, members in gov["org_members"].items():
            for m in members:
                if m["email"].strip().lower() == wanted and m.get("status") == "ACTIVE":
                    return {"tenant_id": tenant_id, "role": m["role"]}
        return None

    def invite_first_admin(self, tenant_id: str, email: str) -> Dict[str, Any]:
        """Give a newly created organisation its first admin, who gets that role on first sign-in."""
        clean_email = str(email or "").strip().lower()
        if "@" not in clean_email:
            raise ValueError("A valid admin email address is required.")
        return self.add_org_member(
            "CENTRAL_ADMIN", tenant_id, tenant_id, clean_email.split("@")[0], clean_email, "CENTRAL_ADMIN"
        )

    def update_org_workspace_settings(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        workspace_name: Optional[str] = None,
        internal_notes: Optional[str] = None,
    ) -> Dict[str, Any]:
        if actor_role not in ORG_AFFILIATED_ADMIN_ROLES or actor_tenant_id != target_tenant_id:
            raise PermissionDeniedError(
                "Only an affiliated administrator of this organisation can update its private workspace settings."
            )
        gov = self._ensure_state()
        ws = gov["org_workspaces"][target_tenant_id]
        if workspace_name is not None and workspace_name.strip():
            ws["workspace_name"] = workspace_name.strip()
        if internal_notes is not None:
            ws["internal_notes"] = internal_notes.strip()
        ws["notify_master_owner_on_member_changes"] = False
        ws["updated_at"] = iso_now()
        self._log_org_private_event(target_tenant_id, "WORKSPACE_UPDATED", f"Updated workspace '{ws['workspace_name']}'.")
        return copy.deepcopy(ws)

    def add_org_member(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        display_name: str,
        email: str,
        role: str,
        department: str = "General",
        custom_permissions: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        Adds/invites a member (Teacher, Manager, Authorised Member, or additional Org Admin)
        strictly within the affiliated admin's own organisation workspace.
        NEVER triggers any notification or audit entry visible to the Master Owner.
        """
        if actor_role not in ORG_AFFILIATED_ADMIN_ROLES or actor_tenant_id != target_tenant_id:
            raise PermissionDeniedError(
                "Organisational Independence Violation: Only an affiliated administrator of this "
                "organisation can add or invite members."
            )
        norm_role = role.strip().upper()
        if norm_role not in ORG_MEMBER_ROLES:
            raise ValueError(f"Invalid org member role '{role}'. Must be one of {sorted(ORG_MEMBER_ROLES.keys())}.")
        clean_name = display_name.strip()
        clean_email = email.strip().lower()
        if not clean_name or not clean_email:
            raise ValueError("Member display_name and email are required.")

        gov = self._ensure_state()
        ws = gov["org_workspaces"][target_tenant_id]
        members = gov["org_members"][target_tenant_id]

        # Enforce platform rule for appointing additional Organisation Admins
        if norm_role == "CENTRAL_ADMIN":
            if not ws.get("allow_additional_org_admins", True):
                raise PermissionDeniedError("Platform rules for this workspace do not permit additional Organisation Admins.")
            current_admins = sum(1 for m in members if m["role"] == "CENTRAL_ADMIN" and m["status"] == "ACTIVE")
            if current_admins >= int(ws.get("max_org_admins", 5)):
                raise PermissionDeniedError(
                    f"Maximum Organisation Admin limit ({ws['max_org_admins']}) reached for this workspace."
                )

        if any(m["email"].lower() == clean_email for m in members):
            raise ValueError(f"Member with email '{clean_email}' already exists in this organisation.")

        perms = list(custom_permissions) if custom_permissions else list(ORG_MEMBER_DEFAULT_PERMISSIONS[norm_role])
        member = {
            "member_id": f"mem-{str(uuid.uuid4())[:6]}",
            "tenant_id": target_tenant_id,
            "display_name": clean_name,
            "email": clean_email,
            "role": norm_role,
            "department": department.strip() or "General",
            "permissions": perms,
            "status": "ACTIVE",
            "created_at": iso_now(),
        }
        members.append(member)
        # Strictly private org log — ZERO notification to Master Owner!
        self._log_org_private_event(
            target_tenant_id,
            "MEMBER_ADDED",
            f"Added {clean_name} as {ORG_MEMBER_ROLES[norm_role]} ({department}).",
        )
        return copy.deepcopy(member)

    def update_org_member(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        member_id: str,
        role: Optional[str] = None,
        permissions: Optional[List[str]] = None,
        department: Optional[str] = None,
    ) -> Dict[str, Any]:
        if actor_role not in ORG_AFFILIATED_ADMIN_ROLES or actor_tenant_id != target_tenant_id:
            raise PermissionDeniedError(
                "Organisational Independence Violation: Only an affiliated administrator of this "
                "organisation can update member roles or permissions."
            )
        gov = self._ensure_state()
        members = gov["org_members"][target_tenant_id]
        member = next((m for m in members if m["member_id"] == member_id), None)
        if not member:
            raise TenantIsolationError(f"Member '{member_id}' not found in organisation '{target_tenant_id}'.")

        if role is not None:
            norm_role = role.strip().upper()
            if norm_role not in ORG_MEMBER_ROLES:
                raise ValueError(f"Invalid org member role '{role}'.")
            member["role"] = norm_role
            if permissions is None:
                member["permissions"] = list(ORG_MEMBER_DEFAULT_PERMISSIONS[norm_role])
        if permissions is not None:
            member["permissions"] = list(permissions)
        if department is not None and department.strip():
            member["department"] = department.strip()

        self._log_org_private_event(
            target_tenant_id,
            "MEMBER_UPDATED",
            f"Updated {member['display_name']} -> {ORG_MEMBER_ROLES[member['role']]}.",
        )
        return copy.deepcopy(member)

    def remove_org_member(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        member_id: str,
    ) -> Dict[str, Any]:
        if actor_role not in ORG_AFFILIATED_ADMIN_ROLES or actor_tenant_id != target_tenant_id:
            raise PermissionDeniedError(
                "Organisational Independence Violation: Only an affiliated administrator of this "
                "organisation can remove members."
            )
        gov = self._ensure_state()
        members = gov["org_members"][target_tenant_id]
        idx = next((i for i, m in enumerate(members) if m["member_id"] == member_id), None)
        if idx is None:
            raise TenantIsolationError(f"Member '{member_id}' not found in organisation '{target_tenant_id}'.")
        removed = members.pop(idx)
        self._log_org_private_event(
            target_tenant_id,
            "MEMBER_REMOVED",
            f"Removed {removed['display_name']} from organisation workspace.",
        )
        return {"removed": True, "member_id": member_id, "display_name": removed["display_name"]}

    # ------------------------------------------------------------------
    # 4. Voluntary Service Provider Selection (Org-Initiated)
    # ------------------------------------------------------------------
    def appoint_service_provider(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        provider_id: str,
        granted_permissions: List[str],
        appointed_by: str = "Organisation Admin",
    ) -> Dict[str, Any]:
        """
        Voluntary, org-initiated appointment of the Master Owner or an authorised Service Provider team member.
        ONLY an affiliated administrator of that org can initiate this; Master Owner / Master Admin cannot self-appoint!
        """
        if actor_role not in ORG_AFFILIATED_ADMIN_ROLES or actor_tenant_id != target_tenant_id:
            raise PermissionDeniedError(
                "Voluntary Appointment Required: Only an affiliated administrator of this organisation "
                "can voluntarily appoint a Service Provider. Master Owner / Master Admin cannot self-appoint."
            )
        gov = self._ensure_state()
        provider = gov["service_provider_team"].get(provider_id)
        if not provider or provider.get("status") != "ACTIVE":
            raise TenantIsolationError(f"Authorised Service Provider '{provider_id}' not found or inactive.")

        clean_perms = [p for p in granted_permissions if p in SERVICE_PROVIDER_PERMISSION_CATALOG]
        if not clean_perms:
            raise ValueError(
                f"Select at least one valid permission from: {sorted(SERVICE_PROVIDER_PERMISSION_CATALOG.keys())}"
            )

        grant = {
            "grant_id": f"spg-{str(uuid.uuid4())[:6]}",
            "tenant_id": target_tenant_id,
            "provider_id": provider_id,
            "provider_name": provider["display_name"],
            "provider_title": provider["title"],
            "is_master_owner": bool(provider.get("is_master_owner", False)),
            "granted_permissions": clean_perms,
            "appointed_by": appointed_by.strip() or "Organisation Admin",
            "status": "ACTIVE",
            "appointed_at": iso_now(),
        }
        gov["org_service_provider_grants"][target_tenant_id] = grant
        self._log_org_private_event(
            target_tenant_id,
            "SERVICE_PROVIDER_APPOINTED",
            f"Voluntarily appointed {provider['display_name']} with scoped permissions: {', '.join(clean_perms)}.",
        )
        return copy.deepcopy(grant)

    def revoke_service_provider(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
    ) -> Dict[str, Any]:
        """Affiliated Organisation Admin can immediately revoke Service Provider access at any time."""
        if actor_role not in ORG_AFFILIATED_ADMIN_ROLES or actor_tenant_id != target_tenant_id:
            raise PermissionDeniedError(
                "Only an affiliated administrator of this organisation can revoke its Service Provider grant."
            )
        gov = self._ensure_state()
        grant = gov["org_service_provider_grants"].get(target_tenant_id)
        if not grant or grant.get("status") != "ACTIVE":
            return {"revoked": False, "message": "No active Service Provider appointment to revoke."}
        grant["status"] = "REVOKED"
        grant["revoked_at"] = iso_now()
        self._log_org_private_event(
            target_tenant_id,
            "SERVICE_PROVIDER_REVOKED",
            f"Revoked voluntary Service Provider access for {grant['provider_name']}. Full isolation restored.",
        )
        return {"revoked": True, "provider_name": grant["provider_name"], "tenant_id": target_tenant_id}

    def verify_service_provider_action(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        required_permission: str,
        provider_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Verifies whether the caller is allowed to execute a specific org-scoped action."""
        return self._assert_org_workspace_access(
            actor_role, actor_tenant_id, target_tenant_id, required_permission, provider_id
        )

    # ------------------------------------------------------------------
    # 5. Special Role Badges & Master-Only Logo Customization
    # ------------------------------------------------------------------
    def get_role_badges(self) -> Dict[str, Any]:
        """Returns all role badge definitions (Shadow Wolf for Master Owner + appropriate crests for all roles)."""
        gov = self._ensure_state()
        return {
            "badges": copy.deepcopy(gov["role_badges"]),
            "customizable_roles": sorted(SERVICE_PROVIDER_ROLES),
        }

    def _assert_can_customize_badge(self, actor_role: str, target_role: str) -> str:
        norm_target = target_role.strip().upper()
        if actor_role not in SERVICE_PROVIDER_ROLES:
            raise PermissionDeniedError(
                f"Badge Logo Policy: Only Master Owner and Master Admins are allowed to change badge logos. "
                f"Role '{actor_role}' is blocked."
            )
        if norm_target not in SERVICE_PROVIDER_ROLES:
            raise PermissionDeniedError(
                f"Badge Logo Policy: Role '{norm_target}' uses a locked system emblem. "
                f"Only MASTER_OWNER and MASTER_ADMIN logos can be customized."
            )
        if norm_target == "MASTER_OWNER" and actor_role != "MASTER_OWNER":
            raise PermissionDeniedError(
                "Immutable Master Owner Protection: Only the Master Owner can change the Master Owner (Shadow Wolf) logo."
            )
        return norm_target

    def update_role_badge_logo(
        self,
        actor_role: str,
        target_role: str,
        logo_url: str,
        emblem_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Allows ONLY MASTER_OWNER / MASTER_ADMIN to customize their own badge logo."""
        norm_target = self._assert_can_customize_badge(actor_role, target_role)
        clean_url = (logo_url or "").strip()
        if not clean_url or not clean_url.startswith(ALLOWED_LOGO_PREFIXES):
            raise ValueError(
                "Invalid logo_url. Must be a safe /static/badges/... path, https:// URL, or base64 PNG/JPEG/WEBP/SVG data URI."
            )
        if len(clean_url) > 350_000:
            raise ValueError("Logo file is too large (max 350 KB encoded). Please use a smaller PNG/WebP/SVG.")

        gov = self._ensure_state()
        badge = gov["role_badges"][norm_target]
        badge["logo_url"] = clean_url
        if emblem_name is not None and emblem_name.strip():
            badge["emblem_name"] = emblem_name.strip()[:48]
        badge["updated_at"] = iso_now()
        self._log_platform_event(
            actor_role,
            "BADGE_LOGO_UPDATED",
            f"{actor_role} updated badge logo for {norm_target} ({badge['emblem_name']}).",
        )
        return copy.deepcopy(badge)

    def reset_role_badge_logo(self, actor_role: str, target_role: str) -> Dict[str, Any]:
        """Restores the default emblem (e.g. Shadow Wolf for Master Owner)."""
        norm_target = self._assert_can_customize_badge(actor_role, target_role)
        gov = self._ensure_state()
        default_badge = copy.deepcopy(DEFAULT_ROLE_BADGES[norm_target])
        default_badge["updated_at"] = iso_now()
        gov["role_badges"][norm_target] = default_badge
        self._log_platform_event(
            actor_role,
            "BADGE_LOGO_RESET",
            f"{actor_role} restored default emblem ({default_badge['emblem_name']}) for {norm_target}.",
        )
        return copy.deepcopy(default_badge)

    # ------------------------------------------------------------------
    # 6. Organisation Custom Roles & Granular Permission Management
    # ------------------------------------------------------------------
    def _assert_org_custom_role_admin(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
    ) -> None:
        """
        Enforces strict Section 6D & 6E security boundaries:
        - MASTER_OWNER and MASTER_ADMIN are STRICTLY BLOCKED from inspecting, creating,
          editing, duplicating, deactivating, deleting, or assigning ANY org's internal custom roles.
        - Only authorised affiliated Organisation Admins (CENTRAL_ADMIN, PLATFORM_ADMIN, ON_PREM_ADMIN)
          belonging to `target_tenant_id` may manage custom roles for that organisation.
        - Cross-organisation access is strictly blocked (HTTP 403).
        """
        self.store._assert_tenant(target_tenant_id)
        if actor_role in SERVICE_PROVIDER_ROLES:
            raise PermissionDeniedError(
                f"Master Owner / Service Provider Restriction: Role '{actor_role}' is strictly forbidden from "
                f"creating, modifying, inspecting, or managing organisation '{target_tenant_id}' internal custom roles "
                f"or individual permission configurations."
            )
        if actor_role not in ORG_AFFILIATED_ADMIN_ROLES:
            raise PermissionDeniedError(
                f"Role Authority Violation: Role '{actor_role}' cannot create, modify, or assign organisational custom roles."
            )
        if actor_tenant_id != target_tenant_id:
            raise PermissionDeniedError(
                f"Organisational Isolation Violation: Custom roles are strictly confined to their own organisation. "
                f"Admin from '{actor_tenant_id}' cannot access custom roles of '{target_tenant_id}'."
            )

    def _log_org_permission_change(
        self,
        tenant_id: str,
        actor_role: str,
        action: str,
        summary: str,
        target_name: str = "",
        permissions_granted: Optional[List[str]] = None,
        permissions_denied: Optional[List[str]] = None,
    ) -> None:
        """
        Records structured, auditable permission changes strictly in the organisation's private history
        (ZERO Master Owner or Master Admin visibility).
        """
        gov = self._ensure_state()
        hist = gov["org_permission_history"].setdefault(tenant_id, [])
        hist.insert(0, {
            "id": f"phist-{str(uuid.uuid4())[:8]}",
            "timestamp": iso_now(),
            "actor_role": actor_role,
            "authorized_by": actor_role,
            "action": action,
            "target_name": target_name,
            "permissions_granted": list(permissions_granted or []),
            "permissions_denied": list(permissions_denied or []),
            "summary": summary,
        })
        gov["org_permission_history"][tenant_id] = hist[:150]
        self._log_org_private_event(tenant_id, action, summary)

    def _assert_valid_parent_role(
        self,
        org_roles: Dict[str, Dict[str, Any]],
        role_id: Optional[str],
        parent_role_id: Optional[str],
        target_tenant_id: str,
    ) -> Optional[str]:
        """Validates parent role belongs to the same organisation and creates no inheritance cycles."""
        if not parent_role_id:
            return None
        pid = str(parent_role_id).strip()
        if not pid:
            return None
        if pid not in org_roles:
            raise PermissionDeniedError(
                f"Organisational Role Isolation: Parent role '{pid}' does not exist in organisation '{target_tenant_id}'."
            )
        if role_id and pid == role_id:
            raise ValueError("A custom role cannot inherit from itself.")
        # Cycle detection walking ancestors
        visited = {role_id} if role_id else set()
        curr: Optional[str] = pid
        while curr:
            if curr in visited:
                raise ValueError("Circular role inheritance detected (a role cannot inherit from its own descendant).")
            visited.add(curr)
            curr_role = org_roles.get(curr)
            curr = curr_role.get("parent_role_id") if curr_role else None
        return pid

    def _resolve_role_inherited_permission(
        self,
        org_roles: Dict[str, Dict[str, Any]],
        role: Dict[str, Any],
        key: str,
    ) -> Dict[str, Any]:
        """
        Walks the active ancestor chain of `role` to find the nearest explicit 'ALLOW' or 'DENY'
        when `role` itself leaves `key` as 'INHERIT'.
        Returns {'decision': 'ALLOW'|'DENY'|None, 'source_role': str|None, 'chain': str}.
        """
        visited = {role["role_id"]}
        chain = [role["name"]]
        curr_pid = role.get("parent_role_id")
        while curr_pid and curr_pid not in visited:
            visited.add(curr_pid)
            parent = org_roles.get(curr_pid)
            if not parent:
                break
            chain.append(parent["name"])
            if parent.get("status") == "ACTIVE":
                p_val = str(parent.get("permissions", {}).get(key, "INHERIT")).upper()
                if p_val in {"ALLOW", "DENY"}:
                    return {
                        "decision": p_val,
                        "source_role": parent["name"],
                        "chain": " → ".join(chain),
                    }
            curr_pid = parent.get("parent_role_id")
        return {"decision": None, "source_role": None, "chain": " → ".join(chain)}

    def _compute_role_preview_payload(
        self,
        role: Dict[str, Any],
        org_roles: Optional[Dict[str, Dict[str, Any]]] = None,
        org_restrictions: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        org_roles = org_roles or {}
        restricted_set = set(org_restrictions or [])
        perms = role.get("permissions", {})
        is_active = role.get("status") == "ACTIVE"
        parent_id = role.get("parent_role_id")
        parent_role = org_roles.get(parent_id) if parent_id else None

        allowed = []
        denied = []
        inherited_allow = []
        explicit_deny = []
        modules_set = []
        evaluation_rows = []

        for item in ORG_CUSTOM_PERMISSION_CATALOG:
            key = item["key"]
            raw_state = str(perms.get(key, "INHERIT")).upper()
            row_copy = copy.deepcopy(item)
            row_copy["configured_state"] = raw_state

            if not is_active:
                decision = "DENY"
                rule = "ROLE_INACTIVE"
                source = f"{role['name']} (Inactive)"
                reason = "Role is currently deactivated; all permissions are suspended."
                is_inh = False
            elif key in restricted_set:
                decision = "DENY"
                rule = "ORG_SECURITY_RESTRICTION"
                source = "Organisation Security Policy (Priority 2)"
                reason = "Blocked by organisation-level security restriction (cannot be overridden by any custom role)."
                is_inh = False
            elif raw_state == "DENY":
                decision = "DENY"
                rule = "EXPLICIT_ROLE_DENY"
                source = f"Role: {role['name']} (Explicit DENY)"
                reason = f"Explicitly denied on {role['name']} (Priority 4 — overrides any lower-level Allow)."
                is_inh = False
            elif raw_state == "ALLOW":
                decision = "ALLOW"
                rule = "EXPLICIT_ROLE_ALLOW"
                source = f"Role: {role['name']} (Explicit ALLOW)"
                reason = f"Explicitly allowed on {role['name']} (Priority 6)."
                is_inh = False
            else:
                inh = self._resolve_role_inherited_permission(org_roles, role, key)
                if inh["decision"] == "ALLOW":
                    decision = "ALLOW"
                    rule = "INHERITED_ALLOW"
                    source = f"Inherited from {inh['source_role']} ({inh['chain']})"
                    reason = f"Inherited ALLOW from parent role '{inh['source_role']}' (Priority 7)."
                    is_inh = True
                elif inh["decision"] == "DENY":
                    decision = "DENY"
                    rule = "INHERITED_DENY"
                    source = f"Inherited DENY from {inh['source_role']} ({inh['chain']})"
                    reason = f"Inherited explicit DENY from parent role '{inh['source_role']}' (Priority 7)."
                    is_inh = True
                else:
                    decision = "DENY"
                    rule = "DEFAULT_DENY"
                    source = "Default Deny (Priority 8)"
                    reason = "No explicit or inherited grant; blocked under Default Deny security principle."
                    is_inh = False

            row_copy.update({
                "decision": decision,
                "winning_rule": rule,
                "source": source,
                "reason": reason,
                "is_inherited": is_inh,
            })
            evaluation_rows.append(row_copy)

            if decision == "ALLOW":
                allowed.append(row_copy)
                if is_inh:
                    inherited_allow.append(row_copy)
                if item["module"] not in modules_set:
                    modules_set.append(item["module"])
            else:
                denied.append(row_copy)
                if rule in {"EXPLICIT_ROLE_DENY", "INHERITED_DENY", "ORG_SECURITY_RESTRICTION"}:
                    explicit_deny.append(row_copy)

        return {
            "role_id": role["role_id"],
            "tenant_id": role["tenant_id"],
            "name": role["name"],
            "description": role.get("description", ""),
            "scope_label": role.get("scope_label", "Assigned Scope Only"),
            "parent_role_id": parent_id,
            "parent_role_name": parent_role["name"] if parent_role else None,
            "status": role.get("status", "ACTIVE"),
            "allowed_permissions": allowed,
            "inherited_permissions": inherited_allow,
            "explicit_deny_permissions": explicit_deny,
            "denied_permissions": denied,
            "evaluation": evaluation_rows,
            "allowed_count": len(allowed),
            "inherited_count": len(inherited_allow),
            "explicit_deny_count": len(explicit_deny),
            "denied_count": len(denied),
            "visible_modules": modules_set,
            "hard_security_guarantees": [
                "Default Deny, Explicit Grant, Explicit Deny Takes Precedence (strict 8-level priority).",
                "Confined strictly to this organisation (zero cross-organisation access).",
                "Cannot override Master Owner platform-level authority or manage platform/master admins.",
                "Cannot exceed the authority of the Organisation Admin who created or assigned it.",
                "Invisible to Master Owner — managed independently by this organisation.",
            ],
        }

    def compute_member_effective_permissions(self, tenant_id: str, member: Dict[str, Any]) -> Dict[str, Any]:
        """
        Computes live effective permissions using the strict Section 7C 8-Level Conflict Resolution Priority:
          1. Platform-level security restrictions (always blocked; enforced in catalog & backend gate)
          2. Organisation-level security restrictions (ws['org_security_restrictions'])
          3. Explicit individual DENY permissions
          4. Explicit role DENY permissions (across any active assigned role)
          5. Explicit individual ALLOW permissions
          6. Explicit role ALLOW permissions (across any active assigned role)
          7. Inherited permissions (from parent roles; Inherited DENY overrides Inherited ALLOW)
          8. Default DENY when no permission is granted
        """
        gov = self._ensure_state()
        ws = gov["org_workspaces"].get(tenant_id, {})
        org_restrictions = set(ws.get("org_security_restrictions", []) or [])
        org_roles = gov["org_custom_roles"].get(tenant_id, {})
        assigned_ids = [rid for rid in member.get("custom_role_ids", []) if rid in org_roles]
        active_roles = [org_roles[rid] for rid in assigned_ids if org_roles[rid].get("status") == "ACTIVE"]
        indiv = member.get("individual_permissions", {}) or {}
        member_active = str(member.get("status", "ACTIVE")).upper() == "ACTIVE"

        effective: Dict[str, str] = {}
        sources: Dict[str, str] = {}
        evaluation: List[Dict[str, Any]] = []

        explicit_allow_count = 0
        inherited_allow_count = 0
        explicit_deny_count = 0
        org_restricted_count = 0
        conflict_count = 0

        for item in ORG_CUSTOM_PERMISSION_CATALOG:
            key = item["key"]
            indiv_val = str(indiv.get(key, "")).upper()

            role_explicit_denies = [
                r["name"] for r in active_roles
                if str(r.get("permissions", {}).get(key, "INHERIT")).upper() == "DENY"
            ]
            role_explicit_allows = [
                r["name"] for r in active_roles
                if str(r.get("permissions", {}).get(key, "INHERIT")).upper() == "ALLOW"
            ]
            inherited_denies = []
            inherited_allows = []
            for r in active_roles:
                raw_st = str(r.get("permissions", {}).get(key, "INHERIT")).upper()
                if raw_st == "INHERIT":
                    inh = self._resolve_role_inherited_permission(org_roles, r, key)
                    if inh["decision"] == "DENY":
                        inherited_denies.append(f"{inh['source_role']} (via {r['name']})")
                    elif inh["decision"] == "ALLOW":
                        inherited_allows.append(f"{inh['source_role']} (via {r['name']})")

            allow_signals: List[str] = []
            if indiv_val == "ALLOW":
                allow_signals.append("Individual ALLOW")
            if role_explicit_allows:
                allow_signals.append(f"Role ALLOW ({', '.join(role_explicit_allows)})")
            if inherited_allows:
                allow_signals.append(f"Inherited ALLOW ({', '.join(inherited_allows)})")

            deny_signals: List[str] = []
            if key in org_restrictions:
                deny_signals.append("Organisation Security Restriction")
            if indiv_val == "DENY":
                deny_signals.append("Individual DENY")
            if role_explicit_denies:
                deny_signals.append(f"Role DENY ({', '.join(role_explicit_denies)})")
            if inherited_denies:
                deny_signals.append(f"Inherited DENY ({', '.join(inherited_denies)})")

            has_conflict = bool(allow_signals and deny_signals)
            conflict_detail = ""
            is_inherited = False

            if not member_active:
                decision = "DENY"
                priority_level = 1
                winning_rule = "MEMBER_INACTIVE"
                source = "Member Account Suspended/Inactive"
                reason = "Member account is not active; all permissions are revoked immediately."
                has_conflict = False
            elif key in org_restrictions:
                decision = "DENY"
                priority_level = 2
                winning_rule = "ORG_SECURITY_RESTRICTION"
                source = "Organisation Security Restriction"
                reason = "Blocked by Priority 2 Organisation-level security restriction (cannot be overridden by roles or individual grants)."
                org_restricted_count += 1
                explicit_deny_count += 1
            elif indiv_val == "DENY":
                decision = "DENY"
                priority_level = 3
                winning_rule = "EXPLICIT_INDIVIDUAL_DENY"
                source = "Individual Restriction (Explicit DENY)"
                reason = "Blocked by Priority 3 Explicit Individual DENY (overrides all role and inherited grants)."
                explicit_deny_count += 1
            elif role_explicit_denies:
                decision = "DENY"
                priority_level = 4
                winning_rule = "EXPLICIT_ROLE_DENY"
                source = f"Role DENY: {', '.join(role_explicit_denies)}"
                reason = f"Blocked by Priority 4 Explicit Role DENY on {', '.join(role_explicit_denies)} (takes precedence over Allow from other roles)."
                explicit_deny_count += 1
            elif indiv_val == "ALLOW":
                decision = "ALLOW"
                priority_level = 5
                winning_rule = "EXPLICIT_INDIVIDUAL_ALLOW"
                source = "Individual Grant (Explicit ALLOW)"
                reason = "Granted by Priority 5 Explicit Individual ALLOW (no higher-priority restriction present)."
                explicit_allow_count += 1
            elif role_explicit_allows:
                decision = "ALLOW"
                priority_level = 6
                winning_rule = "EXPLICIT_ROLE_ALLOW"
                source = f"Role: {', '.join(role_explicit_allows)}"
                reason = f"Granted by Priority 6 Explicit Role ALLOW via {', '.join(role_explicit_allows)}."
                explicit_allow_count += 1
            elif inherited_denies:
                decision = "DENY"
                priority_level = 7
                winning_rule = "INHERITED_DENY"
                source = f"Inherited DENY: {', '.join(inherited_denies)}"
                reason = f"Blocked by Priority 7 Inherited DENY from {', '.join(inherited_denies)} (overrides Inherited ALLOW)."
                is_inherited = True
                explicit_deny_count += 1
            elif inherited_allows:
                decision = "ALLOW"
                priority_level = 7
                winning_rule = "INHERITED_ALLOW"
                source = f"Inherited: {', '.join(inherited_allows)}"
                reason = f"Granted by Priority 7 Inherited ALLOW from {', '.join(inherited_allows)}."
                is_inherited = True
                inherited_allow_count += 1
            else:
                decision = "DENY"
                priority_level = 8
                winning_rule = "DEFAULT_DENY"
                source = "Default Deny"
                reason = "No explicit or inherited grant found; blocked by Priority 8 Default Deny."

            if has_conflict:
                conflict_count += 1
                if decision == "DENY":
                    conflict_detail = f"Conflict resolved to DENY ({winning_rule}): {'; '.join(deny_signals)} overrode {'; '.join(allow_signals)}."
                else:
                    conflict_detail = f"Conflict resolved to ALLOW ({winning_rule}): {'; '.join(allow_signals)} overrode lower-priority {'; '.join(deny_signals)}."

            effective[key] = decision
            sources[key] = source
            evaluation.append({
                "key": key,
                "label": item["label"],
                "category": item["category"],
                "module": item["module"],
                "decision": decision,
                "priority_level": priority_level,
                "winning_rule": winning_rule,
                "source": source,
                "reason": reason,
                "is_inherited": is_inherited,
                "has_conflict": has_conflict,
                "conflict_detail": conflict_detail,
            })

        allowed_keys = [r["key"] for r in evaluation if r["decision"] == "ALLOW"]
        denied_keys = [r["key"] for r in evaluation if r["decision"] != "ALLOW"]
        visible_modules: List[str] = []
        for k in allowed_keys:
            mod = ORG_CUSTOM_PERMISSION_BY_KEY[k]["module"]
            if mod not in visible_modules:
                visible_modules.append(mod)

        return {
            "effective_permissions": effective,
            "permission_sources": sources,
            "allowed_keys": allowed_keys,
            "denied_keys": denied_keys,
            "visible_modules": visible_modules,
            "assigned_role_names": [
                f"{org_roles[rid]['name']}{' (Inactive)' if org_roles[rid].get('status') != 'ACTIVE' else ''}"
                for rid in assigned_ids
            ],
            "evaluation": evaluation,
            "summary": {
                "allowed_count": len(allowed_keys),
                "explicit_allow_count": explicit_allow_count,
                "inherited_allow_count": inherited_allow_count,
                "explicit_deny_count": explicit_deny_count,
                "org_restricted_count": org_restricted_count,
                "conflict_count": conflict_count,
                "denied_count": len(denied_keys),
            },
            "priority_order": [
                "1. Platform-level security restrictions",
                "2. Organisation-level security restrictions",
                "3. Explicit individual DENY permissions",
                "4. Explicit role DENY permissions",
                "5. Explicit individual ALLOW permissions",
                "6. Explicit role ALLOW permissions",
                "7. Inherited permissions (Inherited DENY > Inherited ALLOW)",
                "8. Default DENY when no permission is granted",
            ],
        }

    def get_org_custom_roles_dashboard(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
    ) -> Dict[str, Any]:
        """Returns the complete Role & Permission Management Dashboard for an Organisation Admin."""
        self._assert_org_custom_role_admin(actor_role, actor_tenant_id, target_tenant_id)
        gov = self._ensure_state()
        org_roles = gov["org_custom_roles"][target_tenant_id]
        members = gov["org_members"][target_tenant_id]
        ws = gov["org_workspaces"][target_tenant_id]
        org_restrictions = list(ws.get("org_security_restrictions", []) or [])

        enriched_roles = []
        for role in org_roles.values():
            assigned_count = sum(1 for m in members if role["role_id"] in m.get("custom_role_ids", []))
            preview = self._compute_role_preview_payload(role, org_roles, org_restrictions)
            r_copy = copy.deepcopy(role)
            r_copy["parent_role_name"] = preview["parent_role_name"]
            r_copy["assigned_member_count"] = assigned_count
            r_copy["allowed_count"] = preview["allowed_count"]
            r_copy["inherited_count"] = preview["inherited_count"]
            r_copy["explicit_deny_count"] = preview["explicit_deny_count"]
            r_copy["denied_count"] = preview["denied_count"]
            r_copy["visible_modules"] = preview["visible_modules"]
            enriched_roles.append(r_copy)

        enriched_members = []
        for m in members:
            m_copy = copy.deepcopy(m)
            m_copy["effective"] = self.compute_member_effective_permissions(target_tenant_id, m)
            enriched_members.append(m_copy)

        return {
            "tenant_id": target_tenant_id,
            "allow_multiple_custom_roles": bool(ws.get("allow_multiple_custom_roles", True)),
            "org_security_restrictions": org_restrictions,
            "permission_catalog": copy.deepcopy(ORG_CUSTOM_PERMISSION_CATALOG),
            "roles": sorted(enriched_roles, key=lambda r: r["name"].lower()),
            "members": enriched_members,
            "permission_change_history": copy.deepcopy(gov["org_permission_history"][target_tenant_id][:40]),
            "master_owner_blocked": True,
        }

    def create_org_custom_role(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        name: str,
        description: str = "",
        scope_label: str = "Assigned Scope Only",
        permissions: Optional[Dict[str, Any]] = None,
        parent_role_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        self._assert_org_custom_role_admin(actor_role, actor_tenant_id, target_tenant_id)
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Custom role name is required.")
        gov = self._ensure_state()
        org_roles = gov["org_custom_roles"][target_tenant_id]
        if any(r["name"].strip().lower() == clean_name.lower() for r in org_roles.values()):
            raise ValueError(f"A custom role named '{clean_name}' already exists in this organisation.")

        valid_parent = self._assert_valid_parent_role(org_roles, None, parent_role_id, target_tenant_id)
        norm_perms = _normalize_custom_role_permissions(permissions)
        now = iso_now()
        rid = f"crole-{str(uuid.uuid4())[:6]}"
        record = {
            "role_id": rid,
            "tenant_id": target_tenant_id,
            "name": clean_name,
            "description": description.strip() or f"Custom organisational role: {clean_name}",
            "scope_label": scope_label.strip() or "Assigned Scope Only",
            "parent_role_id": valid_parent,
            "status": "ACTIVE",
            "permissions": norm_perms,
            "created_by_role": actor_role,
            "created_at": now,
            "updated_at": now,
        }
        org_roles[rid] = record
        granted = [k for k, v in norm_perms.items() if v == "ALLOW"]
        denied = [k for k, v in norm_perms.items() if v == "DENY"]
        parent_note = f", inherits from '{org_roles[valid_parent]['name']}'" if valid_parent else ""
        self._log_org_permission_change(
            target_tenant_id,
            actor_role,
            "CUSTOM_ROLE_CREATED",
            f"Created custom role '{clean_name}' ({len(granted)} explicit ALLOW, {len(denied)} explicit DENY{parent_note}; scope: {record['scope_label']}).",
            target_name=clean_name,
            permissions_granted=granted,
            permissions_denied=denied,
        )
        return copy.deepcopy(record)

    def update_org_custom_role(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        role_id: str,
        name: Optional[str] = None,
        description: Optional[str] = None,
        scope_label: Optional[str] = None,
        permissions: Optional[Dict[str, Any]] = None,
        status: Optional[str] = None,
        parent_role_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        self._assert_org_custom_role_admin(actor_role, actor_tenant_id, target_tenant_id)
        gov = self._ensure_state()
        org_roles = gov["org_custom_roles"][target_tenant_id]
        role = org_roles.get(role_id)
        if not role:
            raise TenantIsolationError(f"Custom role '{role_id}' not found in organisation '{target_tenant_id}'.")

        if name is not None and name.strip():
            clean_name = name.strip()
            if any(r["role_id"] != role_id and r["name"].strip().lower() == clean_name.lower() for r in org_roles.values()):
                raise ValueError(f"Another custom role named '{clean_name}' already exists in this organisation.")
            role["name"] = clean_name
        if description is not None:
            role["description"] = description.strip()
        if scope_label is not None and scope_label.strip():
            role["scope_label"] = scope_label.strip()
        if parent_role_id is not None:
            role["parent_role_id"] = self._assert_valid_parent_role(
                org_roles, role_id, parent_role_id, target_tenant_id
            )
        if permissions is not None:
            role["permissions"] = _normalize_custom_role_permissions(permissions)
        if status is not None:
            norm_status = status.strip().upper()
            if norm_status not in {"ACTIVE", "INACTIVE"}:
                raise ValueError("status must be 'ACTIVE' or 'INACTIVE'.")
            role["status"] = norm_status
        role["updated_at"] = iso_now()
        granted = [k for k, v in role["permissions"].items() if v == "ALLOW"]
        denied = [k for k, v in role["permissions"].items() if v == "DENY"]
        self._log_org_permission_change(
            target_tenant_id,
            actor_role,
            "CUSTOM_ROLE_UPDATED",
            f"Updated custom role '{role['name']}' (status: {role['status']}, {len(granted)} explicit ALLOW / {len(denied)} explicit DENY; took effect immediately).",
            target_name=role["name"],
            permissions_granted=granted,
            permissions_denied=denied,
        )
        return copy.deepcopy(role)

    def duplicate_org_custom_role(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        role_id: str,
        new_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        self._assert_org_custom_role_admin(actor_role, actor_tenant_id, target_tenant_id)
        gov = self._ensure_state()
        org_roles = gov["org_custom_roles"][target_tenant_id]
        src = org_roles.get(role_id)
        if not src:
            raise TenantIsolationError(f"Custom role '{role_id}' not found in organisation '{target_tenant_id}'.")
        base_name = (new_name or f"{src['name']} (Copy)").strip()
        candidate = base_name
        suffix = 2
        while any(r["name"].strip().lower() == candidate.lower() for r in org_roles.values()):
            candidate = f"{base_name} {suffix}"
            suffix += 1
        now = iso_now()
        new_id = f"crole-{str(uuid.uuid4())[:6]}"
        dup = {
            "role_id": new_id,
            "tenant_id": target_tenant_id,
            "name": candidate,
            "description": src.get("description", ""),
            "scope_label": src.get("scope_label", "Assigned Scope Only"),
            "parent_role_id": src.get("parent_role_id"),
            "status": "ACTIVE",
            "permissions": copy.deepcopy(src["permissions"]),
            "created_by_role": actor_role,
            "created_at": now,
            "updated_at": now,
        }
        org_roles[new_id] = dup
        self._log_org_permission_change(
            target_tenant_id,
            actor_role,
            "CUSTOM_ROLE_DUPLICATED",
            f"Duplicated custom role '{src['name']}' as '{candidate}'.",
            target_name=candidate,
            permissions_granted=[k for k, v in dup["permissions"].items() if v == "ALLOW"],
            permissions_denied=[k for k, v in dup["permissions"].items() if v == "DENY"],
        )
        return copy.deepcopy(dup)

    def set_org_custom_role_status(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        role_id: str,
        status: str,
    ) -> Dict[str, Any]:
        return self.update_org_custom_role(
            actor_role, actor_tenant_id, target_tenant_id, role_id, status=status
        )

    def delete_org_custom_role(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        role_id: str,
    ) -> Dict[str, Any]:
        self._assert_org_custom_role_admin(actor_role, actor_tenant_id, target_tenant_id)
        gov = self._ensure_state()
        org_roles = gov["org_custom_roles"][target_tenant_id]
        removed = org_roles.pop(role_id, None)
        if not removed:
            raise TenantIsolationError(f"Custom role '{role_id}' not found in organisation '{target_tenant_id}'.")
        # Detach any child roles that inherited from the deleted role
        for child in org_roles.values():
            if child.get("parent_role_id") == role_id:
                child["parent_role_id"] = None
        # Immediately revoke from all members holding this custom role
        revoked_from = 0
        for m in gov["org_members"][target_tenant_id]:
            rids = m.get("custom_role_ids", [])
            if role_id in rids:
                m["custom_role_ids"] = [r for r in rids if r != role_id]
                revoked_from += 1
        self._log_org_permission_change(
            target_tenant_id,
            actor_role,
            "CUSTOM_ROLE_DELETED",
            f"Deleted custom role '{removed['name']}' (immediately revoked from {revoked_from} member(s)).",
            target_name=removed["name"],
        )
        return {"deleted": True, "role_id": role_id, "name": removed["name"], "revoked_from_members": revoked_from}

    def preview_org_custom_role(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        role_id: str,
    ) -> Dict[str, Any]:
        self._assert_org_custom_role_admin(actor_role, actor_tenant_id, target_tenant_id)
        gov = self._ensure_state()
        org_roles = gov["org_custom_roles"][target_tenant_id]
        role = org_roles.get(role_id)
        if not role:
            raise TenantIsolationError(f"Custom role '{role_id}' not found in organisation '{target_tenant_id}'.")
        org_restrictions = list(gov["org_workspaces"][target_tenant_id].get("org_security_restrictions", []) or [])
        return self._compute_role_preview_payload(role, org_roles, org_restrictions)

    def update_org_multi_role_policy(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        allow_multiple_custom_roles: bool,
    ) -> Dict[str, Any]:
        self._assert_org_custom_role_admin(actor_role, actor_tenant_id, target_tenant_id)
        gov = self._ensure_state()
        ws = gov["org_workspaces"][target_tenant_id]
        ws["allow_multiple_custom_roles"] = bool(allow_multiple_custom_roles)
        ws["updated_at"] = iso_now()
        self._log_org_permission_change(
            target_tenant_id,
            actor_role,
            "MULTI_ROLE_POLICY_UPDATED",
            f"Set allow_multiple_custom_roles = {ws['allow_multiple_custom_roles']}.",
            target_name=target_tenant_id,
        )
        return {"tenant_id": target_tenant_id, "allow_multiple_custom_roles": ws["allow_multiple_custom_roles"]}

    def update_org_security_restrictions(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        restricted_permissions: List[str],
    ) -> Dict[str, Any]:
        """
        Configures Priority 2 Organisation-Level Security Restrictions.
        Any permission placed here is hard-denied for EVERY member in the organisation,
        even if granted by an explicit role ALLOW or explicit individual ALLOW.
        """
        self._assert_org_custom_role_admin(actor_role, actor_tenant_id, target_tenant_id)
        clean: List[str] = []
        for k in restricted_permissions or []:
            key = str(k).strip()
            if key not in ORG_CUSTOM_PERMISSION_KEYS:
                raise ValueError(f"Unknown organisational permission '{key}' cannot be added to org security restrictions.")
            if key not in clean:
                clean.append(key)
        gov = self._ensure_state()
        ws = gov["org_workspaces"][target_tenant_id]
        ws["org_security_restrictions"] = clean
        ws["updated_at"] = iso_now()
        self._log_org_permission_change(
            target_tenant_id,
            actor_role,
            "ORG_SECURITY_RESTRICTIONS_UPDATED",
            f"Updated Priority 2 org-level hard restrictions ({len(clean)} blocked: {', '.join(clean) if clean else 'None'}).",
            target_name=target_tenant_id,
            permissions_denied=clean,
        )
        return {"tenant_id": target_tenant_id, "org_security_restrictions": clean}

    def assign_member_custom_roles(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        member_id: str,
        custom_role_ids: List[str],
        individual_permissions: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Assigns one or multiple organisation custom roles + optional individual permission overrides
        to a member. Takes effect immediately; strictly confined to `target_tenant_id`.
        """
        self._assert_org_custom_role_admin(actor_role, actor_tenant_id, target_tenant_id)
        gov = self._ensure_state()
        ws = gov["org_workspaces"][target_tenant_id]
        org_roles = gov["org_custom_roles"][target_tenant_id]
        members = gov["org_members"][target_tenant_id]
        member = next((m for m in members if m["member_id"] == member_id), None)
        if not member:
            raise TenantIsolationError(f"Member '{member_id}' not found in organisation '{target_tenant_id}'.")

        unique_ids = []
        for rid in custom_role_ids:
            if rid not in org_roles:
                raise PermissionDeniedError(
                    f"Organisational Role Isolation: Role '{rid}' does not belong to organisation '{target_tenant_id}'."
                )
            if rid not in unique_ids:
                unique_ids.append(rid)

        if not ws.get("allow_multiple_custom_roles", True) and len(unique_ids) > 1:
            raise ValueError(
                "This organisation's policy allows only 1 custom role per member. Enable multiple roles per member first."
            )

        clean_indiv: Dict[str, str] = {}
        if individual_permissions is not None:
            for k, v in individual_permissions.items():
                key = str(k).strip()
                if key in FORBIDDEN_CUSTOM_ROLE_PERMISSIONS or key not in ORG_CUSTOM_PERMISSION_KEYS:
                    raise PermissionDeniedError(
                        f"Security Policy Violation: Individual override '{key}' is not an allowed organisational permission."
                    )
                val = str(v).strip().upper()
                if val in {"ALLOW", "DENY"}:
                    clean_indiv[key] = val
            member["individual_permissions"] = clean_indiv

        member["custom_role_ids"] = unique_ids
        effective = self.compute_member_effective_permissions(target_tenant_id, member)
        role_names = [org_roles[rid]["name"] for rid in unique_ids]
        indiv_granted = [k for k, v in member.get("individual_permissions", {}).items() if v == "ALLOW"]
        indiv_denied = [k for k, v in member.get("individual_permissions", {}).items() if v == "DENY"]
        self._log_org_permission_change(
            target_tenant_id,
            actor_role,
            "MEMBER_CUSTOM_ROLES_ASSIGNED",
            f"Assigned {member['display_name']} -> roles: {', '.join(role_names) if role_names else 'None'} "
            f"({len(effective['allowed_keys'])} effective ALLOW, {effective['summary']['conflict_count']} conflict(s) resolved; active immediately).",
            target_name=member["display_name"],
            permissions_granted=effective["allowed_keys"],
            permissions_denied=indiv_denied,
        )
        out = copy.deepcopy(member)
        out["effective"] = effective
        return out

    def get_member_permission_evaluation(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        member_id: str,
    ) -> Dict[str, Any]:
        """Returns the full Section 7G permission evaluation matrix for a specific member."""
        self._assert_org_custom_role_admin(actor_role, actor_tenant_id, target_tenant_id)
        gov = self._ensure_state()
        members = gov["org_members"][target_tenant_id]
        member = next((m for m in members if m["member_id"] == member_id), None)
        if not member:
            raise TenantIsolationError(f"Member '{member_id}' not found in organisation '{target_tenant_id}'.")
        eff = self.compute_member_effective_permissions(target_tenant_id, member)
        return {
            "tenant_id": target_tenant_id,
            "member_id": member["member_id"],
            "display_name": member["display_name"],
            "department": member.get("department", ""),
            "status": member.get("status", "ACTIVE"),
            "assigned_role_names": eff["assigned_role_names"],
            "individual_permissions": copy.deepcopy(member.get("individual_permissions", {})),
            "effective": eff,
        }

    def enforce_member_permission(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        member_id: str,
        permission_key: str,
    ) -> Dict[str, Any]:
        """
        Section 7E Backend-Level Permission Enforcement Gate.
        Performs live server-side revalidation of tenant isolation, platform security restrictions
        (Priority 1), organisation restrictions (Priority 2), explicit Deny rules (Priorities 3-4),
        explicit Allow rules (Priorities 5-6), inheritance (Priority 7), and Default Deny (Priority 8).
        Raises PermissionDeniedError (HTTP 403) on any unauthorized or bypassed action.
        """
        self._assert_org_custom_role_admin(actor_role, actor_tenant_id, target_tenant_id)
        key = str(permission_key).strip()
        if key in FORBIDDEN_CUSTOM_ROLE_PERMISSIONS:
            raise PermissionDeniedError(
                f"Backend Enforcement Blocked (Priority 1 — PLATFORM_SECURITY_RESTRICTION): "
                f"Permission '{key}' is permanently forbidden at the platform security layer."
            )
        if key not in ORG_CUSTOM_PERMISSION_KEYS:
            raise PermissionDeniedError(
                f"Backend Enforcement Blocked (Priority 8 — DEFAULT_DENY): "
                f"Unknown permission '{key}' is denied by default."
            )
        gov = self._ensure_state()
        member = next((m for m in gov["org_members"][target_tenant_id] if m["member_id"] == member_id), None)
        if not member:
            raise TenantIsolationError(f"Member '{member_id}' not found in organisation '{target_tenant_id}'.")

        eff = self.compute_member_effective_permissions(target_tenant_id, member)
        row = next(r for r in eff["evaluation"] if r["key"] == key)
        if row["decision"] != "ALLOW":
            raise PermissionDeniedError(
                f"Backend Enforcement Blocked (Priority {row['priority_level']} — {row['winning_rule']}): "
                f"Member '{member['display_name']}' is DENIED '{key}'. Source: {row['source']}. Reason: {row['reason']}"
            )
        return {
            "authorized": True,
            "tenant_id": target_tenant_id,
            "member_id": member["member_id"],
            "member_name": member["display_name"],
            "permission_key": key,
            "decision": "ALLOW",
            "priority_level": row["priority_level"],
            "winning_rule": row["winning_rule"],
            "source": row["source"],
            "reason": row["reason"],
            "verified_at": iso_now(),
        }

    def get_org_permission_audit(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
    ) -> Dict[str, Any]:
        """Returns the organisation's private structured permission audit trail (strictly blocked for Master Owner/Admin)."""
        self._assert_org_custom_role_admin(actor_role, actor_tenant_id, target_tenant_id)
        gov = self._ensure_state()
        return {
            "tenant_id": target_tenant_id,
            "master_owner_blocked": True,
            "audit_entries": copy.deepcopy(gov["org_permission_history"][target_tenant_id][:60]),
        }

"""
OmniSpace Tenant-Private Organisation Workspace Engine:
- Reading Materials & Knowledge Library (backed by org cloud / on-prem storage).
- Customizable Tasks, Assignments, Submissions & Workflows (custom stages, custom fields, templates).
- Dedicated Tenant-Private Organisation Profile (About Us summary, WhatsApp links, Social Media links).

All content is encrypted under the tenant's CMEK envelope via TenantVaultEngine
and protected by the Zero-Visibility Firewall (MASTER_OWNER / MASTER_ADMIN blocked by default).
"""

from __future__ import annotations

import copy
import urllib.parse
import uuid
from typing import Any, Dict, List, Optional

from backend.core import PermissionDeniedError, TenantIsolationError, iso_now
from backend.platform_access import SAMPLE_ORGS
from backend.tenant_vault import TenantVaultEngine


DEFAULT_WORKFLOW_SCHEMA = {
    "stages": ["Backlog", "Assigned", "In Progress", "Under Review", "Completed"],
    "priorities": ["LOW", "MEDIUM", "HIGH", "URGENT"],
    "item_types": ["TASK", "ASSIGNMENT", "READING_CHECK", "PROJECT", "ANNOUNCEMENT"],
    "custom_fields": [
        {"key": "discipline", "label": "Discipline / Department", "field_type": "text", "required": False},
        {"key": "max_score", "label": "Max Score / Points", "field_type": "number", "required": False},
        {"key": "submission_format", "label": "Submission Format", "field_type": "select", "options": ["PDF", "GitHub Link", "Doc", "In-Person"], "required": False},
    ],
}


def _validate_url(url: str, field_name: str) -> str:
    clean = (url or "").strip()
    if not clean:
        return ""
    parsed = urllib.parse.urlparse(clean)
    if parsed.scheme not in ("https", "http"):
        raise ValueError(f"{field_name} must start with https:// or http://")
    return clean


class OrgWorkspaceEngine:
    """Manages encrypted org reading materials, customizable tasks/assignments, and org profiles."""

    def __init__(self, store: Any, vault: TenantVaultEngine) -> None:
        self.store = store
        self.vault = vault
        self._ensure_initialized()

    def _ensure_initialized(self) -> None:
        if not hasattr(self.store, "org_workspaces_data") or not isinstance(self.store.org_workspaces_data, dict):
            self.store.org_workspaces_data = {}
        if not hasattr(self.store, "org_profiles") or not isinstance(self.store.org_profiles, dict):
            self.store.org_profiles = {}
        for tid in list(self.store.organizations.keys()):
            if tid not in self.store.org_workspaces_data:
                self._seed_org_workspace(tid)
            if tid not in self.store.org_profiles:
                self._seed_org_profile(tid)

    def _seed_org_workspace(self, tenant_id: str) -> None:
        org_name = self.store.organizations.get(tenant_id, {}).get("name", tenant_id)
        if tenant_id not in SAMPLE_ORGS:
            self._save_ws(tenant_id, {
                "workflow_schema": copy.deepcopy(DEFAULT_WORKFLOW_SCHEMA), "reading_materials": [], "tasks": []})
            return
        plain_ws = {
            "workflow_schema": copy.deepcopy(DEFAULT_WORKFLOW_SCHEMA),
            "reading_materials": [
                {
                    "material_id": f"mat-{tenant_id[:6]}-01",
                    "tenant_id": tenant_id,
                    "title": f"{org_name} — Orientation & Lab Safety Handbook",
                    "category": "HANDBOOK",
                    "discipline": "General",
                    "summary": "Core institutional guidelines, lab protocols, and campus directory.",
                    "resource_url": "",
                    "storage_target": "ORG_CLOUD",
                    "tags": ["orientation", "mandatory"],
                    "uploaded_by": "Org Admin",
                    "created_at": iso_now(),
                }
            ],
            "tasks": [
                {
                    "task_id": f"tsk-{tenant_id[:6]}-01",
                    "tenant_id": tenant_id,
                    "title": "Semester Timetable & Resource Audit",
                    "description": "Verify room capacities, A/V readiness, and upload syllabus reading packs.",
                    "item_type": "ASSIGNMENT",
                    "stage": "In Progress",
                    "priority": "HIGH",
                    "assignee": "Department Coordinator",
                    "due_date": "2026-12-20",
                    "linked_material_ids": [f"mat-{tenant_id[:6]}-01"],
                    "custom_values": {"discipline": "Computer Science", "max_score": 100, "submission_format": "PDF"},
                    "checklist": [
                        {"label": "Review lab safety sheet", "done": True},
                        {"label": "Submit floor occupancy checklist", "done": False},
                    ],
                    "submissions": [],
                    "created_by": "Org Admin",
                    "created_at": iso_now(),
                    "updated_at": iso_now(),
                }
            ],
        }
        self.store.org_workspaces_data[tenant_id] = self.vault.encrypt_tenant_json(
            tenant_id, plain_ws, context_label="org_workspace"
        )

    def _seed_org_profile(self, tenant_id: str) -> None:
        org_name = self.store.organizations.get(tenant_id, {}).get("name", tenant_id)
        plain_profile = {
            "tenant_id": tenant_id,
            "display_name": org_name,
            "tagline": "Smart Institutional Workspace & Campus Operations",
            "about_summary": f"{org_name} private institutional profile. Only visible to authenticated members of this organisation.",
            "website_url": "",
            "whatsapp_links": [],
            "social_links": {
                "linkedin": "",
                "instagram": "",
                "youtube": "",
                "twitter_x": "",
                "facebook": "",
                "github": "",
                "custom_links": [],
            },
            "visibility": "TENANT_ONLY_ENCRYPTED",
            "updated_at": iso_now(),
        }
        self.store.org_profiles[tenant_id] = self.vault.encrypt_tenant_json(
            tenant_id, plain_profile, context_label="org_profile"
        )

    def _load_ws(self, tenant_id: str) -> Dict[str, Any]:
        self._ensure_initialized()
        if tenant_id not in self.store.org_workspaces_data:
            self._seed_org_workspace(tenant_id)
        return self.vault.decrypt_tenant_json(tenant_id, self.store.org_workspaces_data[tenant_id])

    def _save_ws(self, tenant_id: str, plain_ws: Dict[str, Any]) -> None:
        self.store.org_workspaces_data[tenant_id] = self.vault.encrypt_tenant_json(
            tenant_id, plain_ws, context_label="org_workspace"
        )

    def get_workspace_bundle(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
    ) -> Dict[str, Any]:
        access = self.vault.assert_tenant_content_access(
            actor_role, actor_tenant_id, target_tenant_id,
            action="read_org_workspace_bundle", required_scope="workspace_read",
        )
        ws = self._load_ws(target_tenant_id)
        return {
            "tenant_id": target_tenant_id,
            "access_mode": access["access_mode"],
            "encrypted_at_rest": True,
            "workflow_schema": ws["workflow_schema"],
            "reading_materials": ws["reading_materials"],
            "tasks": ws["tasks"],
        }

    def update_workflow_schema(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        stages: Optional[List[str]] = None,
        priorities: Optional[List[str]] = None,
        item_types: Optional[List[str]] = None,
        custom_fields: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        self.vault.assert_tenant_content_access(
            actor_role, actor_tenant_id, target_tenant_id,
            action="update_workflow_schema", required_scope="workspace_admin",
            require_org_admin=True,
        )
        ws = self._load_ws(target_tenant_id)
        schema = ws["workflow_schema"]
        if stages is not None:
            cleaned = [s.strip() for s in stages if s.strip()]
            if not cleaned:
                raise ValueError("At least one workflow stage is required.")
            schema["stages"] = cleaned
        if priorities is not None:
            cleaned_p = [p.strip().upper() for p in priorities if p.strip()]
            if cleaned_p:
                schema["priorities"] = cleaned_p
        if item_types is not None:
            cleaned_t = [t.strip().upper() for t in item_types if t.strip()]
            if cleaned_t:
                schema["item_types"] = cleaned_t
        if custom_fields is not None:
            validated_fields = []
            for f in custom_fields:
                key = str(f.get("key", "")).strip()
                label = str(f.get("label", key)).strip()
                if not key:
                    continue
                validated_fields.append({
                    "key": key,
                    "label": label,
                    "field_type": str(f.get("field_type", "text")).strip().lower(),
                    "options": list(f.get("options", [])),
                    "required": bool(f.get("required", False)),
                })
            schema["custom_fields"] = validated_fields
        self._save_ws(target_tenant_id, ws)
        return copy.deepcopy(schema)

    def add_reading_material(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        title: str,
        summary: str = "",
        category: str = "READING",
        discipline: str = "General",
        resource_url: str = "",
        storage_target: str = "ORG_CLOUD",
        tags: Optional[List[str]] = None,
        uploaded_by: str = "Member",
    ) -> Dict[str, Any]:
        self.vault.assert_tenant_content_access(
            actor_role, actor_tenant_id, target_tenant_id,
            action="add_reading_material", required_scope="workspace_write",
        )
        if actor_role.upper() not in ("CENTRAL_ADMIN", "FACILITY_MANAGER", "INSTRUCTOR"):
            raise PermissionDeniedError("Only Org Admin, Manager, or Instructor can publish reading materials.")
        if not title.strip():
            raise ValueError("Reading material title is required.")
        url = _validate_url(resource_url, "resource_url") if resource_url.strip() else ""
        ws = self._load_ws(target_tenant_id)
        item = {
            "material_id": f"mat-{uuid.uuid4().hex[:8]}",
            "tenant_id": target_tenant_id,
            "title": title.strip(),
            "category": category.strip().upper() or "READING",
            "discipline": discipline.strip() or "General",
            "summary": summary.strip(),
            "resource_url": url,
            "storage_target": storage_target.strip().upper() or "ORG_CLOUD",
            "tags": [t.strip() for t in (tags or []) if t.strip()],
            "uploaded_by": uploaded_by.strip() or actor_role,
            "created_at": iso_now(),
        }
        ws["reading_materials"].insert(0, item)
        self._save_ws(target_tenant_id, ws)
        return item

    def delete_reading_material(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        material_id: str,
    ) -> Dict[str, Any]:
        self.vault.assert_tenant_content_access(
            actor_role, actor_tenant_id, target_tenant_id,
            action="delete_reading_material", required_scope="workspace_write",
            require_org_admin=True,
        )
        ws = self._load_ws(target_tenant_id)
        before = len(ws["reading_materials"])
        ws["reading_materials"] = [m for m in ws["reading_materials"] if m["material_id"] != material_id]
        if len(ws["reading_materials"]) == before:
            raise TenantIsolationError(f"Reading material '{material_id}' not found.")
        self._save_ws(target_tenant_id, ws)
        return {"deleted": True, "material_id": material_id}

    def create_task(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        title: str,
        description: str = "",
        item_type: str = "TASK",
        stage: Optional[str] = None,
        priority: str = "MEDIUM",
        assignee: str = "Unassigned",
        due_date: str = "",
        linked_material_ids: Optional[List[str]] = None,
        custom_values: Optional[Dict[str, Any]] = None,
        checklist: Optional[List[Dict[str, Any]]] = None,
        created_by: str = "Member",
    ) -> Dict[str, Any]:
        self.vault.assert_tenant_content_access(
            actor_role, actor_tenant_id, target_tenant_id,
            action="create_task", required_scope="workspace_write",
        )
        if actor_role.upper() not in ("CENTRAL_ADMIN", "FACILITY_MANAGER", "INSTRUCTOR"):
            raise PermissionDeniedError("Only Org Admin, Manager, or Instructor can create tasks/assignments.")
        if not title.strip():
            raise ValueError("Task or assignment title is required.")
        ws = self._load_ws(target_tenant_id)
        schema = ws["workflow_schema"]
        chosen_stage = stage.strip() if stage and stage.strip() else schema["stages"][0]
        if chosen_stage not in schema["stages"]:
            schema["stages"].append(chosen_stage)

        task = {
            "task_id": f"tsk-{uuid.uuid4().hex[:8]}",
            "tenant_id": target_tenant_id,
            "title": title.strip(),
            "description": description.strip(),
            "item_type": item_type.strip().upper() or "TASK",
            "stage": chosen_stage,
            "priority": priority.strip().upper() or "MEDIUM",
            "assignee": assignee.strip() or "Unassigned",
            "due_date": due_date.strip(),
            "linked_material_ids": list(linked_material_ids or []),
            "custom_values": dict(custom_values or {}),
            "checklist": [
                {"label": str(c.get("label", "")).strip(), "done": bool(c.get("done", False))}
                for c in (checklist or [])
                if str(c.get("label", "")).strip()
            ],
            "submissions": [],
            "created_by": created_by.strip() or actor_role,
            "created_at": iso_now(),
            "updated_at": iso_now(),
        }
        ws["tasks"].insert(0, task)
        self._save_ws(target_tenant_id, ws)
        return task

    def update_task(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        task_id: str,
        stage: Optional[str] = None,
        priority: Optional[str] = None,
        assignee: Optional[str] = None,
        custom_values: Optional[Dict[str, Any]] = None,
        submission: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        self.vault.assert_tenant_content_access(
            actor_role, actor_tenant_id, target_tenant_id,
            action="update_task", required_scope="workspace_write",
        )
        if actor_role.upper() not in ("CENTRAL_ADMIN", "FACILITY_MANAGER", "INSTRUCTOR"):
            raise PermissionDeniedError("Only staff can change tasks.")
        ws = self._load_ws(target_tenant_id)
        task = next((t for t in ws["tasks"] if t["task_id"] == task_id), None)
        if not task:
            raise TenantIsolationError(f"Task '{task_id}' not found in tenant '{target_tenant_id}'.")
        if stage is not None and stage.strip():
            task["stage"] = stage.strip()
        if priority is not None and priority.strip():
            task["priority"] = priority.strip().upper()
        if assignee is not None:
            task["assignee"] = assignee.strip()
        if custom_values is not None:
            task["custom_values"].update(custom_values)
        if submission is not None:
            task["submissions"].append({
                "submission_id": f"sub-{uuid.uuid4().hex[:8]}",
                "submitted_by": str(submission.get("submitted_by", actor_role)).strip(),
                "notes": str(submission.get("notes", "")).strip(),
                "link_url": _validate_url(str(submission.get("link_url", "")), "link_url") if submission.get("link_url") else "",
                "submitted_at": iso_now(),
            })
        task["updated_at"] = iso_now()
        self._save_ws(target_tenant_id, ws)
        return task

    def get_org_profile(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
    ) -> Dict[str, Any]:
        self._ensure_initialized()
        self.vault.assert_tenant_content_access(
            actor_role, actor_tenant_id, target_tenant_id,
            action="read_org_profile", required_scope="profile_read",
        )
        if target_tenant_id not in self.store.org_profiles:
            self._seed_org_profile(target_tenant_id)
        return self.vault.decrypt_tenant_json(target_tenant_id, self.store.org_profiles[target_tenant_id])

    def update_org_profile(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        display_name: Optional[str] = None,
        tagline: Optional[str] = None,
        about_summary: Optional[str] = None,
        website_url: Optional[str] = None,
        whatsapp_links: Optional[List[Dict[str, str]]] = None,
        social_links: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        self._ensure_initialized()
        self.vault.assert_tenant_content_access(
            actor_role, actor_tenant_id, target_tenant_id,
            action="update_org_profile", required_scope="profile_write",
            require_org_admin=True,
        )
        if target_tenant_id not in self.store.org_profiles:
            self._seed_org_profile(target_tenant_id)
        profile = self.vault.decrypt_tenant_json(target_tenant_id, self.store.org_profiles[target_tenant_id])

        if display_name is not None and display_name.strip():
            profile["display_name"] = display_name.strip()
        if tagline is not None:
            profile["tagline"] = tagline.strip()
        if about_summary is not None:
            profile["about_summary"] = about_summary.strip()[:2000]
        if website_url is not None:
            profile["website_url"] = _validate_url(website_url, "website_url")
        if whatsapp_links is not None:
            cleaned_wa = []
            for item in whatsapp_links:
                lbl = str(item.get("label", "")).strip()
                url = _validate_url(str(item.get("url", "")), "whatsapp_link")
                if lbl and url:
                    cleaned_wa.append({
                        "label": lbl,
                        "url": url,
                        "audience": str(item.get("audience", "All Members")).strip(),
                    })
            profile["whatsapp_links"] = cleaned_wa
        if social_links is not None:
            sl = profile.setdefault("social_links", {})
            for key in ("linkedin", "instagram", "youtube", "twitter_x", "facebook", "github"):
                if key in social_links:
                    sl[key] = _validate_url(str(social_links[key] or ""), key)
            if "custom_links" in social_links and isinstance(social_links["custom_links"], list):
                sl["custom_links"] = [
                    {"label": str(c.get("label", "")).strip(), "url": _validate_url(str(c.get("url", "")), "custom_link")}
                    for c in social_links["custom_links"]
                    if str(c.get("label", "")).strip() and str(c.get("url", "")).strip()
                ]
        profile["visibility"] = "TENANT_ONLY_ENCRYPTED"
        profile["updated_at"] = iso_now()

        self.store.org_profiles[target_tenant_id] = self.vault.encrypt_tenant_json(
            target_tenant_id, profile, context_label="org_profile"
        )
        return profile

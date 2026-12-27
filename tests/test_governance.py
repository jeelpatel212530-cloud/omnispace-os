"""
Unit tests for OmniSpace Master Owner & Organisation Admin Governance Engine.

Verifies strict 3-tier RBAC, Master Owner immutability, Admin privacy-by-default,
Organisational Privacy Firewall, zero Master Owner notifications on org member changes,
and voluntary org-initiated Service Provider selection & revocation.
"""

from __future__ import annotations

import unittest

from backend.core import OmniSpaceStore, PermissionDeniedError
from backend.governance import GovernanceEngine


class TestMasterOwnerAndOrgGovernance(unittest.TestCase):
    def setUp(self) -> None:
        self.store = OmniSpaceStore()
        self.gov = GovernanceEngine(self.store)

    def test_master_owner_manages_platform_and_onprem_admins(self) -> None:
        dash = self.gov.get_master_owner_dashboard("MASTER_OWNER")
        self.assertEqual(dash["master_owner"]["role"], "MASTER_OWNER")
        self.assertTrue(dash["master_owner"]["protected"])
        self.assertFalse(dash["privacy_boundaries"]["can_view_org_private_data"])
        self.assertFalse(dash["privacy_boundaries"]["receives_org_member_notifications"])
        self.assertFalse(dash["privacy_boundaries"]["can_view_admin_residential_address"])

        created = self.gov.add_platform_admin(
            actor_role="MASTER_OWNER",
            display_name="Karan Desai",
            admin_type="ON_PREM_ADMIN",
            org_id="horizon-univ",
            deployment_scope="On-Premises Server Rack B",
            email="karan@horizon.edu",
            phone="+91-99000-12345",
            share_email_with_owner=False,
            share_contact_with_owner=False,
        )
        self.assertEqual(created["admin_type"], "ON_PREM_ADMIN")
        self.assertEqual(created["org_id"], "horizon-univ")
        # Privacy-by-default: email, phone, and residential address must be hidden
        self.assertEqual(created["email"], "Private (Not Shared)")
        self.assertEqual(created["phone"], "Private (Not Shared)")
        self.assertEqual(created["residential_address"], "Private (Always Protected)")

        suspended = self.gov.update_platform_admin_status("MASTER_OWNER", created["admin_id"], "SUSPENDED")
        self.assertEqual(suspended["status"], "SUSPENDED")

        reactivated = self.gov.update_platform_admin_status("MASTER_OWNER", created["admin_id"], "ACTIVE")
        self.assertEqual(reactivated["status"], "ACTIVE")

        removed = self.gov.remove_platform_admin("MASTER_OWNER", created["admin_id"])
        self.assertTrue(removed["removed"])

    def test_non_master_roles_blocked_from_admin_management(self) -> None:
        # MASTER_ADMIN cannot access Master Owner Dashboard or choose/remove Master Admins
        with self.assertRaises(PermissionDeniedError):
            self.gov.get_master_owner_dashboard("MASTER_ADMIN")
        with self.assertRaises(PermissionDeniedError):
            self.gov.add_master_admin("MASTER_ADMIN", "Unauthorized Peer")

        # All roles below MASTER_ADMIN are blocked from Personal Admin Control and all admin CRUD
        for role in ("PLATFORM_ADMIN", "ON_PREM_ADMIN", "CENTRAL_ADMIN", "FACILITY_MANAGER", "INSTRUCTOR", "STANDARD_USER"):
            with self.assertRaises(PermissionDeniedError):
                self.gov.get_master_owner_dashboard(role)
            with self.assertRaises(PermissionDeniedError):
                self.gov.get_personal_admin_control(role)
            with self.assertRaises(PermissionDeniedError):
                self.gov.add_master_admin(role, "Unauthorized Master")
            with self.assertRaises(PermissionDeniedError):
                self.gov.add_platform_admin(role, "Unauthorized", "PLATFORM_ADMIN", "horizon-univ")

    def test_personal_admin_control_and_master_admin_hierarchy(self) -> None:
        # Tier 0: Master Owner Personal Admin Control
        owner_ctrl = self.gov.get_personal_admin_control("MASTER_OWNER")
        self.assertEqual(owner_ctrl["command_tier"], "TIER_0_MASTER_OWNER")
        self.assertTrue(owner_ctrl["capabilities"]["can_choose_or_remove_master_admins"])
        self.assertTrue(owner_ctrl["capabilities"]["can_manage_lower_admins"])

        # Master Owner chooses, suspends, reactivates, and removes a Master Admin
        chosen = self.gov.add_master_admin(
            "MASTER_OWNER", "Devansh Patel", "devansh@omnispace.io", "Lead Master Admin"
        )
        self.assertEqual(chosen["role"], "MASTER_ADMIN")
        self.assertEqual(chosen["status"], "ACTIVE")
        self.assertIn(chosen["provider_id"], self.store.governance_state["service_provider_team"])

        susp_ma = self.gov.update_master_admin_status("MASTER_OWNER", chosen["master_admin_id"], "SUSPENDED")
        self.assertEqual(susp_ma["status"], "SUSPENDED")
        self.assertEqual(
            self.store.governance_state["service_provider_team"][chosen["provider_id"]]["status"], "SUSPENDED"
        )

        react_ma = self.gov.update_master_admin_status("MASTER_OWNER", chosen["master_admin_id"], "ACTIVE")
        self.assertEqual(react_ma["status"], "ACTIVE")

        # Tier 1: Chosen Master Admin Personal Admin Control
        ma_ctrl = self.gov.get_personal_admin_control("MASTER_ADMIN")
        self.assertEqual(ma_ctrl["command_tier"], "TIER_1_MASTER_ADMIN")
        self.assertFalse(ma_ctrl["capabilities"]["can_choose_or_remove_master_admins"])
        self.assertTrue(ma_ctrl["capabilities"]["can_manage_lower_admins"])

        # Master Admin CANNOT touch Master Owner or peer Master Admins
        with self.assertRaises(PermissionDeniedError):
            self.gov.attempt_modify_master_owner("MASTER_ADMIN", "remove")
        with self.assertRaises(PermissionDeniedError):
            self.gov.update_master_admin_status("MASTER_ADMIN", chosen["master_admin_id"], "SUSPENDED")
        with self.assertRaises(PermissionDeniedError):
            self.gov.remove_master_admin("MASTER_ADMIN", chosen["master_admin_id"])
        with self.assertRaises(PermissionDeniedError):
            self.gov.remove_platform_admin("MASTER_ADMIN", chosen["master_admin_id"])

        # Master Admin CAN appoint, suspend, reactivate, and remove admins below them
        lower = self.gov.add_platform_admin(
            actor_role="MASTER_ADMIN",
            display_name="Riya Shah",
            admin_type="ON_PREM_ADMIN",
            org_id="apex-coaching",
            deployment_scope="Edge Node West",
        )
        self.assertEqual(lower["admin_type"], "ON_PREM_ADMIN")
        lower_susp = self.gov.update_platform_admin_status("MASTER_ADMIN", lower["admin_id"], "SUSPENDED")
        self.assertEqual(lower_susp["status"], "SUSPENDED")
        lower_act = self.gov.update_platform_admin_status("MASTER_ADMIN", lower["admin_id"], "ACTIVE")
        self.assertEqual(lower_act["status"], "ACTIVE")
        lower_rem = self.gov.remove_platform_admin("MASTER_ADMIN", lower["admin_id"])
        self.assertTrue(lower_rem["removed"])

        # Master Owner removes chosen Master Admin -> also synced out of service_provider_team
        rem_ma = self.gov.remove_master_admin("MASTER_OWNER", chosen["master_admin_id"])
        self.assertTrue(rem_ma["removed"])
        self.assertNotIn(chosen["provider_id"], self.store.governance_state["service_provider_team"])

    def test_admin_voluntary_contact_sharing_and_permanent_address_privacy(self) -> None:
        # Master Owner cannot read or overwrite admin self-privacy profile
        with self.assertRaises(PermissionDeniedError):
            self.gov.get_admin_self_profile("MASTER_OWNER", "padm-02")
        with self.assertRaises(PermissionDeniedError):
            self.gov.update_admin_privacy_settings("MASTER_OWNER", "padm-02", share_email_with_owner=True)

        # Admin voluntarily enables email sharing & updates residential address
        res = self.gov.update_admin_privacy_settings(
            actor_role="ON_PREM_ADMIN",
            admin_id="padm-02",
            share_email_with_owner=True,
            share_contact_with_owner=False,
            residential_address="42 Private Residency, Ahmedabad",
        )
        # Admin sees their own address
        self.assertEqual(res["self_view"]["residential_address"], "42 Private Residency, Ahmedabad")
        # Master Owner sees voluntarily shared email, NOT phone, and NEVER residential address
        owner_view = res["master_owner_view"]
        self.assertEqual(owner_view["email"], "priya.nair@apexcoaching.invalid")
        self.assertEqual(owner_view["phone"], "Private (Not Shared)")
        self.assertEqual(owner_view["residential_address"], "Private (Always Protected)")

    def test_master_owner_immutability_against_all_admins(self) -> None:
        for role in ("MASTER_ADMIN", "PLATFORM_ADMIN", "ON_PREM_ADMIN", "CENTRAL_ADMIN"):
            with self.assertRaises(PermissionDeniedError):
                self.gov.attempt_modify_master_owner(role, "demote")
            with self.assertRaises(PermissionDeniedError):
                self.gov.remove_platform_admin(role, "master-owner-root")
            with self.assertRaises(PermissionDeniedError):
                self.gov.update_platform_admin_status(role, "master-owner-root", "SUSPENDED")

    def test_only_master_owner_and_master_admin_blocked_by_org_firewall(self) -> None:
        # ONLY MASTER_OWNER and MASTER_ADMIN (Service Provider Team) are blocked from org private data by default
        for role in ("MASTER_OWNER", "MASTER_ADMIN"):
            with self.assertRaises(PermissionDeniedError):
                self.gov.get_org_workspace(role, "horizon-univ", "horizon-univ")
            with self.assertRaises(PermissionDeniedError):
                self.gov.add_org_member(role, "horizon-univ", "horizon-univ", "Ghost", "g@horizon.edu", "INSTRUCTOR")

    def test_affiliated_platform_and_onprem_admins_have_own_org_access_only(self) -> None:
        before_platform_audit_len = len(self.gov.get_master_owner_dashboard("MASTER_OWNER")["platform_audit_log"])

        # PLATFORM_ADMIN & ON_PREM_ADMIN have full independent access to their OWN affiliated organisation
        for role, tid in (("PLATFORM_ADMIN", "horizon-univ"), ("ON_PREM_ADMIN", "apex-coaching")):
            other_tid = "apex-coaching" if tid == "horizon-univ" else "horizon-univ"
            ws = self.gov.get_org_workspace(role, tid, tid)
            self.assertEqual(ws["access_mode"], "ORG_ADMIN")
            self.assertTrue(ws["zero_master_owner_notification"])

            added = self.gov.add_org_member(
                actor_role=role,
                actor_tenant_id=tid,
                target_tenant_id=tid,
                display_name=f"Teacher via {role}",
                email=f"{role.lower()}@{tid}.edu",
                role="INSTRUCTOR",
                department="Physics",
            )
            self.assertEqual(added["role"], "INSTRUCTOR")
            removed = self.gov.remove_org_member(role, tid, tid, added["member_id"])
            self.assertTrue(removed["removed"])

            # Cross-org access MUST still be strictly blocked (HTTP 403)
            with self.assertRaises(PermissionDeniedError):
                self.gov.get_org_workspace(role, tid, other_tid)
            with self.assertRaises(PermissionDeniedError):
                self.gov.add_org_member(role, tid, other_tid, "Intruder", "bad@other.edu", "INSTRUCTOR")

        # Zero notifications leaked to Master Owner platform audit log
        after_platform_audit_len = len(self.gov.get_master_owner_dashboard("MASTER_OWNER")["platform_audit_log"])
        self.assertEqual(before_platform_audit_len, after_platform_audit_len)

    def test_org_admin_isolation_and_zero_master_owner_notifications(self) -> None:
        before_platform_audit_len = len(self.gov.get_master_owner_dashboard("MASTER_OWNER")["platform_audit_log"])

        # Org Admin manages own workspace independently
        ws = self.gov.get_org_workspace("CENTRAL_ADMIN", "horizon-univ", "horizon-univ")
        self.assertEqual(ws["access_mode"], "ORG_ADMIN")
        self.assertTrue(ws["zero_master_owner_notification"])

        new_teacher = self.gov.add_org_member(
            actor_role="CENTRAL_ADMIN",
            actor_tenant_id="horizon-univ",
            target_tenant_id="horizon-univ",
            display_name="Prof. Sneha Joshi",
            email="sneha.joshi@horizon.edu",
            role="INSTRUCTOR",
            department="Data Science",
        )
        self.assertEqual(new_teacher["role"], "INSTRUCTOR")

        promoted = self.gov.update_org_member(
            "CENTRAL_ADMIN", "horizon-univ", "horizon-univ", new_teacher["member_id"], role="FACILITY_MANAGER"
        )
        self.assertEqual(promoted["role"], "FACILITY_MANAGER")

        removed = self.gov.remove_org_member("CENTRAL_ADMIN", "horizon-univ", "horizon-univ", new_teacher["member_id"])
        self.assertTrue(removed["removed"])

        # Cross-org access must be strictly blocked
        with self.assertRaises(PermissionDeniedError):
            self.gov.get_org_workspace("CENTRAL_ADMIN", "horizon-univ", "apex-coaching")

        # Verify ZERO notifications/events appeared in Master Owner's platform_audit_log
        after_platform_audit_len = len(self.gov.get_master_owner_dashboard("MASTER_OWNER")["platform_audit_log"])
        self.assertEqual(before_platform_audit_len, after_platform_audit_len)

    def test_role_badges_shadow_wolf_and_master_only_logo_customization(self) -> None:
        badges = self.gov.get_role_badges()["badges"]
        self.assertEqual(badges["MASTER_OWNER"]["emblem_name"], "Shadow Wolf")
        self.assertEqual(badges["MASTER_OWNER"]["logo_url"], "/static/badges/shadow-wolf.svg")
        self.assertTrue(badges["MASTER_OWNER"]["customizable"])
        self.assertTrue(badges["MASTER_ADMIN"]["customizable"])
        for locked_role in ("PLATFORM_ADMIN", "ON_PREM_ADMIN", "CENTRAL_ADMIN", "FACILITY_MANAGER", "INSTRUCTOR", "STANDARD_USER"):
            self.assertIn(locked_role, badges)
            self.assertFalse(badges[locked_role]["customizable"])

        # Non-master roles are strictly blocked from changing ANY logo
        for role in ("PLATFORM_ADMIN", "ON_PREM_ADMIN", "CENTRAL_ADMIN", "FACILITY_MANAGER", "INSTRUCTOR", "STANDARD_USER"):
            with self.assertRaises(PermissionDeniedError):
                self.gov.update_role_badge_logo(role, "MASTER_ADMIN", "/static/badges/shadow-wolf.svg")
            with self.assertRaises(PermissionDeniedError):
                self.gov.update_role_badge_logo(role, role, "/static/badges/shadow-wolf.svg")

        # MASTER_ADMIN can change MASTER_ADMIN logo, but CANNOT change MASTER_OWNER (Shadow Wolf) or locked roles
        updated_ma = self.gov.update_role_badge_logo(
            "MASTER_ADMIN", "MASTER_ADMIN", "data:image/png;base64,iVBORw0KGgo=", "Alpha Crest"
        )
        self.assertEqual(updated_ma["logo_url"], "data:image/png;base64,iVBORw0KGgo=")
        self.assertEqual(updated_ma["emblem_name"], "Alpha Crest")
        with self.assertRaises(PermissionDeniedError):
            self.gov.update_role_badge_logo("MASTER_ADMIN", "MASTER_OWNER", "data:image/png;base64,iVBORw0KGgo=")
        with self.assertRaises(PermissionDeniedError):
            self.gov.update_role_badge_logo("MASTER_ADMIN", "CENTRAL_ADMIN", "data:image/png;base64,iVBORw0KGgo=")

        # MASTER_OWNER can customize Shadow Wolf logo and reset back to default
        custom_wolf = self.gov.update_role_badge_logo(
            "MASTER_OWNER", "MASTER_OWNER", "data:image/png;base64,iVBORw0KGgo=", "Shadow Wolf Prime"
        )
        self.assertEqual(custom_wolf["emblem_name"], "Shadow Wolf Prime")
        reset_wolf = self.gov.reset_role_badge_logo("MASTER_OWNER", "MASTER_OWNER")
        self.assertEqual(reset_wolf["logo_url"], "/static/badges/shadow-wolf.svg")
        self.assertEqual(reset_wolf["emblem_name"], "Shadow Wolf")


    def test_custom_roles_crud_duplicate_deactivate_preview_and_assignment(self) -> None:
        before_platform_audit_len = len(self.gov.get_master_owner_dashboard("MASTER_OWNER")["platform_audit_log"])

        dash = self.gov.get_org_custom_roles_dashboard("CENTRAL_ADMIN", "horizon-univ", "horizon-univ")
        self.assertTrue(dash["master_owner_blocked"])
        self.assertTrue(dash["allow_multiple_custom_roles"])
        self.assertGreaterEqual(len(dash["permission_catalog"]), 14)
        self.assertTrue(any(r["name"] == "Class Representative (CR)" for r in dash["roles"]))

        # Create custom role (ACR) with granular Allow/Deny permissions
        acr = self.gov.create_org_custom_role(
            actor_role="CENTRAL_ADMIN",
            actor_tenant_id="horizon-univ",
            target_tenant_id="horizon-univ",
            name="Assistant Class Representative (ACR)",
            description="Assists CR for Section B only.",
            scope_label="CS-2026 Section B",
            permissions={
                "book_rooms": "ALLOW",
                "take_attendance": "ALLOW",
                "add_material": "ALLOW",
                "report_faults": "DENY",
                "manage_people": "DENY",
            },
        )
        self.assertEqual(acr["permissions"]["book_rooms"], "ALLOW")
        self.assertEqual(acr["permissions"]["report_faults"], "DENY")
        self.assertEqual(acr["permissions"]["manage_people"], "DENY")

        # Preview role permissions before assigning
        preview = self.gov.preview_org_custom_role("CENTRAL_ADMIN", "horizon-univ", "horizon-univ", acr["role_id"])
        self.assertEqual(preview["allowed_count"], 3)
        self.assertEqual([p["key"] for p in preview["explicit_deny_permissions"]], ["report_faults", "manage_people"])

        # Duplicate & Edit role
        dup = self.gov.duplicate_org_custom_role("CENTRAL_ADMIN", "horizon-univ", "horizon-univ", acr["role_id"])
        self.assertIn("(Copy)", dup["name"])
        edited = self.gov.update_org_custom_role(
            "CENTRAL_ADMIN", "horizon-univ", "horizon-univ", dup["role_id"],
            name="Department Coordinator",
            permissions={"book_rooms": "ALLOW", "see_reports": "ALLOW"},
        )
        self.assertEqual(edited["name"], "Department Coordinator")

        # Assign multiple custom roles + explicit individual DENY override (immediate effect)
        assigned = self.gov.assign_member_custom_roles(
            actor_role="CENTRAL_ADMIN",
            actor_tenant_id="horizon-univ",
            target_tenant_id="horizon-univ",
            member_id="mem-hz-02",
            custom_role_ids=[acr["role_id"], edited["role_id"]],
            individual_permissions={"add_material": "DENY"},
        )
        eff = assigned["effective"]
        self.assertIn("take_attendance", eff["allowed_keys"])
        self.assertIn("see_reports", eff["allowed_keys"])
        # Individual DENY overrides role ALLOW immediately
        self.assertNotIn("add_material", eff["allowed_keys"])

        # Deactivating a role immediately removes its permissions from effective access
        self.gov.set_org_custom_role_status("CENTRAL_ADMIN", "horizon-univ", "horizon-univ", edited["role_id"], "INACTIVE")
        after = self.gov.get_member_permission_evaluation("CENTRAL_ADMIN", "horizon-univ", "horizon-univ", "mem-hz-02")
        self.assertNotIn("see_reports", after["effective"]["allowed_keys"])

        # Disabling multi-role policy blocks assigning 2 roles to a member
        self.gov.update_org_multi_role_policy("CENTRAL_ADMIN", "horizon-univ", "horizon-univ", False)
        with self.assertRaises(ValueError):
            self.gov.assign_member_custom_roles(
                "CENTRAL_ADMIN", "horizon-univ", "horizon-univ", "mem-hz-02", [acr["role_id"], edited["role_id"]]
            )

        # Deleting a custom role immediately revokes it from assigned members
        deleted = self.gov.delete_org_custom_role("CENTRAL_ADMIN", "horizon-univ", "horizon-univ", acr["role_id"])
        self.assertTrue(deleted["deleted"])
        self.assertEqual(deleted["revoked_from_members"], 1)

        # Permission change history recorded privately; ZERO events leaked to Master Owner audit log
        dash_final = self.gov.get_org_custom_roles_dashboard("CENTRAL_ADMIN", "horizon-univ", "horizon-univ")
        actions = [h["action"] for h in dash_final["permission_change_history"]]
        self.assertIn("CUSTOM_ROLE_CREATED", actions)
        self.assertIn("CUSTOM_ROLE_DUPLICATED", actions)
        self.assertIn("MEMBER_CUSTOM_ROLES_ASSIGNED", actions)
        self.assertIn("CUSTOM_ROLE_DELETED", actions)
        after_platform_audit_len = len(self.gov.get_master_owner_dashboard("MASTER_OWNER")["platform_audit_log"])
        self.assertEqual(before_platform_audit_len, after_platform_audit_len)

    def test_custom_roles_security_master_owner_blocked_and_no_escalation(self) -> None:
        # Master Owner & Master Admin stay blocked from an org's custom roles.
        for role in ("MASTER_OWNER", "MASTER_ADMIN", "FACILITY_MANAGER", "INSTRUCTOR", "STANDARD_USER"):
            with self.assertRaises(PermissionDeniedError):
                self.gov.get_org_custom_roles_dashboard(role, "horizon-univ", "horizon-univ")
            with self.assertRaises(PermissionDeniedError):
                self.gov.create_org_custom_role(role, "horizon-univ", "horizon-univ", "Blocked Role")
            with self.assertRaises(PermissionDeniedError):
                self.gov.assign_member_custom_roles(role, "horizon-univ", "horizon-univ", "mem-hz-02", ["crole-cr"])

        # Cross-organisation custom role access & cross-org role assignment blocked (HTTP 403)
        with self.assertRaises(PermissionDeniedError):
            self.gov.get_org_custom_roles_dashboard("CENTRAL_ADMIN", "horizon-univ", "apex-coaching")
        with self.assertRaises(PermissionDeniedError):
            self.gov.assign_member_custom_roles("CENTRAL_ADMIN", "horizon-univ", "horizon-univ", "mem-hz-02", ["crole-att"])

        # Platform/Master Owner escalation permissions strictly blocked
        for bad_perm in ("modify_master_owner", "manage_platform_admins", "cross_org_access"):
            with self.assertRaises(PermissionDeniedError):
                self.gov.create_org_custom_role(
                    "CENTRAL_ADMIN", "horizon-univ", "horizon-univ", "Escalation Test",
                    permissions={bad_perm: "ALLOW"},
                )

    def test_permission_inheritance_tri_state_8_level_conflict_resolution_and_backend_enforcement(self) -> None:
        # 1. Seeded parent -> child inheritance (crole-cr -> crole-jcr)
        jcr_prev = self.gov.preview_org_custom_role("CENTRAL_ADMIN", "horizon-univ", "horizon-univ", "crole-jcr")
        self.assertEqual(jcr_prev["parent_role_name"], "Class Representative (CR)")
        self.assertEqual({p["key"] for p in jcr_prev["inherited_permissions"]}, {"take_attendance", "add_material"})
        self.assertEqual({p["key"] for p in jcr_prev["explicit_deny_permissions"]}, {"book_rooms", "manage_people"})

        # 2. Cycle detection & cross-org parent role rejection
        with self.assertRaises(ValueError):
            self.gov.update_org_custom_role(
                "CENTRAL_ADMIN", "horizon-univ", "horizon-univ", "crole-cr", parent_role_id="crole-jcr"
            )
        with self.assertRaises(ValueError):
            self.gov.update_org_custom_role(
                "CENTRAL_ADMIN", "horizon-univ", "horizon-univ", "crole-cr", parent_role_id="crole-cr"
            )
        with self.assertRaises(PermissionDeniedError):
            self.gov.create_org_custom_role(
                "CENTRAL_ADMIN", "horizon-univ", "horizon-univ", "Cross Org Child", parent_role_id="crole-att"
            )

        # 3. Two roles that disagree, something forbidden for everybody, and something set for this person alone
        role_a = self.gov.create_org_custom_role(
            "CENTRAL_ADMIN", "horizon-univ", "horizon-univ", name="Exam Coordinator Plus",
            permissions={"move_classes": "ALLOW", "see_attendance": "ALLOW", "see_reports": "ALLOW"},
        )
        role_b = self.gov.create_org_custom_role(
            "CENTRAL_ADMIN", "horizon-univ", "horizon-univ", name="Restricted Class Helper", parent_role_id="crole-cr", permissions={"see_attendance": "DENY"},
        )
        self.gov.update_org_security_restrictions("CENTRAL_ADMIN", "horizon-univ", "horizon-univ", ["see_reports"])
        self.gov.assign_member_custom_roles(
            "CENTRAL_ADMIN", "horizon-univ", "horizon-univ", member_id="mem-hz-02", custom_role_ids=[role_a["role_id"], role_b["role_id"]],
            individual_permissions={"move_classes": "DENY", "student_lists": "ALLOW", "see_reports": "ALLOW"},
        )

        def rule(key: str) -> tuple:
            seen = self.gov.get_member_permission_evaluation("CENTRAL_ADMIN", "horizon-univ", "horizon-univ", "mem-hz-02")
            row = next(r for r in seen["effective"]["evaluation"] if r["key"] == key)
            return row["decision"], row["priority_level"], row["winning_rule"], row["has_conflict"]

        self.assertEqual(rule("see_reports"), ("DENY", 2, "ORG_SECURITY_RESTRICTION", True))
        self.assertEqual(rule("move_classes"), ("DENY", 3, "EXPLICIT_INDIVIDUAL_DENY", True))
        self.assertEqual(rule("see_attendance"), ("DENY", 4, "EXPLICIT_ROLE_DENY", True))
        self.assertEqual(rule("student_lists"), ("ALLOW", 5, "EXPLICIT_INDIVIDUAL_ALLOW", False))
        self.assertEqual(rule("take_attendance"), ("ALLOW", 7, "INHERITED_ALLOW", False))  # from the role above
        self.assertEqual(rule("manage_people"), ("DENY", 7, "INHERITED_DENY", False))
        self.assertEqual(rule("report_faults"), ("ALLOW", 8, "BASIC_ROLE", False))
        self.assertEqual(rule("manage_repairs"), ("DENY", 8, "BASIC_ROLE", False))

        # Switching off the role above ends at once what came from it.
        self.gov.set_org_custom_role_status("CENTRAL_ADMIN", "horizon-univ", "horizon-univ", "crole-cr", "INACTIVE")
        self.assertEqual(rule("take_attendance"), ("PART", 8, "BASIC_ROLE", False))

        # 5. Structured Permission Audit & History (Section 7F) — strictly org-private
        audit = self.gov.get_org_permission_audit("CENTRAL_ADMIN", "horizon-univ", "horizon-univ")
        self.assertTrue(audit["master_owner_blocked"])
        self.assertGreaterEqual(len(audit["audit_entries"]), 3)
        latest = audit["audit_entries"][0]
        for field in ("actor_role", "authorized_by", "target_name", "permissions_granted", "permissions_denied", "timestamp"):
            self.assertIn(field, latest)

        # Master Owner & Master Admin are strictly blocked from audit & security restrictions
        for m_role in ("MASTER_OWNER", "MASTER_ADMIN"):
            with self.assertRaises(PermissionDeniedError):
                self.gov.get_org_permission_audit(m_role, "horizon-univ", "horizon-univ")
            with self.assertRaises(PermissionDeniedError):
                self.gov.update_org_security_restrictions(m_role, "horizon-univ", "horizon-univ", [])


if __name__ == "__main__":
    unittest.main()

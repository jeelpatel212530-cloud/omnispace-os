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

    def test_non_master_owner_blocked_from_platform_admin_management(self) -> None:
        for role in ("MASTER_ADMIN", "PLATFORM_ADMIN", "ON_PREM_ADMIN", "CENTRAL_ADMIN", "FACILITY_MANAGER", "INSTRUCTOR"):
            with self.assertRaises(PermissionDeniedError):
                self.gov.get_master_owner_dashboard(role)
            with self.assertRaises(PermissionDeniedError):
                self.gov.add_platform_admin(role, "Unauthorized", "PLATFORM_ADMIN", "horizon-univ")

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
        self.assertEqual(owner_view["email"], "priya.nair@apexcoaching.in")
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
            with self.assertRaises(PermissionDeniedError):
                self.gov.appoint_service_provider(
                    role, "horizon-univ", "horizon-univ", "sp-master-owner", ["technical_support"]
                )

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

    def test_voluntary_service_provider_appointment_scoping_and_revocation(self) -> None:
        # Master Owner and Master Admin CANNOT self-appoint
        for role in ("MASTER_OWNER", "MASTER_ADMIN"):
            with self.assertRaises(PermissionDeniedError):
                self.gov.appoint_service_provider(
                    role, "horizon-univ", "horizon-univ", "sp-master-owner", ["technical_support"]
                )

        # Organisation Admin voluntarily appoints Master Owner with ONLY 'technical_support'
        grant = self.gov.appoint_service_provider(
            actor_role="CENTRAL_ADMIN",
            actor_tenant_id="horizon-univ",
            target_tenant_id="horizon-univ",
            provider_id="sp-master-owner",
            granted_permissions=["technical_support"],
        )
        self.assertEqual(grant["status"], "ACTIVE")

        # Master Owner can perform granted 'technical_support' action
        check_ok = self.gov.verify_service_provider_action(
            "MASTER_OWNER", "horizon-univ", "horizon-univ", "technical_support", "sp-master-owner"
        )
        self.assertEqual(check_ok["access_mode"], "VOLUNTARY_SERVICE_PROVIDER")

        # Master Owner is STILL blocked from ungranted 'view_org_members' permission
        with self.assertRaises(PermissionDeniedError):
            self.gov.verify_service_provider_action(
                "MASTER_OWNER", "horizon-univ", "horizon-univ", "view_org_members", "sp-master-owner"
            )

        # Workspace projection for Master Owner redacts members since view_org_members was not granted
        scoped_ws = self.gov.get_org_workspace("MASTER_OWNER", "horizon-univ", "horizon-univ", "sp-master-owner")
        self.assertTrue(scoped_ws["members_redacted"])
        self.assertEqual(scoped_ws["members"], [])

        # Affiliated ON_PREM_ADMIN can also voluntarily appoint a MASTER_ADMIN team member (sp-team-infra)
        team_grant = self.gov.appoint_service_provider(
            actor_role="ON_PREM_ADMIN",
            actor_tenant_id="apex-coaching",
            target_tenant_id="apex-coaching",
            provider_id="sp-team-infra",
            granted_permissions=["deployment_config"],
        )
        self.assertEqual(team_grant["provider_id"], "sp-team-infra")
        team_ws = self.gov.get_org_workspace("MASTER_ADMIN", "apex-coaching", "apex-coaching", "sp-team-infra")
        self.assertEqual(team_ws["access_mode"], "VOLUNTARY_SERVICE_PROVIDER")
        self.assertTrue(team_ws["members_redacted"])

        # Revoke both -> Master Owner & Master Admin immediately blocked again
        rev1 = self.gov.revoke_service_provider("CENTRAL_ADMIN", "horizon-univ", "horizon-univ")
        self.assertTrue(rev1["revoked"])
        with self.assertRaises(PermissionDeniedError):
            self.gov.get_org_workspace("MASTER_OWNER", "horizon-univ", "horizon-univ", "sp-master-owner")

        rev2 = self.gov.revoke_service_provider("ON_PREM_ADMIN", "apex-coaching", "apex-coaching")
        self.assertTrue(rev2["revoked"])
        with self.assertRaises(PermissionDeniedError):
            self.gov.get_org_workspace("MASTER_ADMIN", "apex-coaching", "apex-coaching", "sp-team-infra")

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


if __name__ == "__main__":
    unittest.main()

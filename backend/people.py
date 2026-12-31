"""
One list of people per institution.

An institution's admin sees and edits its member list (kept by the governance engine). What a
person can open depends on their sign-in account (kept by the persistence layer). This module
keeps the two in step, so a changed role or a removal applies at the person's next request.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from backend import audit_trail
from backend.branches import family, related
from backend.auth import MASTER_ROLES, ORG_ASSIGNABLE_ROLES, AuthManager
from backend.database import DatabaseUnavailableError
from backend.governance import GovernanceEngine


class People:
    def __init__(self, governance: GovernanceEngine, auth: AuthManager, persistence: Any) -> None:
        self.governance = governance
        self.auth = auth
        self.persistence = persistence
        auth.invitation_lookup = governance.find_invitation
        auth.removed_lookup = governance.was_removed
        auth.member_joined = self._joined
        auth.master_admin_status = governance.master_admin_status

    def _account(self, tenant_id: str, email: str) -> Optional[Dict[str, Any]]:
        """This institution's account for that email, or None. Platform accounts are never touched here."""
        user = self.persistence.get_user(email)
        return user if user and user["tenant_id"] == tenant_id and user["role"] in ORG_ASSIGNABLE_ROLES else None

    def _joined(self, user: Dict[str, Any]) -> None:
        if user["role"] in ORG_ASSIGNABLE_ROLES:
            self.governance.record_member(user["tenant_id"], user["email"], user["name"], user["role"])

    def sign_in(self, profile: Dict[str, Any], store: Any) -> Dict[str, Any]:
        """
        Let in someone Google has confirmed. This holds the turn of their institution from before their
        account is read, so a removal or a new role at the same moment is never overwritten by it.
        """
        for _ in range(3):
            home = self.auth.home_of(profile["email"])
            with self.persistence.change(store, home):
                if self.auth.home_of(profile["email"]) == home:
                    user = self.auth.upsert_login_user(profile)
                    store.emit_event(user["tenant_id"], "USER_SSO_LOGIN", {"role": user["role"], "provider": user["provider"]})
                    store.audit_trail.insert(0, audit_trail.line(user["tenant_id"], user["email"], user["role"], "SIGN IN", {"with": user["provider"]}, "done"))
                    return user
        raise DatabaseUnavailableError("Your account is being changed. Please try again in a moment.")

    def check_free(self, email: str, tenant_id: str = "") -> None:
        """One address belongs to one organisation: refuse it for `tenant_id` (or the platform team) if it is used elsewhere. In several branches of one it may be."""
        email = email.strip().lower()
        if "@" not in email.strip("@"):
            raise ValueError("Give a valid email address.")
        user, invitation = self.persistence.get_user(email), self.governance.find_invitation(email)
        places = {"platform" if user["role"] in MASTER_ROLES else user["tenant_id"]} if user else set()
        if invitation:
            places.add(invitation["tenant_id"])
        if email == self.auth.master_owner_email or self.governance.master_admin_status(email):
            places.add("platform")
        orgs = self.governance.store.peek("organizations")
        if any(place != tenant_id and not related(orgs, place, tenant_id) for place in places):
            raise ValueError("This address is already used in another institution or by the platform team. Please use a different one.")

    def with_joined(self, tenant_id: str, members: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Mark who has signed in at least once."""
        orgs = self.governance.store.peek("organizations")
        accounts = {u["email"].lower() for branch in family(orgs, tenant_id) for u in self.persistence.list_users(tenant_id=branch)}
        return [{**m, "joined": m["email"].lower() in accounts} for m in members]

    def check_an_admin_remains(self, tenant_id: str, email: str) -> None:
        """Refuse a change that would leave the institution with nobody who can manage it."""
        email = email.strip().lower()
        if self.governance.store.peek("organizations").get(tenant_id, {}).get("group"):
            return  # the admins of the main branch look after it
        accounts = [u for u in self.persistence.list_users(tenant_id=tenant_id) if u["role"] in ORG_ASSIGNABLE_ROLES]
        # Someone who was invited but never signed in cannot manage anything yet.
        people = accounts or [m for m in self.governance.members(tenant_id) if m.get("status") == "ACTIVE"]
        admins = {p["email"].lower() for p in people if p["role"] == "CENTRAL_ADMIN"}
        if admins == {email}:
            raise ValueError("This is the only admin. Make someone else an admin first.")

    def role_changed(self, tenant_id: str, email: str, role: str) -> None:
        """The member list changed: apply it to the account."""
        user = self._account(tenant_id, email)
        if user and user["role"] != role:
            self.auth.update_user_role(email, role)

    def removed(self, tenant_id: str, email: str) -> None:
        if self._account(tenant_id, email):
            self.persistence.delete_user(email)

    def master_admin_ended(self, email: str) -> None:
        """Suspended or removed by the owner: their account goes, and with it every session."""
        user = self.persistence.get_user(email)
        if user and user["role"] == "MASTER_ADMIN":
            self.persistence.delete_user(email)

    def account_changed(self, user: Dict[str, Any]) -> None:
        """The account changed: apply it to the member list."""
        self._joined(user)

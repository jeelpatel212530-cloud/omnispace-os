"""
One list of people per institution.

An institution's admin sees and edits its member list (kept by the governance engine). What a
person can open depends on their sign-in account (kept by the persistence layer). This module
keeps the two in step, so a changed role or a removal applies at the person's next request.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from backend.auth import ORG_ASSIGNABLE_ROLES, AuthManager
from backend.governance import GovernanceEngine


class People:
    def __init__(self, governance: GovernanceEngine, auth: AuthManager, persistence: Any) -> None:
        self.governance = governance
        self.auth = auth
        self.persistence = persistence
        auth.invitation_lookup = governance.find_invitation
        auth.removed_lookup = governance.was_removed
        auth.member_joined = self._joined

    def _account(self, tenant_id: str, email: str) -> Optional[Dict[str, Any]]:
        """This institution's account for that email, or None. Platform accounts are never touched here."""
        user = self.persistence.get_user(email)
        return user if user and user["tenant_id"] == tenant_id and user["role"] in ORG_ASSIGNABLE_ROLES else None

    def _joined(self, user: Dict[str, Any]) -> None:
        if user["role"] in ORG_ASSIGNABLE_ROLES:
            self.governance.record_member(user["tenant_id"], user["email"], user["name"], user["role"])

    def with_joined(self, tenant_id: str, members: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Mark who has signed in at least once."""
        accounts = {u["email"].lower() for u in self.persistence.list_users(tenant_id=tenant_id)}
        return [{**m, "joined": m["email"].lower() in accounts} for m in members]

    def check_an_admin_remains(self, tenant_id: str, email: str) -> None:
        """Refuse a change that would leave the institution with nobody who can manage it."""
        email = email.strip().lower()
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

    def account_changed(self, user: Dict[str, Any]) -> None:
        """The account changed: apply it to the member list."""
        self._joined(user)

"""
Who is in charge of whom, and of which extra role (Jeel, 29 December 2026): whoever adds somebody or makes a role is in charge of
them, and nobody can give, make, change or keep more rights than they have themselves.

`in_charge` is the address of that person, or None for the admins of the institution. Three things keep the rule:
- What somebody hands on is compared with what they may do now (check_role, check_person).
- A right in a role counts only as long as the person in charge of the role has it too (counts). Nothing has to be cleaned up for
  that: what they lose is gone for everybody below them with the next request.
- If somebody leaves, their people and roles go to the person above them (leaves), and a role takes only the rights along that still
  counted. If the admin gives somebody more than the person in charge has, they move up as well (settle).

A right that a basic role has only in part (a teacher takes attendance for their own classes) cannot be handed on: a role gives all of it.
It counts as more than nothing, though: a facility manager, who takes no attendance at all, cannot make anybody a teacher.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, FrozenSet, List, Mapping, Optional

from backend import extra_rights
from backend.core import PermissionDeniedError

if TYPE_CHECKING:
    from backend.governance import GovernanceEngine

RANK = {extra_rights.MEMBER: 0, extra_rights.TEACHER: 1, extra_rights.MANAGER: 2}  # an admin is above all of them
Email = Optional[str]


class InCharge:
    def __init__(self, engine: "GovernanceEngine") -> None:
        self.engine = engine

    # ---- what there is ----
    def person(self, tenant_id: str, email: Email) -> Optional[Dict[str, Any]]:
        return next((m for m in self.engine.members(tenant_id) if m["email"].lower() == email.lower()), None) if email else None

    def name(self, tenant_id: str, email: Email) -> str:
        found = self.person(tenant_id, email)
        return found["display_name"] if found else ""

    def above(self, tenant_id: str, email: Email) -> List[str]:
        """Everybody in charge of this person, the nearest first. The admins come after them and are not named."""
        found: List[str] = []
        boss = (self.person(tenant_id, email) or {}).get("in_charge")
        while boss and boss not in found and boss != email:
            found.append(boss)
            boss = (self.person(tenant_id, boss) or {}).get("in_charge")
        return found

    def is_under(self, tenant_id: str, email: Email, boss: str) -> bool:
        return boss in self.above(tenant_id, email)

    def sees_role(self, tenant_id: str, boss: Email, role: Mapping[str, Any]) -> bool:
        owner = role.get("in_charge")
        return boss is None or owner == boss or bool(owner) and self.is_under(tenant_id, owner, boss)

    # ---- what they may hand on ----
    def holds(self, tenant_id: str, email: Email, key: str, seen: FrozenSet[str] = frozenset()) -> bool:
        """Whether somebody has all of this right now. The admins have every right."""
        if email is None:
            return True
        who = self.person(tenant_id, email)
        if who is None or str(who.get("status", "ACTIVE")).upper() != "ACTIVE" or email in seen:
            return False
        if who["role"] not in extra_rights.BASIC_ROLES:
            return True
        allowed = self.engine._decide(tenant_id, who, key, self.engine._forbidden_for_all(tenant_id), seen | {email})[0]
        return extra_rights.BY_KEY[key].basic.get(who["role"]) == "YES" if allowed is None else allowed

    def _share(self, tenant_id: str, who: Mapping[str, Any], key: str, for_all: List[str]) -> int:
        """How much of a right this person has: all of it (2), a part (1) or nothing (0)."""
        allowed = self.engine._decide(tenant_id, dict(who), key, for_all)[0]
        return {"YES": 2, "PART": 1}.get(extra_rights.BY_KEY[key].basic.get(who["role"], ""), 0) if allowed is None else 2 * allowed

    def counts(self, tenant_id: str, role: Mapping[str, Any], key: str, seen: FrozenSet[str]) -> bool:
        return self.holds(tenant_id, role.get("in_charge"), key, seen)

    def missing(self, tenant_id: str, boss: Email, who: Mapping[str, Any]) -> List[str]:
        """What this person may do and the one in charge may not, in words. Empty: they can be in charge of them."""
        if boss is None:
            return []
        chief = self.person(tenant_id, boss)
        if chief is None:
            return ["everything"]
        if chief["role"] not in RANK:
            return []
        if RANK.get(who["role"], 9) > RANK[chief["role"]]:
            return [f"being a {extra_rights.ROLE_NAMES.get(who['role'], 'admin')}"]
        for_all = self.engine._forbidden_for_all(tenant_id)
        active = str(chief.get("status", "ACTIVE")).upper() == "ACTIVE"
        theirs = {r.key: self._share(tenant_id, who, r.key, for_all) for r in extra_rights.RIGHTS}
        return [f"{r.label}{' (a part of it)' if theirs[r.key] == 1 else ''}" for r in extra_rights.RIGHTS if theirs[r.key] > (self._share(tenant_id, chief, r.key, for_all) if active else 0)]

    def check_role(self, tenant_id: str, boss: Email, permissions: Mapping[str, str]) -> None:
        """Refuses rights that the person in charge of a role has not got."""
        too_much = [r.label for r in extra_rights.RIGHTS if permissions.get(r.key) == "ALLOW" and not self.holds(tenant_id, boss, r.key)]
        if too_much:
            raise PermissionDeniedError(f"This is more than {self.name(tenant_id, boss) or 'the person in charge'} may do, so it cannot be in a role of theirs: {', '.join(too_much)}.")

    def check_person(self, tenant_id: str, boss: Email, who: Mapping[str, Any]) -> None:
        """Refuses to let somebody add, change or be in charge of a person who may do more than they."""
        too_much = self.missing(tenant_id, boss, who)
        if too_much:
            raise PermissionDeniedError(f"This is more than {self.name(tenant_id, boss) or 'the person in charge'} may do: {', '.join(too_much)}.")

    # ---- what follows from a change ----
    def _next_up(self, tenant_id: str, boss: Email, who: Mapping[str, Any]) -> Email:
        """The nearest person above who may do everything that this one may, otherwise the admins."""
        return next((b for b in self.above(tenant_id, boss) if not self.missing(tenant_id, b, who)), None)

    def settle(self, tenant_id: str) -> None:
        """After rights have changed: whoever may do more now than the person in charge of them goes one up. No right is taken away here."""
        for member in self.engine.members(tenant_id):
            boss = member.get("in_charge")
            if boss and self.missing(tenant_id, boss, member):
                member["in_charge"] = self._next_up(tenant_id, boss, member)

    def leaves(self, tenant_id: str, email: str) -> None:
        """Before somebody is taken off the list: their people and roles go one up, with nothing that did not count any more."""
        roles = self.engine._ensure_state()["org_custom_roles"].get(tenant_id, {}).values()
        for role in roles:
            if role.get("in_charge") == email:
                role["permissions"] = {k: "INHERIT" if v == "ALLOW" and not self.holds(tenant_id, email, k) else v for k, v in role["permissions"].items()}
                left = [k for k, v in role["permissions"].items() if v == "ALLOW"]
                role["in_charge"] = next((b for b in self.above(tenant_id, email) if all(self.holds(tenant_id, b, k) for k in left)), None)
        for member in self.engine.members(tenant_id):
            if member.get("in_charge") == email:
                member["in_charge"] = self._next_up(tenant_id, email, member)

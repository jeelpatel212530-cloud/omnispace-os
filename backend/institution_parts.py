"""
What one institution has of OmniSpace: which parts, how much of it, and how it looks.

Two people decide about a part. The platform owner says what belongs to the institution's plan, the institution's
admin switches parts off that they do not want. A part is there when both agree. Switching off deletes nothing.

The checks are in one place each, so that a new route or a new way to add rooms cannot forget them:
  a part     backend/deps.py, where every request is checked (_authorize and require_access)
  a limit    check_limits(), just before the changes of a request are saved, whatever way they came about

When a plan has ended, the admin is told. Nothing is switched off by that: a campus must not stand still because of an invoice.
"""

from __future__ import annotations

import base64
import binascii
import copy
import re
from datetime import date
from typing import Any, Callable, Collection, Dict, Iterable, List, NamedTuple, Optional, Tuple

from backend.branches import family, head_of
from backend.core import OmniSpaceStore, PermissionDeniedError, iso_now
from backend.layout import ON_DEMAND


class Part(NamedTuple):
    key: str
    label: str
    paths: Tuple[str, ...]
    tab: str = ""


PARTS = (
    Part("exams", "Exams", ("/api/v1/exams/",), "tab-exams"),
    Part("allocation", "Rooms for classes", ("/api/v1/room-plans/",), "tab-allocation"),
    Part("building_plans", "Plan a building", ("/api/v1/building-plans/",), "tab-building-plans"),
    Part("architect", "From an architect", ("/api/v1/architect/",), "tab-architect"),
    Part("attendance", "Attendance", ("/api/v1/attendance/",), "tab-attendance"),
    Part("foresight", "Look ahead", ("/api/v1/foresight/",), "tab-foresight"),
    Part("tasks", "Tasks and approvals", ("/api/v1/tasks/",), "tab-tasks"),
    Part("agent", "Operations agent", ("/api/v1/agent/",), "tab-agent"),
    Part("assistant", "Assistant, typed and by voice", ("/api/v1/copilot/", "/api/v1/voice/")),
    Part("documents", "Documents the assistant answers from", ("/api/v1/knowledge/",)),
    Part("visitors", "Visitors", ("/api/v1/gatepasses/", "/api/v1/auth/guest-tokens")),
)
BY_KEY = {p.key: p for p in PARTS}

LIMITS = {"branches": "Branches", "buildings": "Buildings", "rooms": "Rooms", "people": "People", "documents": "Documents", "ai_calls_per_day": "Questions a day to AI services outside"}
MOST = 1_000_000
WATCHED = {"buildings": "buildings", "rooms": "spaces", "people": "governance_state", "documents": "knowledge_documents"}  # the collection each limit is counted in

LOGO_BYTES = 60_000
PICTURES = {"image/png": b"\x89PNG\r\n\x1a\n", "image/jpeg": b"\xff\xd8\xff", "image/webp": b"RIFF"}  # no SVG: it can hold a program


class LimitReached(RuntimeError):
    """The plan of this institution does not allow more of something."""


# ------------------------------------------------------------------
# Parts
# ------------------------------------------------------------------
def why_off(org: Dict[str, Any], key: str) -> str:
    """'' when the part is there."""
    included = (org.get("plan") or {}).get("parts")
    if included is not None and key not in included:
        return f"'{BY_KEY[key].label}' is not part of this institution's plan. Ask the people who run OmniSpace for you."
    if key in org.get("parts_off", ()):
        return f"'{BY_KEY[key].label}' is switched off for this institution. Its admin can switch it on under Records and settings."
    return ""


def is_on(store: OmniSpaceStore, tenant_id: str, key: str) -> bool:
    return not why_off(store.organizations.get(tenant_id, {}), key)


def part_of(path: str) -> Optional[str]:
    return next((p.key for p in PARTS if path.startswith(p.paths)), None)


def check_path(store: OmniSpaceStore, tenant_id: str, path: str) -> None:
    key = part_of(path)
    if key and (why := why_off(store.organizations.get(tenant_id, {}), key)):
        raise PermissionDeniedError(why)


def waits_for(store: OmniSpaceStore, tenant_id: str, routes: Iterable[str]) -> str:
    """Why a right does nothing at the moment: everything that it is about is switched off. '' when it counts."""
    org, keys = store.organizations.get(tenant_id, {}), {part_of(route.partition(" ")[2]) for route in routes}
    if None in keys or not keys:
        return ""
    reasons = [why_off(org, str(key)) for key in sorted(map(str, keys))]
    if all(reasons):
        return reasons[0]
    if keys == {"attendance"} and not store.attendance_settings.get(tenant_id, {}).get("students"):
        return "Attendance of students is switched off. The admin can switch it on under Attendance."
    return ""


def off(org: Dict[str, Any]) -> List[str]:
    """For the screens: which parts are not there."""
    return [p.key for p in PARTS if why_off(org, p.key)]


def closed_tabs(org: Dict[str, Any]) -> List[str]:
    return [BY_KEY[key].tab for key in off(org) if BY_KEY[key].tab]


def _known(keys: Iterable[str]) -> List[str]:
    keys = set(keys)
    if keys - BY_KEY.keys():
        raise ValueError(f"There is no part called '{sorted(keys - BY_KEY.keys())[0]}'.")
    return [p.key for p in PARTS if p.key in keys]


def switch(org: Dict[str, Any], parts_off: Iterable[str]) -> None:
    org["parts_off"] = _known(parts_off)


# ------------------------------------------------------------------
# The plan, set by the platform owner
# ------------------------------------------------------------------
def set_plan(organizations: Any, tenant_id: str, name: str, until: str, parts: Optional[Iterable[str]], limits: Dict[str, Optional[int]]) -> Dict[str, Any]:
    """The plan of an organisation, for all its branches."""
    if until:
        date.fromisoformat(until)  # a ValueError is shown as it is
    for key, most in limits.items():
        if key not in LIMITS:
            raise ValueError(f"There is no limit called '{key}'.")
        if most is not None and not 0 <= most <= MOST:
            raise ValueError(f"A limit is a number from 0 to {MOST:,}, or empty for no limit.")
    agreed = {"name": name.strip(), "until": until, "parts": None if parts is None else _known(parts),
              "limits": {k: v for k, v in limits.items() if v is not None}, "changed_at": iso_now()}
    for branch in family(organizations, tenant_id):
        organizations[branch]["plan"] = copy.deepcopy(agreed)
    return plan(organizations[tenant_id])


def plan(org: Dict[str, Any]) -> Dict[str, Any]:
    """What was agreed. Not how much of it is used: that is the institution's own business."""
    p = org.get("plan") or {}
    return {
        "name": p.get("name", ""), "until": p.get("until", ""), "ended": bool(p.get("until")) and p["until"] < iso_now()[:10],
        "parts": [{"key": x.key, "label": x.label, "included": p.get("parts") is None or x.key in p["parts"]} for x in PARTS],
        "limits": [{"key": k, "label": label, "most": p.get("limits", {}).get(k)} for k, label in LIMITS.items()],
    }


def _count(what: str, data: Any, tenants: Collection[str]) -> int:
    """A plan is for the whole organisation, so all its branches are counted together (backend/branches.py)."""
    if what == "people":
        return sum(len(data.get("org_members", {}).get(t, ())) for t in tenants)
    return sum(1 for r in data.values() if r["tenant_id"] in tenants and r.get("status") not in ("DELETED", "ARCHIVED"))


def overview(store: OmniSpaceStore, tenant_id: str) -> Dict[str, Any]:
    """For the institution's own admin: the plan with what is used of it, and what is switched off."""
    org = store._assert_tenant(tenant_id)
    shown = plan(org)
    tenants = family(store.organizations, tenant_id)
    for limit in shown["limits"]:
        limit["used"] = len(tenants) if limit["key"] == "branches" else sum(store.count(WATCHED[limit["key"]], t) for t in tenants) if WATCHED.get(limit["key"]) in ON_DEMAND else _count(limit["key"], getattr(store, WATCHED[limit["key"]]), tenants) if limit["key"] in WATCHED else None
    for part in shown["parts"]:
        part["on"] = is_on(store, tenant_id, part["key"])
    return shown


def check_limits(changed: Dict[str, Iterable[str]], before: Any, after: Any, count: Callable[[str, str], int] = lambda _name, _tenant: 0) -> None:
    """
    Called with what a request changed (institution -> names of collections), before it is saved. More than the plan
    allows can stay, be changed and be deleted, but not grow. `count` says how much a branch has that is not in memory now.
    """
    for tenant_id, collections in changed.items():
        limits = ((after["organizations"].get(tenant_id) or {}).get("plan") or {}).get("limits") or {}
        for what, most in limits.items():
            where = WATCHED.get(what)
            if where is None or where not in collections:
                continue
            tenants = family(after["organizations"], tenant_id)
            elsewhere = sum(count(where, t) for t in tenants if t in getattr(after, "resting", ())) if where in ON_DEMAND else 0
            now, was = (_count(what, data[where], tenants) + elsewhere for data in (after, before))
            if now > most and now > was:
                raise LimitReached(f"{LIMITS[what]}: your plan allows {most:,}, and this would make {now:,}. Nothing was saved. Ask the people who run OmniSpace for you for more.")


def ai_calls(org: Dict[str, Any], wanted: int) -> int:
    most = ((org.get("plan") or {}).get("limits") or {}).get("ai_calls_per_day")
    return wanted if most is None else min(wanted, most)


# ------------------------------------------------------------------
# How it looks
# ------------------------------------------------------------------
def _light(colour: str) -> float:
    """Relative luminance as WCAG defines it."""
    parts = [int(colour[n:n + 2], 16) / 255 for n in (1, 3, 5)]
    r, g, b = (p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4 for p in parts)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def check_colour(colour: str) -> str:
    colour = colour.strip().lower()
    if colour and not re.fullmatch(r"#[0-9a-f]{6}", colour):
        raise ValueError("Write the colour like #2563eb.")
    if colour and 1.05 / (_light(colour) + 0.05) < 4.5:
        raise ValueError("White writing on this colour is hard to read. Choose a darker one.")
    return colour


def check_logo(logo: str) -> str:
    if not logo:
        return ""
    found = re.fullmatch(r"data:(image/(?:png|jpeg|webp));base64,([A-Za-z0-9+/=]+)", logo)
    if not found:
        raise ValueError("The logo must be a PNG, JPEG or WebP picture.")
    try:
        data = base64.b64decode(found[2], validate=True)
    except binascii.Error as exc:
        raise ValueError("The logo could not be read.") from exc
    if len(data) > LOGO_BYTES:
        raise ValueError(f"The logo is too large. {LOGO_BYTES // 1000} KB is the most, so make it smaller first.")
    if not data.startswith(PICTURES[found[1]]) or (found[1] == "image/webp" and data[8:12] != b"WEBP"):
        raise ValueError("This file is not the picture it says it is.")
    return logo


def set_look(store: OmniSpaceStore, tenant_id: str, colour: str, logo: Optional[str]) -> Dict[str, Any]:
    """`logo` None leaves it as it is, '' takes it away."""
    kept = store.looks.get(tenant_id, {}).get("logo", "")
    store.looks[tenant_id] = {"colour": check_colour(colour), "logo": kept if logo is None else check_logo(logo)}
    return look(store, tenant_id)


def look(store: OmniSpaceStore, tenant_id: str) -> Dict[str, Any]:
    """A branch without a look of its own has the one of its organisation."""
    store._assert_tenant(tenant_id)
    own = {k: v for k, v in store.looks.get(tenant_id, {}).items() if v}
    return {"colour": "", "logo": "", **store.looks.get(head_of(store.organizations, tenant_id), {}), **own}

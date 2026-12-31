"""
Branches: one organisation with places in several cities or countries (Jeel, 30 December 2026).

A branch is an institution of its own that knows its organisation (org["group"] is the id of the main branch). So everything that is
kept per institution is kept per branch, without any other part of the program knowing about branches: the clock, days without classes,
room numbers, people, roles, attendance, the encryption key, the computers that do the heavy work, and the wall between institutions in
the database. An organisation with one campus is what it always was, and sees nothing of this.

The main branch is the first campus. Its admins are the admins of the whole organisation. Who may do something elsewhere is decided
in standing(), and nowhere else; backend/deps.py asks it for every request that is about another branch than the person's own:
  an admin of the main branch     is admin in every branch
  somebody on the list of people  has the role that the list of that branch says; one person can be on several lists
  everybody else                  looks around, if that branch wants visitors: rooms, buildings and the way there. Never more
The admin of another branch is somebody of the last kind everywhere else.
"""

from __future__ import annotations

import json
import re
import uuid
from collections import Counter
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, NamedTuple, Optional
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from backend.core import (
    OPEN_TICKET_STATES,
    ConflictError,
    OmniSpaceStore,
    PermissionDeniedError,
    TenantIsolationError,
    campus_timezone,
    campus_timezone_name,
    iso_now,
    parse_iso,
    utc_now,
)
from backend.days_off import names_on, rests, settle, works_anyway

ADMIN, VISITOR = "CENTRAL_ADMIN", "STANDARD_USER"
MOST = 500  # branches of one organisation
OPEN, CLOSED = "OPEN", "CLOSED"
WEEK = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")

# What a visitor from another branch may open. Everything else is for the people of the branch.
VISITORS_READ = re.compile(
    r"^/api/v1/(state$|stream(/|$)|branches/|buildings/[^/]+/(wayfinding|model)$|way$|spaces/[^/]+/navigation$|scheduler/(free-rooms|classes)$"
    r"|campus/[^/]+/(overview|place-kinds)$|spatial/[^/]+/scene-3d$|institution/[^/]+/look$|animations/[^/]+(/own/[^/]+)?$|year/[^/]+$|interiors/[^/]+/(buildings|files)/[^/]+$|org/[^/]+/vertical-profile$|voice/[^/]+/config$)")
VISITORS_ASK = "/api/v1/copilot/chat"  # questions only, see copilot_chat()


class Standing(NamedTuple):
    role: str
    visiting: bool = False


@lru_cache(maxsize=1)
def world() -> Dict[str, Dict[str, Any]]:
    """Countries with their time zones, from the file that the page uses too (scripts/make_world.py)."""
    text = (Path(__file__).resolve().parent.parent / "frontend" / "world.json").read_text(encoding="utf-8")
    return dict(json.loads(text)["countries"])


@lru_cache(maxsize=1)
def _places_of_zones() -> Dict[str, List[float]]:
    return {zone: place for c in world().values() for zone, place in c["zones"].items()}


# ------------------------------------------------------------------
# What belongs together
# ------------------------------------------------------------------
def head_of(organizations: Any, tenant_id: str) -> str:
    """The main branch of the organisation that this one belongs to. Itself, if it is the main branch or the only one."""
    head = (organizations.get(tenant_id) or {}).get("group") or tenant_id
    return head if head in organizations else tenant_id  # its organisation is not on this server: a branch that moved to a server of its own


def family(organizations: Any, tenant_id: str) -> List[str]:
    """All branches of the organisation, the main one first."""
    head = head_of(organizations, tenant_id)
    return [head, *(t for t, org in organizations.items() if t != head and org.get("group") == head)]


def related(organizations: Any, one: str, other: str) -> bool:
    return one in organizations and other in organizations and head_of(organizations, one) == head_of(organizations, other)


def about(org: Dict[str, Any]) -> Dict[str, Any]:
    return dict(org.get("branch") or {})


def short_name(org: Dict[str, Any]) -> str:
    return str(about(org).get("name") or org.get("name") or org.get("tenant_id"))


def is_closed(org: Dict[str, Any]) -> bool:
    return about(org).get("status") == CLOSED


def rest_days(org: Dict[str, Any]) -> List[int]:
    """The days of the week without classes, Monday is 0. Sunday, until an admin says something else."""
    return list(org.get("rest_days", (6,)))


# ------------------------------------------------------------------
# Who may do what where
# ------------------------------------------------------------------
class Branches:
    def __init__(self, store: OmniSpaceStore, members: Callable[[str], List[Dict[str, Any]]]) -> None:
        self.store = store
        self.members = members
        self.computers_there: Callable[[str], int] = lambda _tenant: 0
        self.inside_goes_along: Callable[[str, str, str], None] = lambda _building, _start, _goal: None  # backend/interiors.py

    def standing(self, home: str, role: str, email: str, branch: str) -> Optional[Standing]:
        """What somebody of `home` with this role is in another branch of the same organisation. None: nothing, they stay outside."""
        orgs = self.store.peek("organizations")
        if home == branch or not related(orgs, home, branch):
            return None
        if role == ADMIN and home == head_of(orgs, home):
            return Standing(ADMIN)
        if is_closed(orgs[branch]) or about(orgs[branch]).get("server"):
            return None
        email = email.strip().lower()
        member = next((m for m in self.members(branch) if m["email"].lower() == email), None)
        if member:
            return Standing(member["role"]) if str(member.get("status", "ACTIVE")).upper() == "ACTIVE" else None
        return Standing(VISITOR, visiting=True) if about(orgs[branch]).get("visitors", True) else None

    def whose_computers(self, tenant_id: str) -> List[str]:
        """Heavy work of a branch goes to its own computers, or else to those of the main branch, if its admin lends them."""
        orgs = self.store.peek("organizations")
        head = head_of(orgs, tenant_id)
        return [tenant_id] if head == tenant_id or not about(orgs[head]).get("lends_computers", True) else [tenant_id, head]

    def family_of(self, tenant_id: str) -> List[str]:
        return family(self.store.peek("organizations"), tenant_id)

    def for_the_page(self, tenant_id: str, session: Optional[Dict[str, Any]], role: str) -> Dict[str, Any]:
        """What every screen has to know: which branch this is, and what the person is in it. Hardly anything where there is only one."""
        orgs = self.store.peek("organizations")
        head = head_of(orgs, tenant_id)
        if head == tenant_id and len(family(orgs, tenant_id)) == 1:
            return {"several": False, "country": about(orgs[tenant_id]).get("country", "")}
        away = bool(session and session.get("home_tenant_id") not in (None, tenant_id))
        return {
            "several": True, "name": short_name(orgs[tenant_id]), "organisation": orgs[head]["name"], "is_main": head == tenant_id, "country": about(orgs[tenant_id]).get("country", ""),
            "away": away, "visiting": bool(session and session.get("visiting")), "my_role": role, "closed": is_closed(orgs[tenant_id]),
        }

    # ------------------------------------------------------------------
    # The page with all branches
    # ------------------------------------------------------------------
    def overview(self, tenant_id: str, home: str, role: str, email: str) -> Dict[str, Any]:
        """`home` and `role`: where the person belongs, and what they are there."""
        orgs = self.store.organizations
        self.store._assert_tenant(tenant_id)
        head, now = head_of(orgs, tenant_id), utc_now()
        chief = role == ADMIN and home == head
        cards, counted = [], self._count()
        for t in family(orgs, tenant_id):
            org = orgs[t]
            if is_closed(org) and not chief:
                continue
            mine = Standing(role) if t == home else self.standing(home, role, email, t)
            cards.append(self._card(t, org, now, mine, t == home, counted, runs_it=bool(mine and mine.role == ADMIN and not mine.visiting)))
        cards[1:] = sorted(cards[1:], key=lambda c: (c["closed"], c["country_name"], c["name"].lower()))
        most = self.most(head)
        return {
            "organisation": orgs[head]["name"], "main": head, "branches": cards, "may_add": chief and (most is None or len(cards) < most), "most": most, "may_manage": chief,
        }

    def _card(self, tenant_id: str, org: Dict[str, Any], now: datetime, mine: Optional[Standing], is_home: bool, counted: Dict[str, Any], runs_it: bool) -> Dict[str, Any]:
        said, zone_name = about(org), campus_timezone_name(org)
        there, elsewhere = now.astimezone(campus_timezone(org)), str(said.get("server") or "")
        place = [said.get("latitude"), said.get("longitude")]
        guessed = None in place
        sizes = self.sizes(tenant_id, counted)
        minutes = int((there.utcoffset() or timedelta()).total_seconds() // 60)
        today = there.date()
        off = names_on(org, today, weekly=False)
        resting = not works_anyway(org, today) and (rests(org, today) or today.weekday() in rest_days(org))
        return {
            "tenant_id": tenant_id, "name": short_name(org), "is_main": not org.get("group"), "is_home": is_home, "closed": is_closed(org),
            "country": said.get("country", ""), "country_name": world().get(said.get("country", ""), {}).get("name", ""), "city": said.get("city", ""), "address": said.get("address", ""),
            "latitude": said.get("latitude"), "longitude": said.get("longitude"), "on_map": _places_of_zones().get(zone_name) if guessed else place, "place_is_guessed": guessed,
            "timezone": zone_name, "local_time": there.strftime("%Y-%m-%dT%H:%M"), "utc_offset": minutes, "rest_days": rest_days(org),
            "no_classes_today": ", ".join(off) or (WEEK[there.weekday()] if resting else ""),
            "server": elsewhere, "visitors": bool(said.get("visitors", True)),
            "my_role": "" if mine is None else "VISITOR" if mine.visiting else mine.role, "may_open": mine is not None and not elsewhere,
            "buildings": sizes["buildings"], "rooms": sizes["rooms"], "departments": sizes["departments"],
            **({"people": sizes["people"], "computers": self.computers_there(tenant_id)} if runs_it else {}),
        }

    def _count(self) -> Dict[str, Any]:
        """Buildings and departments of everybody in one pass."""
        departments: Dict[str, List[str]] = {}
        for d in self.store.peek("disciplines").values():
            departments.setdefault(d["tenant_id"], []).append(d["name"])
        return {"departments": departments, "buildings": Counter(r["tenant_id"] for r in self.store.peek("buildings").values())}

    def sizes(self, tenant_id: str, there: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "buildings": there["buildings"][tenant_id], "rooms": self.store.count("spaces", tenant_id), "departments": sorted(there["departments"].get(tenant_id, ())), "people": len(self.members(tenant_id)),
        }

    def most(self, head: str) -> Optional[int]:
        """How many branches the plan allows. None: as many as they like."""
        return ((self.store.organizations[head].get("plan") or {}).get("limits") or {}).get("branches")

    # ------------------------------------------------------------------
    # Adding and changing
    # ------------------------------------------------------------------
    def check(self, tenant_id: str, given: Dict[str, Any], new: bool = False) -> Dict[str, Any]:
        """The details as they are saved. `given` holds only what somebody wants to change. ValueError with a plain sentence."""
        orgs, clean = self.store.organizations, dict(given)
        for key, most in (("name", 80), ("city", 80), ("address", 300)):
            if key in clean:
                clean[key] = " ".join(str(clean[key] or "").split())[:most]
        if new or "name" in clean:
            if not clean.get("name"):
                raise ValueError("Give the branch a name, for example London.")
            others = [t for t in family(orgs, tenant_id) if new or t != tenant_id]
            if any(short_name(orgs[t]).lower() == clean["name"].lower() for t in others):
                raise ConflictError(f"There is already a branch called {clean['name']}.")
        if new or "country" in clean:
            clean["country"] = str(clean.get("country") or "").upper()
            if clean["country"] not in world():
                raise ValueError("Choose the country of the branch.")
        if new or "timezone" in clean:
            clean["timezone"] = self._zone(clean.get("timezone") or "", clean.get("country") or "")
        for key, limit in (("latitude", 90), ("longitude", 180)):
            if clean.get(key) is not None and not -limit <= clean[key] <= limit:
                raise ValueError(f"The {key} must be between -{limit} and {limit}.")
        if "latitude" in clean or "longitude" in clean:
            if (clean.get("latitude") is None) != (clean.get("longitude") is None):
                raise ValueError("Give both the latitude and the longitude, or neither.")
        if "rest_days" in clean:
            clean["rest_days"] = sorted(set(clean["rest_days"]))
            if not all(0 <= d <= 6 for d in clean["rest_days"]) or len(clean["rest_days"]) > 6:
                raise ValueError("At least one day of the week has classes.")
        if clean.get("server"):
            clean["server"] = self._address(clean["server"])
        return clean

    @staticmethod
    def _zone(name: str, country: str) -> str:
        own = list(world().get(country, {}).get("zones", ()))
        if not name and len(own) == 1:
            return str(own[0])
        if not name:
            raise ValueError(f"{world()[country]['name']} has several time zones. Choose the one of the branch.")
        try:
            ZoneInfo(name)
        except Exception:
            raise ValueError(f"'{name}' is not a time zone. It looks like Europe/London.") from None
        return name

    @staticmethod
    def _address(url: str) -> str:
        found = urlsplit(url.strip())
        if found.scheme != "https" or not found.hostname or found.username or found.password or found.query or found.fragment:
            raise ValueError("Write the address of the branch's own server like https://omnispace.example.org.")
        return f"https://{found.netloc}{found.path.rstrip('/')}"

    def added(self, head: str, tenant_id: str, clean: Dict[str, Any], take_over_departments: bool) -> Dict[str, Any]:
        """A new institution becomes a branch. It begins with what the organisation has decided once: plan, parts, kind and how the assistant answers."""
        orgs = self.store.organizations
        main, org = orgs[head], orgs[tenant_id]
        org["group"] = head
        for key in ("plan", "parts_off", "ai_copilot_mode", "ai_stand_in", "ai_calls_per_day", "vertical_id", "empty_rooms"):
            if key in main:
                org[key] = json.loads(json.dumps(main[key]))
        if head in self.store.org_vertical_profiles:
            self.store.org_vertical_profiles[tenant_id] = {**json.loads(json.dumps(self.store.org_vertical_profiles[head])), "tenant_id": tenant_id}
        if take_over_departments:
            for d in [d for d in self.store.disciplines.values() if d["tenant_id"] == head]:
                discipline_id = f"disc-{uuid.uuid4().hex[:8]}"
                self.store.disciplines[discipline_id] = {**json.loads(json.dumps(d)), "discipline_id": discipline_id, "tenant_id": tenant_id, "building_ids": [], "created_at": iso_now()}
        self.save(tenant_id, {**clean, "status": OPEN, "opened_at": iso_now()})
        self.store.emit_event(head, "BRANCH_ADDED", {"branch": clean["name"]})
        return org

    def save(self, tenant_id: str, clean: Dict[str, Any]) -> None:
        orgs = self.store.organizations
        org, head = orgs[tenant_id], head_of(orgs, tenant_id)
        details = {k: v for k, v in clean.items() if k not in ("timezone", "rest_days", "keep_clock")}
        chosen = "rest_days" in clean and (clean["rest_days"] != rest_days(org) or not about(org))  # the form always sends them: nothing stops because somebody saved another name
        org["branch"] = {**about(org), **details}
        if "timezone" in clean:
            org["timezone"] = clean["timezone"]
        if chosen:  # the same as "Weekly days off" in the year calendar there
            org["rest_days"] = clean["rest_days"]
            org["rest_some"] = {day: weeks for day, weeks in org.get("rest_some", {}).items() if int(day) not in org["rest_days"]}
            settle(self.store, tenant_id)
        if tenant_id != head:
            org["name"] = f"{orgs[head]['name']}, {short_name(org)}"

    def other_clock(self, tenant_id: str, zone_name: str, keep_clock: Optional[bool]) -> int:
        """
        Another time zone for a branch that has classes already. Times are saved in UTC, so somebody has to say what stays: what the clock on the
        wall showed (the zone was wrong until now), or the moment itself. Returns how many coming classes were moved.
        """
        org, now = self.store._assert_tenant(tenant_id), utc_now()
        old, new = campus_timezone(org), ZoneInfo(zone_name)
        if campus_timezone_name(org) == zone_name:
            return 0
        coming = [ev for ev in self.store.schedules.values() if ev["tenant_id"] == tenant_id and parse_iso(ev["end_time"]) > now]
        plans = [p for p in (*self.store.exam_plans.values(), *self.store.room_plans.values()) if p["tenant_id"] == tenant_id and p.get("result") and p["last_day"] >= now.date().isoformat()]
        if plans:
            raise ConflictError("There is a plan for exams or rooms that is not over. Take it back and delete it first, then change the time zone.")
        if not coming:
            return 0
        if keep_clock is None:
            raise ConflictError(f"{len(coming)} coming classes and bookings are in the timetable. Say whether they keep the time on the clock, or the moment.")
        if not keep_clock:
            return 0
        for ev in coming:
            for key in ("start_time", "end_time"):
                ev[key] = parse_iso(ev[key]).astimezone(old).replace(tzinfo=new).astimezone(timezone.utc).isoformat()
        return len(coming)

    def close(self, tenant_id: str, closed: bool) -> Dict[str, Any]:
        org = self.store._assert_tenant(tenant_id)
        if not org.get("group"):
            raise ConflictError("The main branch cannot be closed, because its admins look after all others.")
        org["branch"] = {**about(org), "status": CLOSED if closed else OPEN, "closed_at" if closed else "opened_at": iso_now()}
        self.store.emit_event(head_of(self.store.organizations, tenant_id), "BRANCH_CLOSED" if closed else "BRANCH_OPENED", {"branch": short_name(org)})
        return org

    def coming_classes(self, tenant_id: str) -> int:
        now = utc_now()
        return sum(1 for ev in self.store.schedules.values() if ev["tenant_id"] == tenant_id and ev["status"] == "ACTIVE" and parse_iso(ev["end_time"]) > now)

    # ------------------------------------------------------------------
    # A building that was entered in the wrong branch, before there were several
    # ------------------------------------------------------------------
    def move_building(self, building_id: str, start: str, goal: str) -> Dict[str, Any]:
        """
        A building with its floors, rooms, equipment, drawings and what was put into it in 3D goes to another branch. What has happened in it until now, like past
        classes and closed repairs, stays in the records of the old one. Refused as long as something is going on there.
        """
        store = self.store
        building = store.get_by_tenant(store.buildings, start, building_id)
        if start == goal or not related(store.organizations, start, goal):
            raise TenantIsolationError("This branch does not belong to your organisation.")
        store._assert_tenant(goal)
        rooms = {s["space_id"]: s for s in store.spaces.values() if s["tenant_id"] == start and s["building_id"] == building_id}
        self._nothing_goes_on(building, rooms, start)
        store.check_building_name_is_free(goal, building["name"])
        taken = {s["code"].upper() for s in store.spaces.values() if s["tenant_id"] == goal}
        same = sorted(s["code"] for s in rooms.values() if s["code"].upper() in taken)
        if same:
            raise ConflictError(f"{short_name(store.organizations[goal])} already has a room {same[0]}{f' and {len(same) - 1} more with a number from this building' if len(same) > 1 else ''}. Give them other numbers first.")
        self.inside_goes_along(building_id, start, goal)  # refused if its files do not fit there, before anything has moved
        floors = {f["floor_id"] for f in store.floors.values() if f["building_id"] == building_id}
        plans = {p["plan_id"] for p in store.building_plans.values() if p["tenant_id"] == start and p.get("building_id") == building_id}
        for records, belongs in (
            (store.buildings, lambda r: r["building_id"] == building_id), (store.floors, lambda r: r["floor_id"] in floors), (store.zones, lambda r: r["floor_id"] in floors),
            (store.spaces, lambda r: r["space_id"] in rooms), (store.space_live_state, lambda r: r["space_id"] in rooms), (store.assets, lambda r: r["space_id"] in rooms),
            (store.building_models, lambda r: r["building_id"] == building_id), (store.building_plans, lambda r: r["plan_id"] in plans),
            (store.building_plan_versions, lambda r: r["plan_id"] in plans), (store.building_plan_pictures, lambda r: r["plan_id"] in plans),
        ):
            for record in [r for r in records.values() if r["tenant_id"] == start and belongs(r)]:
                record["tenant_id"] = goal
        for room_id in rooms:  # what sensors of the old branch have said is not known in the new one
            store.space_live_state[room_id] = {"space_id": room_id, "tenant_id": goal, "is_occupied": False, "state_source": "CALENDAR_SYNC", "anon_device_count": 0, "occupied_until": None, "override_active": False, "last_telemetry_at": None}
        moved = store.buildings[building_id]
        moved["discipline_id"] = None
        moved["campus_id"] = next((c["campus_id"] for c in store.campuses.values() if c["tenant_id"] == goal), moved.get("campus_id"))
        for discipline in store.disciplines.values():
            if building_id in discipline.get("building_ids", ()):
                discipline["building_ids"].remove(building_id)
        for center in store.centers_of_excellence.values():
            if center.get("building_id") == building_id:
                center["building_id"] = None
        store.building_transit_matrix = [t for t in store.building_transit_matrix if building_id not in (t["from_building_id"], t["to_building_id"])]
        points = store.ap_mappings.get(start, {})
        for point in [p for p, room_id in points.items() if room_id in rooms]:
            del points[point]
        for tenant_id in (start, goal):
            store.emit_event(tenant_id, "BUILDING_MOVED", {"building": building["name"], "from": short_name(store.organizations[start]), "to": short_name(store.organizations[goal])})
        return {"building": building["name"], "rooms": len(rooms), "to": short_name(store.organizations[goal])}

    def _nothing_goes_on(self, building: Dict[str, Any], rooms: Dict[str, Any], tenant_id: str) -> None:
        store, now = self.store, utc_now()
        classes = sum(1 for ev in store.schedules.values() if ev["space_id"] in rooms and ev["status"] == "ACTIVE" and parse_iso(ev["end_time"]) > now)
        repairs = sum(1 for w in store.work_orders.values() if w["space_id"] in rooms and w["status"] in OPEN_TICKET_STATES)
        tablets = sum(1 for k in (store.persistence.list_kiosk_tokens(tenant_id) if store.persistence else ()) if k["space_id"] in rooms and not k["revoked"])
        left = [text for n, text in ((classes, f"{classes} coming class{'es' if classes != 1 else ''}"), (repairs, f"{repairs} open repair{'s' if repairs != 1 else ''}"), (tablets, f"{tablets} door tablet{'s' if tablets != 1 else ''}")) if n]
        if left:
            raise ConflictError(f"{building['name']} still has {' and '.join(left)}. Finish or end them first, then move it.")

    # ------------------------------------------------------------------
    # For the assistant
    # ------------------------------------------------------------------
    def named_in(self, text: str, tenant_id: str) -> List[str]:
        """The other branches that a sentence names, by their name, their city, or a country where only one of them is; with this one, if it names both."""
        orgs = self.store.organizations
        branches = [t for t in family(orgs, tenant_id) if not is_closed(orgs[t])]
        if len(branches) < 2:
            return []
        words: Dict[str, List[str]] = {}
        for t in branches:
            for name in names_of(orgs[t]):
                words.setdefault(name.lower(), []).append(t)
        spots = []
        for name, those in words.items():
            for m in re.finditer(rf"(?<!\w){re.escape(name)}(?!\w)", text.lower()):
                spots.append((m.start(), m.end(), those))
        # "Navi Mumbai" is not also "Mumbai"
        longest = [s for s in spots if not any(o[0] <= s[0] and s[1] <= o[1] and o[1] - o[0] > s[1] - s[0] for o in spots)]
        found = dict.fromkeys(those[0] for _, _, those in sorted(longest, key=lambda s: s[:2]) if len(those) == 1)
        return [] if set(found) <= {tenant_id} else list(found)


_ALSO = {"GB": ("UK", "England", "Britain"), "US": ("USA", "America"), "AE": ("UAE", "Emirates")}


def names_of(org: Dict[str, Any]) -> List[str]:
    """How people may call a branch: its name, its city, its country."""
    said = about(org)
    country = said.get("country", "")
    return [n for n in dict.fromkeys((short_name(org), said.get("city", ""), world().get(country, {}).get("name", ""), *_ALSO.get(country, ()))) if len(n) > 1]


def without_name(text: str, names: Iterable[str]) -> str:
    """The sentence without 'in London' or 'the London branch', so that nobody looks for a room of that name."""
    whole = text
    for name in sorted(filter(None, names), key=len, reverse=True):
        word = re.escape(name)
        text = re.sub(rf"(?i)\s*\b(?:(?:in|at|of|for|from)\s+)?(?:(?:the|our)\s+)?{word}(?:'s)?(?:\s+(?:branch|campus|office|centre|center))?(?!\w)", " ", text)
    return " ".join(text.split()).strip(" ,") or whole

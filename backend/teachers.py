"""
Who teaches a class, as the timetable shows it, and what to do when two teachers have the same name.

A name comes from the first of these that knows one:
  the timetable  the column that the admin has confirmed as the teacher's (backend/source_reader.py: may_name_a_teacher)
  attendance     the teacher who is named for the course of a group
  the booking    a teacher who booked the room by hand. Students do not see who that was.

Two people with one name cannot be told apart by a program, so it only notices that they may be two: two accounts of teachers have the
same name, or one name stands at two different classes at the same time. Then whoever looks after the timetable gives each a short name.
OmniSpace never makes one up. They are kept in `teacher_names`, by institution: {"short": {id: "RS1"}}. The id is an account, as a hash,
so that no email address goes along, or a name together with a course and a group, because a file says nothing else about a person.
"""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from datetime import timedelta, timezone
from typing import Any, Callable, Dict, Iterable, List, NamedTuple, Optional, Tuple

from backend.core import (
    ROLE_PERMISSIONS,
    OmniSpaceStore,
    PermissionDeniedError,
    campus_timezone,
    parse_iso,
    utc_now,
)
from backend.layout import class_ids

STAFF_ROLES = ("CENTRAL_ADMIN", "FACILITY_MANAGER", "INSTRUCTOR")
LONGEST_SHORT = 16
LOOK_AHEAD = timedelta(days=366)
MOST_SHORT = 5000
_TITLES = re.compile(r"\b(?:dr|prof|professor|mr|mrs|ms|miss|shri|smt|er|sir|madam)\b\.?", re.I)
NO_GROUP = {"", "CSV-IMPORT", "ICS-SYNC"}


class Who(NamedTuple):
    id: str
    name: str


def plain(name: str) -> str:
    """'Dr. R. Shah' and 'r shah' are one name."""
    return " ".join(re.sub(r"[\W_]+", " ", _TITLES.sub(" ", name.casefold())).split()) or name.casefold().strip()


def names_in(text: str) -> List[str]:
    """'A. Rao / B. Shah' are two people. A comma can stand inside a name, so it divides nothing."""
    found = {plain(one): one for one in (" ".join(part.split())[:80] for part in re.split(r"[/;&\n]|\band\b", text or "")) if re.search(r"[^\W\d_]", one)}
    return list(found.values())[:6]


def _account(email: str) -> str:
    return "account:" + hashlib.sha256(email.lower().encode()).hexdigest()[:20]


def _in_a_file(name: str, ev: Dict[str, Any]) -> str:
    return f"name:{plain(name)}|{plain(_course(ev))}|{plain(_group(ev))}"


def _course(ev: Dict[str, Any]) -> str:
    return str(ev.get("course_or_dept_code") or ev.get("title") or "")


def _group(ev: Dict[str, Any]) -> str:
    group = str(ev.get("cohort_id") or "")
    return "" if group in NO_GROUP else group


def _utc(moment: str) -> str:
    return moment if moment.endswith("+00:00") and len(moment) == 25 else parse_iso(moment).astimezone(timezone.utc).isoformat()


class Teachers:
    def __init__(
        self, store: OmniSpaceStore, members: Callable[[str], List[Dict[str, Any]]], named: Callable[[str], Callable[[Dict[str, Any]], List[str]]],
        booked_by: Callable[[Dict[str, Any]], List[str]],
    ) -> None:
        self.store, self.members, self.named, self.booked_by = store, members, named, booked_by

    def _short(self, tenant_id: str) -> Dict[str, str]:
        return dict(self.store.teacher_names.get(tenant_id, {}).get("short", {}))

    def _accounts(self, tenant_id: str) -> Dict[str, Dict[str, Any]]:
        return {str(m["email"]).lower(): m for m in self.members(tenant_id) if m.get("role") in STAFF_ROLES}

    def _of(self, tenant_id: str) -> Callable[[Dict[str, Any], bool], List[Who]]:
        """For a class: who teaches it. The second argument: whether a booking by hand counts too."""
        accounts, named = self._accounts(tenant_id), self.named(tenant_id)

        def people(emails: Iterable[str], roles: Tuple[str, ...]) -> List[Who]:
            known = ((email, accounts.get(email.lower())) for email in emails)
            return [Who(_account(email), str(m["display_name"])) for email, m in known if m and m.get("display_name") and m["role"] in roles]

        def of(ev: Dict[str, Any], by_hand: bool = True) -> List[Who]:
            if ev.get("teachers"):
                return [Who(_in_a_file(name, ev), name) for name in ev["teachers"]]
            return people(named(ev), STAFF_ROLES) or (people(self.booked_by(ev), ("INSTRUCTOR",)) if by_hand else [])

        return of

    def show(self, tenant_id: str, classes: List[Dict[str, Any]], role: str, me: Optional[str] = None) -> None:
        """Write into these copies of classes who teaches them: [{"name": "R. Shah", "short": "RS1"}]."""
        if not classes:
            return
        of, short = self._of(tenant_id), self._short(tenant_id)
        for ev in classes:
            mine = bool(me) and str(ev.get("created_by") or "").lower() == str(me).lower()
            ev["teachers"] = [{"name": who.name, **({"short": short[who.id]} if who.id in short else {})} for who in of(ev, role in STAFF_ROLES or mine)]

    # ---- two with the same name ----
    def _coming(self, tenant_id: str) -> List[Tuple[str, str, Dict[str, Any]]]:
        """
        (begin, end, class) of every coming class that names a teacher, earliest first. Not store.classes_between(): a large college has
        80,000 classes, and their times are saved in UTC and written alike, so the texts can be compared as they are.
        """
        now = utc_now()
        ids = class_ids(self.store.schedules, tenant_id, now, now + LOOK_AHEAD)
        found, begin = [], now.isoformat()
        for ev in map(self.store.schedules.__getitem__, ids):
            if ev.get("teachers") and ev["status"] == "ACTIVE" and ev["tenant_id"] == tenant_id:
                start, end = _utc(ev["start_time"]), _utc(ev["end_time"])
                if end > begin:
                    found.append((start, end, ev))
        return sorted(found, key=lambda c: (c[0], c[2]["event_id"]))

    def overview(self, tenant_id: str, everybody: bool = True) -> Dict[str, Any]:
        """
        `same`: the names that may belong to two people, each with the lines to give a short name to. `to_do` is how many of those
        names still wait. `others`: every other name of an imported timetable, because two people who never teach at the same time
        cannot be noticed.
        """
        short, accounts = self._short(tenant_id), self._accounts(tenant_id)
        lines: Dict[str, Dict[str, Dict[str, Any]]] = defaultdict(dict)  # name -> id -> line
        written: Dict[str, str] = {}
        for email, m in accounts.items():
            name = str(m.get("display_name") or "").strip()
            if name and "@" not in name and m["role"] == "INSTRUCTOR":
                written.setdefault(plain(name), name)
                lines[plain(name)][_account(email)] = {"id": _account(email), "what": email, "account": True}
        why = {name: "ACCOUNTS" for name, them in lines.items() if len(them) > 1}

        running: Dict[str, List[Tuple[str, str]]] = defaultdict(list)  # name -> (end, id) of what may still go on
        ids: Dict[Tuple[str, str, str], Tuple[str, str]] = {}
        zone = campus_timezone(self.store._assert_tenant(tenant_id))
        for begin, end, ev in self._coming(tenant_id):
            for name in ev["teachers"]:
                said = (name, _course(ev), _group(ev))
                if said not in ids:
                    ids[said] = plain(name), _in_a_file(name, ev)
                key, me = ids[said]
                written.setdefault(key, name)
                if me not in lines[key]:
                    lines[key][me] = {"id": me, "what": ", ".join(filter(None, (_course(ev), _group(ev)))), "when": parse_iso(begin).astimezone(zone).strftime("%A %H:%M")}
                still = running[key] = [r for r in running[key] if r[0] > begin]
                # One course in two rooms is one teacher with a large class. Two courses, or two groups apart, need two teachers.
                if key not in why and any(other != me and not (me in short and short.get(me) == short.get(other)) for _, other in still):
                    why[key] = "SAME_TIME"
                still.append((end, me))
        for key, them in lines.items():
            in_a_file = {short[i] for i in them if i in short and not them[i].get("account")}
            if key not in why and len(in_a_file) > 1:
                why[key] = "TOLD"  # somebody has said so, and it stays like that for a new course of one of them

        def shown(key: str) -> Dict[str, Any]:
            them = [{**line, "short": short.get(i, "")} for i, line in lines[key].items()]
            return {"name": written[key], "key": key, "why": why.get(key, ""), "done": all(line["short"] for line in them),
                    "lines": sorted(them, key=lambda x: (not x.get("account"), x["what"].casefold()))}

        same = sorted((shown(key) for key in why), key=lambda s: (s["done"], s["name"].casefold()))
        others = sorted((shown(key) for key in lines if key not in why and any(not x.get("account") for x in lines[key].values()) and len(lines[key]) > 1),
                        key=lambda s: s["name"].casefold()) if everybody else []
        return {"same": same, "to_do": sum(not s["done"] for s in same), "others": others}

    def save(self, tenant_id: str, role: str, key: str, given: Dict[str, str]) -> Dict[str, Any]:
        """The short names for one name. Lines with the same short name are one person; an empty one is taken away."""
        self.store._assert_tenant(tenant_id)
        if not ROLE_PERMISSIONS.get(role, {}).get("manage_hierarchy"):
            raise PermissionDeniedError("Only the admin and whoever looks after the timetable can give short names.")
        seen = self.overview(tenant_id)
        every = {s["key"]: s for s in (*seen["same"], *seen["others"])}
        if key not in every:
            raise ValueError("This name is not in the timetable any more. Please open the list again.")
        lines = {line["id"]: line for line in every[key]["lines"]}
        if set(given) - set(lines):
            raise ValueError("The timetable has changed in the meantime. Please open the list again.")
        wanted = {i: " ".join(text.split()) for i, text in given.items()}
        for text in filter(None, wanted.values()):
            if len(text) > LONGEST_SHORT or not re.fullmatch(r"[\w][\w .'()-]*", text):
                raise ValueError(f"'{text[:40]}' cannot be a short name. Use up to {LONGEST_SHORT} letters, numbers, spaces and dots.")
        now = {i: wanted.get(i, line["short"]) for i, line in lines.items()}
        accounts = [text.casefold() for i, text in now.items() if text and lines[i].get("account")]
        twice = next((text for text in accounts if accounts.count(text) > 1), None)
        if twice:
            raise ValueError("Two accounts have the same short name here. Every person needs one of their own.")
        taken = {line["short"].casefold(): s["name"] for s in every.values() if s["key"] != key for line in s["lines"] if line["short"]}
        names = {s["key"]: s["name"] for s in every.values()} | {plain(str(m.get("display_name") or "")): str(m.get("display_name")) for m in self._accounts(tenant_id).values()}
        for text in filter(None, now.values()):
            whose = taken.get(text.casefold()) or names.get(plain(text))
            if whose:
                raise ValueError(f"{whose} is called '{text}' already. Every teacher needs a short name of their own." if text.casefold() in taken
                                 else f"'{text}' is the name of a teacher already, so it would not tell anybody apart.")
        short = {**self._short(tenant_id), **wanted}
        short = {i: text for i, text in short.items() if text}
        if len(short) > MOST_SHORT:
            raise ValueError(f"There can be {MOST_SHORT} short names at most.")
        self.store.teacher_names[tenant_id] = {"tenant_id": tenant_id, "short": short}
        self.store.emit_event(tenant_id, "TEACHER_NAMES_CHANGED", {"count": sum(bool(t) for t in wanted.values())})
        return self.overview(tenant_id)

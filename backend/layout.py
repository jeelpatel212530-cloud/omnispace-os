"""
What the store holds, and how each part of it is kept as database rows.

Every collection in OmniSpaceStore has one entry in COLLECTIONS or LOGS below. Each row belongs
to one institution, so the database itself can keep institutions apart (row-level security).
Rows about the platform itself (its owner, its team) belong to PLATFORM.

A collection can do four things:
    empty()               the value it starts with
    own(data)             a private copy that one request may change
    changes(old, new)     the rows that differ: (institution, record id, content), content None = deleted
    apply(data, rows)     the data with those rows in it. `data` itself is never touched, so whoever is
                          reading it at that moment is not disturbed
"""

from __future__ import annotations

from collections.abc import ItemsView, ValuesView
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Iterable, Iterator, List, Tuple

Row = Tuple[str, str, Any]  # institution, record id, content

PLATFORM = "*"

# Who looked, who allowed it, who changed whose rights. India's DPDP rules ask for a year, and institutions are promised that.
SECURITY_LOG_DAYS = 400


def without_old(log: List[Dict[str, Any]], keep: int, when: str = "timestamp") -> List[Dict[str, Any]]:
    """A security log, newest first, without what is older than a year. The newest `keep` entries always stay."""
    limit = (datetime.now(timezone.utc) - timedelta(days=SECURITY_LOG_DAYS)).isoformat()
    return log[:keep] + [entry for entry in log[keep:] if str(entry.get(when, "")) >= limit]

# The change being worked on right now by this request or job (backend.persistence.Work), if any.
current_work: ContextVar[Any] = ContextVar("current_work", default=None)

_MISSING = object()
_CONTAINERS = frozenset((dict, list))


def copy_value(value: Any) -> Any:
    """copy.deepcopy for JSON data, many times faster."""
    if type(value) is dict:
        copy = value.copy()
        if _CONTAINERS.isdisjoint(map(type, value.values())):
            return copy
        for key, inner in value.items():
            if type(inner) is dict or type(inner) is list:
                copy[key] = copy_value(inner)
        return copy
    if type(value) is list:
        return [copy_value(inner) if type(inner) is dict or type(inner) is list else inner for inner in value]
    return value


class OwnRecords(dict):
    """
    One request's own copy of a dict of records. To begin with it holds the shared records themselves,
    and a record is copied at the moment it is handed out, so a request pays for the records it looks
    at and not for the thousands it does not. `touched` are the only keys that can have changed.
    """

    def __init__(self, shared: Dict[str, Any]) -> None:
        super().__init__(shared)
        self.shared = shared
        self.touched: Dict[str, None] = {}  # a set that keeps its order, so new records are saved in the order they were made

    def __getitem__(self, key: str) -> Any:
        value = super().__getitem__(key)
        if key not in self.touched:
            value = self._own(key, value)
            self[key] = value
        return value

    def _own(self, _key: str, value: Any) -> Any:
        return copy_value(value)

    def __setitem__(self, key: str, value: Any) -> None:
        self.touched[key] = None
        super().__setitem__(key, value)

    def __delitem__(self, key: str) -> None:
        super().__delitem__(key)
        self.touched[key] = None

    def __iter__(self) -> Iterator[str]:  # with this, dict(records) and {**records} also go through __getitem__
        return super().__iter__()

    def get(self, key: str, default: Any = None) -> Any:
        return self[key] if key in self else default

    def _each(self) -> Iterator[Tuple[str, Any]]:
        for key, value in super().items():
            if key not in self.touched:
                value = self._own(key, value)
                self[key] = value
            yield key, value

    def values(self) -> Any:
        return _Values(self)

    def items(self) -> Any:
        return _Items(self)

    def pop(self, key: str, *default: Any) -> Any:
        if key not in self:
            return super().pop(key, *default)
        value = self[key]
        del self[key]
        return value

    def popitem(self) -> Tuple[str, Any]:
        key = next(reversed(self))
        return key, self.pop(key)

    def setdefault(self, key: str, default: Any = None) -> Any:
        if key not in self:
            self[key] = default
        return self[key]

    def update(self, *args: Any, **kwargs: Any) -> None:
        for key, value in dict(*args, **kwargs).items():
            self[key] = value

    def __ior__(self, other: Any) -> "OwnRecords":  # type: ignore[override,misc]
        self.update(other)
        return self

    def clear(self) -> None:
        self.touched.update(dict.fromkeys(self))
        super().clear()

    def copy(self) -> Dict[str, Any]:
        return dict(self)

    def __deepcopy__(self, _memo: Any) -> Dict[str, Any]:
        return copy_value(dict(self))

    def __reduce__(self) -> Any:
        return dict, (dict(self),)


class OwnSections(OwnRecords):
    """One request's own copy of governance_state. Of the people of other institutions, who can be thousands, nothing is copied."""

    def _own(self, key: str, value: Any) -> Any:
        return OwnRecords(value) if key in Governance.PER_INSTITUTION else copy_value(value)

    def __deepcopy__(self, _memo: Any) -> Dict[str, Any]:
        return {key: copy_value(dict(value)) if isinstance(value, OwnRecords) else copy_value(value) for key, value in self.items()}

    def __reduce__(self) -> Any:
        return dict, (self.__deepcopy__(None),)


class _Items(ItemsView):  # type: ignore[type-arg]
    def __iter__(self) -> Iterator[Tuple[str, Any]]:
        return self._mapping._each()


class _Values(ValuesView):  # type: ignore[type-arg]
    def __iter__(self) -> Iterator[Any]:
        return (value for _, value in self._mapping._each())


def _changed(old: Dict[str, Any], new: Dict[str, Any]) -> Iterable[Tuple[str, Any, Any]]:
    """(key, value before, value now) for every key that differs."""
    if isinstance(new, OwnRecords):
        for key in new.touched:
            before, now = old.get(key, _MISSING), dict.get(new, key, _MISSING)
            if before is not now and before != now:
                yield key, before, now
        return
    for key, now in new.items():
        before = old.get(key, _MISSING)
        if before is not now and before != now:
            yield key, before, now
    for key in old.keys() - new.keys():
        yield key, old[key], _MISSING


class Records:
    """A dict of records, one row each. `institution` says who a record belongs to."""

    empty = dict

    def __init__(self, institution: Callable[[str, Any], str], shared_with_reads: bool = False) -> None:
        self.institution = institution
        # Big collections that reads never change are handed to reads as they are, to keep reads fast.
        self.shared_with_reads = shared_with_reads

    own = staticmethod(OwnRecords)

    def changes(self, old: Dict[str, Any], new: Dict[str, Any]) -> List[Row]:
        rows: List[Row] = []
        for key, before, now in _changed(old, new):
            was = None if before is _MISSING else self.institution(key, before)
            owner = None if now is _MISSING else self.institution(key, now)
            if was and was != owner:
                rows.append((was, key, None))
            if owner:
                rows.append((owner, key, now))
        return rows

    def apply(self, data: Dict[str, Any], rows: Iterable[Row]) -> Dict[str, Any]:
        data = dict(data)
        for tenant, key, content in rows:
            if content is not None:
                data[key] = content
            elif key in data and self.institution(key, data[key]) == tenant:
                del data[key]
        return data

    def without(self, data: Dict[str, Any], tenants: Any) -> Dict[str, Any]:
        """For what is in memory only while it is needed: the data without these institutions."""
        return {key: record for key, record in data.items() if self.institution(key, record) not in tenants}


class Classes(dict):
    """The timetable, with a list of which classes are on which day. Only Timetable.apply() makes one."""

    by_day: Dict[Tuple[str, str], frozenset]  # (institution, UTC date) -> class ids

    def _edited(self, *_args: Any, **_kwargs: Any) -> Any:
        raise TypeError("The shared timetable is only changed by reading saved rows.")

    __setitem__ = __delitem__ = update = pop = popitem = setdefault = clear = __ior__ = _edited  # type: ignore[assignment]


def _utc_days(start: Any, end: Any) -> List[str]:
    """The dates from one ISO time (or datetime) to another."""
    first, last = (
        (t if isinstance(t, datetime) else datetime.fromisoformat(t.replace("Z", "+00:00"))) for t in (start, end)
    )
    first, last = ((t if t.tzinfo else t.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).date() for t in (first, last))
    return [(first + timedelta(days=n)).isoformat() for n in range((last - first).days + 1)]


class Timetable(Records):
    """
    The classes of a whole term can be hundreds of thousands. Nearly every request asks only for those
    around now, so the days are kept in step with the rows, and class_ids() answers from them.
    """

    empty = Classes  # type: ignore[assignment]

    def apply(self, data: Dict[str, Any], rows: Iterable[Row]) -> Dict[str, Any]:
        rows = list(rows)
        days: Dict[Tuple[str, str], set] = {}
        old_days = getattr(data, "by_day", None)
        if old_days is None:
            old_days, before, changed = {}, {}, None  # first time: look at every class
        else:
            before, changed = data, {key for _, key, _ in rows}
        now = Classes(super().apply(data, rows))
        for key in now if changed is None else changed:
            for table, add in ((before, False), (now, True)):
                record = table.get(key)
                if record:
                    for day in _utc_days(record["start_time"], record["end_time"]):
                        slot = (record["tenant_id"], day)
                        ids = days.setdefault(slot, set(old_days.get(slot, ())))
                        ids.add(key) if add else ids.discard(key)
        now.by_day = {**old_days, **{slot: frozenset(ids) for slot, ids in days.items()}}
        return now

    @staticmethod
    def without(data: Dict[str, Any], tenants: Any) -> Dict[str, Any]:
        kept = Classes({key: record for key, record in data.items() if record["tenant_id"] not in tenants})
        kept.by_day = {slot: ids for slot, ids in getattr(data, "by_day", {}).items() if slot[0] not in tenants}
        return kept


def class_ids(classes: Dict[str, Any], tenant_id: str, start: datetime, end: datetime) -> Iterable[str]:
    """Ids of all classes that may take place between two times. Some may turn out not to: look at each."""
    shared = getattr(classes, "shared", classes)
    if not isinstance(shared, Classes) or not hasattr(shared, "by_day"):
        return list(classes)
    if end - start > timedelta(days=60):
        first, last = _utc_days(start, start)[0], _utc_days(end, end)[0]
        days = sorted(day for tenant, day in shared.by_day if tenant == tenant_id and first <= day <= last)
    else:
        days = _utc_days(start, end)
    found: Dict[str, None] = {}
    for day in days:
        found.update(dict.fromkeys(shared.by_day.get((tenant_id, day), ())))
    found.update(dict.fromkeys(getattr(classes, "touched", ())))  # made or moved by this very request
    return [key for key in found if key in classes]


def of_institutions(name: str, data: Dict[str, Any], tenants: Any) -> Dict[str, Any]:
    """The records of a collection in ON_DEMAND that belong to these institutions."""
    owner = COLLECTIONS[name].institution
    return {key: record for key, record in dict.items(data) if owner(key, record) in tenants}


class RecordsWithin:
    """institution -> id -> record, one row per record."""

    empty = dict
    own = staticmethod(copy_value)
    shared_with_reads = False

    def changes(self, old: Dict[str, Any], new: Dict[str, Any]) -> List[Row]:
        return [
            (tenant, key, None if now is _MISSING else now)
            for tenant in old.keys() | new.keys()
            for key, _, now in _changed(old.get(tenant, {}), new.get(tenant, {}))
        ]

    def apply(self, data: Dict[str, Any], rows: Iterable[Row]) -> Dict[str, Any]:
        data = {tenant: dict(records) for tenant, records in data.items()}
        for tenant, key, content in rows:
            if content is None:
                data.get(tenant, {}).pop(key, None)
            else:
                data.setdefault(tenant, {})[key] = content
        return data


def _list_changes(old: List[Any], new: List[Any], id_field: str) -> Iterable[Tuple[str, Any]]:
    """(id, item now or None) for the items of a list that differ. Oldest first."""
    before = {item[id_field]: item for item in old}
    now = {item[id_field]: item for item in new}
    for key, _, item in _changed(before, now):
        yield key, None if item is _MISSING else item


def _list_apply(items: List[Any], changed: Dict[str, Any], id_field: str, newest_first: bool) -> List[Any]:
    result = []
    for item in items:
        content = changed.pop(item[id_field], item)
        if content is not None:
            result.append(content)
    added = [content for content in changed.values() if content is not None]
    return added[::-1] + result if newest_first else result + added


class RecordList:
    """One list for all institutions, newest first. Each item has an id, and can still change."""

    empty = list
    own = staticmethod(copy_value)
    shared_with_reads = False

    def __init__(self, id_field: str) -> None:
        self.id_field = id_field

    def changes(self, old: List[Any], new: List[Any]) -> List[Row]:
        owner = {item[self.id_field]: item["tenant_id"] for item in [*old, *new]}
        # Reversed, so the oldest new item gets the lowest row number.
        return [(owner[key], key, item) for key, item in _list_changes(old[::-1], new[::-1], self.id_field)]

    def apply(self, data: List[Any], rows: Iterable[Row]) -> List[Any]:
        return _list_apply(data, {key: content for _, key, content in rows}, self.id_field, newest_first=True)


class ListPerInstitution:
    """One list for all institutions, whose items have no id. An institution's items are one row."""

    empty = list
    own = staticmethod(copy_value)
    shared_with_reads = False

    @staticmethod
    def by_institution(data: List[Any]) -> Dict[str, List[Any]]:
        groups: Dict[str, List[Any]] = {}
        for item in data:
            groups.setdefault(_by_field("", item), []).append(item)
        return groups

    def changes(self, old: List[Any], new: List[Any]) -> List[Row]:
        return [
            (tenant, "all", None if items is _MISSING else items)
            for tenant, _, items in _changed(self.by_institution(old), self.by_institution(new))
        ]

    def apply(self, data: List[Any], rows: Iterable[Row]) -> List[Any]:
        groups = self.by_institution(data)
        for tenant, _, items in rows:
            groups[tenant] = items or []
        return [item for items in groups.values() for item in items]


class Governance:
    """
    One nested dict. Sections in PER_INSTITUTION are {institution: ...} and are split up; lists of
    people and of log lines get one row per item, because an institution can have thousands.
    All other sections are about the platform.
    """

    empty = dict
    shared_with_reads = False
    PER_INSTITUTION = {
        "org_workspaces": None, "org_custom_roles": None, "org_removed": None,
        # list section: (id field, newest first)
        "org_members": ("member_id", False),
        "org_private_activity": ("id", True),
        "org_permission_history": ("id", True),
    }

    own = staticmethod(OwnSections)

    def changes(self, old: Dict[str, Any], new: Dict[str, Any]) -> List[Row]:
        rows: List[Row] = []
        for section, before, now in _changed(old, new):
            if section not in self.PER_INSTITUTION:
                rows.append((PLATFORM, section, None if now is _MISSING else now))
                continue
            as_list = self.PER_INSTITUTION[section]
            for tenant, was, content in _changed({} if before is _MISSING else before, {} if now is _MISSING else now):
                was = None if was is _MISSING else was
                content = None if content is _MISSING else content
                if not as_list:
                    rows.append((tenant, section, content))
                    continue
                id_field, newest_first = as_list
                step = -1 if newest_first else 1  # so the oldest new item gets the lowest row number
                rows += [
                    (tenant, f"{section}/{key}", item)
                    for key, item in _list_changes((was or [])[::step], (content or [])[::step], id_field)
                ]
        return rows

    def apply(self, data: Dict[str, Any], rows: Iterable[Row]) -> Dict[str, Any]:
        data = {name: dict(part) if name in self.PER_INSTITUTION else part for name, part in data.items()}
        items: Dict[Tuple[str, str], Dict[str, Any]] = {}
        for tenant, record_id, content in rows:
            section, _, item_id = record_id.partition("/")
            if section not in self.PER_INSTITUTION:
                data[section] = content
            elif item_id:
                items.setdefault((section, tenant), {})[item_id] = content
            elif content is None:
                data.get(section, {}).pop(tenant, None)
            else:
                data.setdefault(section, {})[tenant] = content
        for (section, tenant), changed in items.items():
            lists = data.setdefault(section, {})
            lists[tenant] = _list_apply(lists.get(tenant, []), changed, *self.PER_INSTITUTION[section])
        return data


class Log:
    """
    One list for all institutions. An entry never changes once written, so it is only ever added.
    Code may shorten its copy of the list; the saved log is shortened only by the retention below,
    and per institution, so a busy one cannot push out another's entries.
    """

    empty = list
    own = staticmethod(list)
    shared_with_reads = False

    def __init__(self, keep: int, newest_first: bool = True, keep_when_refused: bool = False, in_memory: bool = True, days: int = 0) -> None:
        self.keep = keep  # entries kept per institution
        self.days = days  # and what is younger than that stays saved, however much it is
        self.in_memory = in_memory  # if not, the store only ever shows what this request added
        self.newest_first = newest_first
        # Saved even when the request itself was refused: a refused attempt is what these logs are for.
        self.keep_when_refused = keep_when_refused

    def added(self, old: List[Any], new: List[Any]) -> List[Any]:
        """The new entries, oldest first."""
        last_known = (old[0] if self.newest_first else old[-1]) if old else None
        entries: List[Any] = []
        for entry in new if self.newest_first else reversed(new):
            if entry is last_known:
                break
            entries.append(entry)
        return entries[::-1]

    def apply(self, data: List[Any], entries: List[Any]) -> List[Any]:
        return entries[::-1] + data if self.newest_first else data + entries

    def shorten(self, data: List[Any]) -> List[Any]:
        """Leave out what is older than each institution's newest `keep` entries."""
        counts: Dict[str, int] = {}
        kept = []
        for entry in data if self.newest_first else reversed(data):
            tenant = _by_field("", entry)
            counts[tenant] = counts.get(tenant, 0) + 1
            if counts[tenant] <= self.keep:
                kept.append(entry)
        return kept if self.newest_first else kept[::-1]


def _by_field(_key: str, value: Any) -> str:
    return value.get("tenant_id") or PLATFORM


def _by_key(key: str, _value: Any) -> str:
    return key


def _by_prefix(key: str, _value: Any) -> str:
    return key.partition("::")[0]


COLLECTIONS: Dict[str, Any] = {
    "organizations": Records(_by_key),
    "campuses": Records(_by_field),
    "buildings": Records(_by_field),
    "floors": Records(_by_field),
    "zones": Records(_by_field),
    "spaces": Records(_by_field, shared_with_reads=True),
    "ap_mappings": Records(_by_key),
    "space_live_state": Records(_by_field, shared_with_reads=True),
    "schedules": Timetable(_by_field, shared_with_reads=True),
    "building_transit_matrix": ListPerInstitution(),
    "assets": Records(_by_field, shared_with_reads=True),
    "work_orders": Records(_by_field, shared_with_reads=True),
    "guest_tokens": Records(_by_field),
    "overflow_pool": ListPerInstitution(),
    "governance_state": Governance(),
    "tenant_vaults": Records(_by_key),
    "storage_connections": Records(_by_key),
    "personal_vaults": Records(_by_prefix),
    "org_workspaces_data": Records(_by_key),
    "org_profiles": Records(_by_key),
    "disciplines": Records(_by_field),
    "centers_of_excellence": Records(_by_field),
    "campus_areas": Records(_by_field),
    "spatial_opt_in": Records(_by_key),
    "platform_access": Records(_by_field),
    "platform_access_log": RecordList("id"),  # not a Log: each line counts its uses. platform_access.py says how long it is kept
    "org_vertical_profiles": Records(_by_key),
    "gatepasses": Records(_by_field),  # saved encrypted, backend/sealed_records.py
    "gate_parking_telemetry": Records(_by_key),
    "shift_rosters": Records(_by_key),
    "sla_policies": Records(_by_key),
    "kiosk_sync_ids": RecordsWithin(),
    "notification_configs": Records(_by_key),
    "waiting_messages": Records(_by_field),  # to be sent, or tried again
    "voice_configs": Records(_by_key),
    "data_sources": Records(_by_field),
    "exam_plans": Records(_by_field, shared_with_reads=True),  # backend/exams.py
    "exam_needs": Records(_by_key),  # backend/exam_seats.py, encrypted
    "tasks": Records(_by_field),  # backend/supervisor.py
    "looks": Records(_by_key),  # backend/institution_parts.py
    "year_events": Records(_by_key),  # backend/year.py
    "campus_roads": Records(_by_key),  # backend/campus_maps.py
    "subject_colours": Records(_by_key),  # backend/subject_colours.py
    "teacher_names": Records(_by_key),  # backend/teachers.py
    "festive": Records(_by_key),  # backend/festive.py: which animations run when. The platform's own row is for the sign-in page
    "festive_own": Records(_by_field),  # with their small pictures
    "foresight": Records(_by_key),  # backend/foresight.py
    "building_plans": Records(_by_field),  # backend/building_plans.py
    "building_models": Records(_by_field),  # backend/way_inside.py
    "interiors": Records(_by_field),  # backend/interiors.py
    "own_files": Records(_by_field),  # backend/own_files.py, without the content
    "architect_projects": Records(_by_field),  # backend/architect.py, without the lines of the drawings
    "building_plan_versions": Records(_by_field, shared_with_reads=True),  # one for each change, never changed itself
    "building_plan_pictures": Records(_by_field, shared_with_reads=True),  # the drawing that a floor was read from, backend/plan_reading.py
    "room_plans": Records(_by_field, shared_with_reads=True),  # backend/allocation.py
    "local_passwords": Records(_by_field),  # scrypt hashes, see backend/local_accounts.py
    "agent_settings": Records(_by_key),  # backend/operations_agent.py
    "agent_proposals": Records(_by_field),
    "knowledge_documents": Records(_by_field, shared_with_reads=True),  # backend/knowledge.py, the text encrypted
    # backend/attendance.py. Names of students are only in student_groups, encrypted. The other four are saved encrypted: backend/sealed_records.py
    "attendance_settings": Records(_by_key),
    "student_groups": Records(_by_field),
    "attendance_records": Records(_by_field, shared_with_reads=True),
    "attendance_totals": Records(_by_field, shared_with_reads=True),
    "attendance_requests": Records(_by_field),  # students ask for a correction, backend/attendance_codes.py
    "staff_days": Records(_by_field, shared_with_reads=True),
}

LOGS: Dict[str, Log] = {
    # Added up per room and hour as they are saved (backend/occupancy.py): that is what questions are answered from.
    "occupancy_logs": Log(keep=1_000_000, newest_first=False, in_memory=False),
    "event_feed": Log(keep=500),
    "override_events": Log(keep=5_000),
    "audit_verifications": Log(keep=5_000, newest_first=False),
    "predictive_alerts": Log(keep=100),
    "copilot_audit": Log(keep=1_000, keep_when_refused=True),
    "ai_usage_log": Log(keep=20_000, keep_when_refused=True),  # backend/ai_models.py: which model, how long, how many tokens. Never the text
    "triage_audit": Log(keep=5_000, keep_when_refused=True),
    "security_audit_log": Log(keep=5_000, keep_when_refused=True, days=SECURITY_LOG_DAYS),
    "audit_trail": Log(keep=5_000, keep_when_refused=True, in_memory=False, days=SECURITY_LOG_DAYS),  # sealed: backend/audit_trail.py
    "sla_audit_log": Log(keep=5_000),
    "sustainability_logs": Log(keep=10_000),
    "notification_dispatch_log": Log(keep=1_000),
    "voice_audit_log": Log(keep=1_000, keep_when_refused=True),
    "spatial_training_pairs": Log(keep=1_000),
}

PARTS: Dict[str, Any] = {**COLLECTIONS, **LOGS}
NOT_IN_MEMORY = [name for name, log in LOGS.items() if not log.in_memory]


# What is large, and needed only while somebody works with that institution. backend/persistence.py loads it when it is asked for once there is
# more than fits. Everything else is always in memory, so a branch can be found, counted, signed in to and reminded of late repairs at any time.
ON_DEMAND = frozenset((
    "floors", "zones", "spaces", "space_live_state", "schedules", "assets", "exam_plans", "building_plans", "building_models",
    "building_plan_versions", "building_plan_pictures", "architect_projects", "room_plans", "knowledge_documents", "student_groups", "attendance_records", "attendance_totals", "staff_days"))


def empty_data() -> Dict[str, Any]:
    return {name: part.empty() for name, part in PARTS.items()}


class Changes:
    """What one request changed, per institution: rows to write and log entries to add."""

    def __init__(self) -> None:
        self.rows: Dict[str, List[Tuple[str, str, Any]]] = {}  # institution -> (collection, record id, content)
        self.entries: Dict[str, List[Tuple[str, Any]]] = {}  # institution -> (log, entry)

    @classmethod
    def of(cls, tenant_id: str, rows: List[Tuple[str, str, Any]]) -> "Changes":
        made = cls()
        made.rows[tenant_id] = rows
        return made

    def __bool__(self) -> bool:
        return bool(self.rows or self.entries)

    def institutions(self) -> List[str]:
        return sorted(self.rows.keys() | self.entries.keys())


def differences(old: Dict[str, Any], new: Dict[str, Any], refused: bool = False) -> Changes:
    """What `new` (some or all parts) changes compared to `old`. For a refused request only its audit logs."""
    found = Changes()
    for name, content in new.items():
        part = PARTS[name]
        if name in LOGS:
            if refused and not part.keep_when_refused:
                continue
            for entry in part.added(old[name], content):
                found.entries.setdefault(_by_field("", entry), []).append((name, entry))
        elif not refused:
            for tenant, record_id, record in part.changes(old[name], content):
                found.rows.setdefault(tenant, []).append((name, record_id, record))
    return found


def parts_that_differ(old: Dict[str, Any], new: Dict[str, Any]) -> List[str]:
    """
    Names of the parts that are not equal, compared directly and not through rows. Two things do not
    count: how entries of different institutions are mixed in one list, and lists that are empty.
    """
    def comparable(name: str, content: Any) -> Any:
        if name in LOGS:
            content = LOGS[name].shorten(content)
        if name == "governance_state":
            return {
                section: {key: value for key, value in part.items() if value != []} if section in Governance.PER_INSTITUTION else part
                for section, part in content.items() if part != {} or section not in Governance.PER_INSTITUTION
            }
        if name == "kiosk_sync_ids":
            return {tenant: taps for tenant, taps in content.items() if taps}
        return ListPerInstitution.by_institution(content) if isinstance(content, list) else content

    return [name for name in PARTS if comparable(name, old[name]) != comparable(name, new[name])]


class Working:
    """The store's data as one request sees it: private copies, made only of the parts it uses."""

    def __init__(self, base: Dict[str, Any], reading: bool = False, resting: Any = frozenset()) -> None:
        self.base = base
        self.reading = reading
        self.mine: Dict[str, Any] = {}
        self.resting = set(resting)  # institutions of which this request does not see everything

    def add(self, tenant_id: str, shared: Dict[str, Any]) -> None:
        """What was just loaded for an institution, as if it had been there from the start."""
        base = dict(self.base)
        for name in ON_DEMAND:
            rows = of_institutions(name, shared[name], (tenant_id,))
            if not rows:
                continue
            base[name] = COLLECTIONS[name].apply(base[name], [(tenant_id, key, record) for key, record in rows.items()])
            mine = self.mine.get(name)
            if mine is not None:
                for key, record in rows.items():
                    if key not in mine and key not in mine.touched:
                        dict.__setitem__(mine, key, record)
                mine.shared = base[name]
        self.base = base
        self.resting.discard(tenant_id)

    def __getitem__(self, name: str) -> Any:
        if name not in self.mine:
            if self.reading and PARTS[name].shared_with_reads:
                return self.base[name]
            self.mine[name] = PARTS[name].own(self.base[name])
        return self.mine[name]

    def __setitem__(self, name: str, value: Any) -> None:
        self.mine[name] = value

    def peek(self, name: str) -> Any:
        """Only to look at: with what this request has changed, but without a copy if it has none yet."""
        return self.mine.get(name, self.base[name])

    def changes(self, refused: bool = False) -> Changes:
        return differences(self.base, self.mine, refused)

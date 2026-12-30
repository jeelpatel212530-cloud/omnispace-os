"""
Old records leave the daily data, so the app stays as fast in its fifth year as in its first week.

Every worker holds the daily data in memory. Once a day, classes, repairs, visitor passes and guest codes
that are long over move from there into a table of their own (omnispace_archive). The institution's staff
can still search them and download them, and its admin sets how long they are kept before they are deleted.
"""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Iterator, List, NamedTuple, Optional, Tuple

from backend.core import OPEN_TICKET_STATES, OmniSpaceStore, campus_timezone, parse_iso, utc_now

BATCH = 1000  # moved in one step. Between two steps, everyone else's changes get their turn
SHORTEST_DAYS, LONGEST_DAYS = 90, 3650


class Kind(NamedTuple):
    title: str
    over_since: Callable[[Dict[str, Any]], Optional[str]]  # when a record was over, None while it is not
    leaves_after_days: int  # how long a finished record stays in the daily data
    keep_days: int  # how long it is kept altogether, unless the institution chose otherwise
    columns: Dict[str, str]  # field -> heading in the spreadsheet
    private: bool = False  # not among the older records that the staff can search; only backend/attendance.py reads it


KINDS: Dict[str, Kind] = {
    "schedules": Kind("Past classes", lambda c: c["end_time"], 30, 1095, {
        "course_or_dept_code": "Class", "room": "Room", "start_time": "Start", "end_time": "End", "status": "Status", "attendee_count": "People"}),
    "work_orders": Kind("Finished repairs", lambda w: None if w["status"] in OPEN_TICKET_STATES else w.get("resolved_at") or w["created_at"], 90, 1095, {
        "ticket_id": "Ticket", "room": "Room", "description": "Problem", "status": "Status", "created_at": "Reported", "resolved_at": "Resolved"}),
    "gatepasses": Kind("Past visitor passes", lambda p: p["valid_until"], 30, 180, {
        "visitor_badge_ref": "Visitor", "host_label": "Host", "pass_type": "Type", "room": "Room", "checked_in_at": "In", "checked_out_at": "Out", "status": "Status"}),
    "guest_tokens": Kind("Expired guest codes", lambda g: g["expires_at"], 30, 180, {
        "label": "For", "created_at": "Made", "expires_at": "Expired"}),
    "attendance_records": Kind("Attendance of students", lambda r: r["end_time"], 30, 1095, {}, private=True),
    "staff_days": Kind("Attendance of staff", lambda d: d["over_at"], 30, 1095, {}, private=True),
}
OPEN_KINDS = {name: kind for name, kind in KINDS.items() if not kind.private}


def _utc(moment: datetime) -> str:
    """Always written the same way, so that texts sort like times."""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _over_before(kind: Kind, record: Dict[str, Any], limit: datetime) -> bool:
    since = kind.over_since(record)
    return bool(since) and parse_iso(since) < limit


def keep_days(org: Dict[str, Any]) -> Dict[str, int]:
    chosen = org.get("keep_days", {})
    return {name: chosen.get(name, kind.keep_days) for name, kind in OPEN_KINDS.items()}


def set_keep_days(org: Dict[str, Any], wanted: Dict[str, int]) -> Dict[str, int]:
    for name, days in wanted.items():
        if name not in OPEN_KINDS:
            raise ValueError(f"There are no records called '{name}'.")
        if not SHORTEST_DAYS <= days <= LONGEST_DAYS:
            raise ValueError(f"Choose between {SHORTEST_DAYS} days and {LONGEST_DAYS // 365} years.")
    org["keep_days"] = {**org.get("keep_days", {}), **wanted}
    return keep_days(org)


# ------------------------------------------------------------------
# Once a day
# ------------------------------------------------------------------
def move_old(persistence: Any, store: OmniSpaceStore) -> int:
    """Move what is long over out of the daily data, and delete what is past its time. Returns how many moved."""
    persistence.refresh(store)
    moved, now = 0, utc_now()
    for tenant_id, org in store.organizations.items():
        limits = {name: now - timedelta(days=kind.leaves_after_days) for name, kind in KINDS.items()}
        with persistence.looking(store, tenant_id):
            old = [
                (name, record_id) for name, kind in KINDS.items() for record_id, record in store.peek(name).items()
                if record["tenant_id"] == tenant_id and _over_before(kind, record, limits[name])
            ]
        for n in range(0, len(old), BATCH):
            with persistence.change(store, tenant_id):
                rows = []
                for name, record_id in old[n:n + BATCH]:
                    record = getattr(store, name).get(record_id)
                    if record and _over_before(KINDS[name], record, limits[name]):  # it can have changed since
                        space_id = record.get("space_id") or record.get("destination_space_id")
                        record["room"] = store.spaces.get(space_id, {}).get("code") or record.get("space_code") or space_id
                        rows.append((name, record_id, json.dumps(record, ensure_ascii=False), _utc(parse_iso(KINDS[name].over_since(record)))))
                        del getattr(store, name)[record_id]
                persistence.add_to_archive(tenant_id, rows)
            moved += len(rows)
        private = store.attendance_settings.get(tenant_id, {}).get("keep_days", 1095)  # set under Attendance
        for name, days in {**keep_days(org), **{name: private for name, kind in KINDS.items() if kind.private}}.items():
            persistence.delete_from_archive(tenant_id, name, _utc(now - timedelta(days=days)))
    return moved


# ------------------------------------------------------------------
# Finding them again
# ------------------------------------------------------------------
def _kind(name: str) -> Kind:
    if name not in OPEN_KINDS:
        raise ValueError(f"Choose one of: {', '.join(OPEN_KINDS)}.")
    return KINDS[name]


def find(persistence: Any, tenant_id: str, name: str, search: str = "", before: str = "", limit: int = 50) -> Dict[str, Any]:
    """One page, newest first. `next` is the `before` of the page after it."""
    kind = _kind(name)
    after: Tuple[str, str] = tuple(before.partition("|")[::2]) if before else ("", "")  # type: ignore[assignment]
    rows = persistence.read_archive(tenant_id, name, search.strip(), after, limit + 1)
    page = rows[:limit]
    return {
        "kind": name, "title": kind.title, "total": persistence.count_archive(tenant_id, name, search.strip()),
        "records": [record for _, _, record in page],
        "next": f"{page[-1][0]}|{page[-1][1]}" if len(rows) > limit else None,
    }


def spreadsheet(persistence: Any, org: Dict[str, Any], name: str) -> str:
    """All of them as CSV, with times on the campus clock."""
    kind, zone = _kind(name), campus_timezone(org)

    def cell(field: str, value: Any) -> Any:
        if value and (field.endswith("_at") or field.endswith("_time")):
            return parse_iso(value).astimezone(zone).strftime("%Y-%m-%d %H:%M")
        # A spreadsheet runs text that begins like this as a formula.
        return f"'{value}" if isinstance(value, str) and value[:1] in "=+-@\t\r" and value else value

    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(kind.columns.values())
    for record in _all(persistence, org["tenant_id"], name):
        writer.writerow([cell(field, record.get(field)) for field in kind.columns])
    return out.getvalue()


def _all(persistence: Any, tenant_id: str, name: str) -> Iterator[Dict[str, Any]]:
    after = ("", "")
    while True:
        rows: List[Tuple[str, str, Dict[str, Any]]] = persistence.read_archive(tenant_id, name, "", after, BATCH)
        yield from (record for _, _, record in rows)
        if len(rows) < BATCH:
            return
        after = rows[-1][:2]

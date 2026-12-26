"""
The data an institution already has, connected: a file, a Google Sheet or web link, a database, or a program inside the campus.

`look` shows the tables, `preview` what would happen, `connect` imports and remembers the source, and `run_due` reads
it again. When that would cancel surprisingly much, what was read is kept (`waiting`) until the admin has said yes to exactly
that. Reading is in backend/source_reader.py, importing in SanitizedETLWorker and SpatialAIEngine. The rules are in
docs/connect_your_data.md.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import urllib.error
import urllib.request
import uuid
import zlib
from datetime import timedelta
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from backend import outbound, source_reader
from backend.core import (
    HARD_EXCLUDED_SPACE_TYPES,
    MAX_CAPACITY,
    OmniSpaceStore,
    PermissionDeniedError,
    TenantIsolationError,
    campus_when,
    iso_now,
    parse_iso,
    utc_now,
)
from backend.engines import SanitizedETLWorker, rooms_by_code
from backend.source_reader import SourceProblem, Table
from backend.spatial_ai import SpatialAIEngine, resolve_floor_level
from backend.tenant_vault import TenantVaultEngine

LARGEST_FILE = 15_000_000
MOST_SOURCES = 20
MOST_TABLES_SHOWN = 300
MAY_CANCEL = 3  # reading by itself stops and asks when it would cancel more than one in three coming classes of a source
SHEET = re.compile(r"^https://docs\.google\.com/spreadsheets/d/([\w-]+)")


class _Loaded:
    """The tables of a file, with the same use as an open database."""

    def __init__(self, tables: List[Table]) -> None:
        self._tables = tables

    def __enter__(self) -> "_Loaded":
        return self

    def __exit__(self, *_: Any) -> None:
        pass

    def tables(self) -> List[Table]:
        return self._tables

    def read(self, name: str, columns: Sequence[str]) -> Table:
        found = next((t for t in self._tables if t.name == name), None)
        if found is None:
            raise SourceProblem(f"There is no table or sheet '{name}' any more.")
        source_reader.check_columns({c: c for c in columns}, found.columns)
        return found


class DataSources:
    def __init__(
        self, store: OmniSpaceStore, vault: TenantVaultEngine, timetable: SanitizedETLWorker, campus: SpatialAIEngine,
        tell: Callable[[str, str, str], Any],
    ) -> None:
        self.store, self.vault, self.timetable, self.campus = store, vault, timetable, campus
        self.tell = tell  # (institution, title, message) to the people who get messages

    # -- where the data is -------------------------------------------------
    def _open(self, tenant_id: str, given: Dict[str, Any]) -> Any:
        kind = given.get("kind")
        if kind == "SAVED":
            source = self.store.get_by_tenant(self.store.data_sources, tenant_id, given.get("source_id") or "")
            secret = self.vault.decrypt_tenant_json(tenant_id, source["secret"]) if source.get("secret") else {}
            return self._open(tenant_id, {**source["place"], **secret, "kind": source["kind"]})
        if kind == "FILE":
            return _Loaded(source_reader.tables_of_file(given.get("file_name") or "file", _bytes(given.get("file_base64") or "")))
        if kind == "WEB":
            return _Loaded(source_reader.tables_of_file(*_download(given.get("url") or "")))
        if kind == "CAMPUS_PROGRAM":
            raise SourceProblem("The program on the campus sends this data itself. Nothing can be read from here.")
        own = outbound.own_server()
        return source_reader.open_database(
            str(kind), given.get("host") or "", given.get("database") or "", given.get("user") or "", given.get("password") or "",
            int(given.get("port") or 0), own_certificate=bool(given.get("own_certificate")), plain=own, address_of=outbound.address_of)

    # -- step by step ------------------------------------------------------
    def look(self, tenant_id: str, what: str, given: Dict[str, Any]) -> Dict[str, Any]:
        """The tables, the fitting ones first, each with a suggestion which column is what."""
        with self._open(tenant_id, given) as source:
            tables = source.tables()
            shown = source_reader.best_first(tables, what)[:MOST_TABLES_SHOWN]
            many = source_reader.together(tables) if isinstance(source, _Loaded) and what == "TIMETABLE" else []
            all_of_them = [{
                "name": source_reader.ALL_SHEETS, "sheets": [t.name for t in many], "grid": many[0].grid, "suggested": _suggested(many[0], what), "links": {},
                "columns": [{"name": c, "personal": source_reader.about_people(c)} for c in many[0].columns],
            }] if many else []
            return {
                "count": len(tables),
                "tables": all_of_them + [{
                    "name": t.name,
                    "grid": t.grid,
                    "columns": [{"name": c, "personal": source_reader.about_people(c)} for c in t.columns],
                    "suggested": _suggested(t, what),
                    "links": source_reader.links(t, tables) if what == "TIMETABLE" else {},
                } for t in shown],
            }

    def preview(self, tenant_id: str, given: Dict[str, Any], plan: Dict[str, Any]) -> Dict[str, Any]:
        """What `connect` would do. A connected source begins empty; only a file replaces what an earlier file said."""
        lines, notes = self._read(tenant_id, given, plan)
        return {**self._import(tenant_id, plan, lines, apply=False, source_id="" if given.get("kind") == "FILE" else "new"), "notes": notes}

    def connect(self, tenant_id: str, name: str, given: Dict[str, Any], plan: Dict[str, Any], every_hours: int, by: Optional[str]) -> Dict[str, Any]:
        """Import it, and remember it unless it is a file, which is read once."""
        if given.get("kind") == "FILE":
            lines, notes = self._read(tenant_id, given, plan)
            return {"source": None, "result": {**self._import(tenant_id, plan, lines, apply=True, by=by), "notes": notes}}
        if sum(s["tenant_id"] == tenant_id for s in self.store.data_sources.values()) >= MOST_SOURCES:
            raise ValueError(f"At most {MOST_SOURCES} sources can be connected. Stop one that is no longer needed.")
        if given.get("kind") == "SAVED":  # the same login for something else
            old = self.store.get_by_tenant(self.store.data_sources, tenant_id, given.get("source_id") or "")
            kind, place, secret = old["kind"], dict(old["place"]), old.get("secret")
        else:
            kind = given["kind"]
            place = {k: given[k] for k in ("url", "host", "port", "database", "user", "own_certificate") if given.get(k)}
            secret = self.vault.encrypt_tenant_json(tenant_id, {"password": given["password"]}, "data_source") if given.get("password") else None
        source_id = f"src-{uuid.uuid4().hex[:10]}"
        source = {
            "source_id": source_id, "tenant_id": tenant_id, "name": name.strip() or "Our data", "kind": kind, "place": place, "secret": secret, "plan": plan,
            "every_hours": every_hours, "state": "WAITING_FOR_DATA", "problem": "", "failures": 0, "last_read_at": None, "last_result": None,
            "next_read_at": None, "created_at": iso_now(), "created_by": by, "waiting": None,
        }
        result = None
        if kind != "CAMPUS_PROGRAM":
            lines, notes = self._read(tenant_id, given, plan)
            result = {**self._take(source, lines, ask=False), "notes": notes}
        self.store.data_sources[source_id] = source
        self.store.emit_event(tenant_id, "DATA_SOURCE_CONNECTED", {"name": source["name"], "kind": kind})
        return {"source": self._shown(source), "result": result}

    def read_again(self, tenant_id: str, source_id: str, anyway: bool = False, change: Optional[str] = None) -> Dict[str, Any]:
        """
        `anyway`: yes to what is waiting. Exactly that is imported, whatever the source says by now. `change` is the id of
        what the admin was shown; if something else is waiting, it is not a yes to that, so it is shown again.
        """
        source = self.store.get_by_tenant(self.store.data_sources, tenant_id, source_id)
        waiting, notes = source.get("waiting"), []
        if waiting and anyway and change in (None, waiting["id"]):
            result = self._take(source, unpacked(waiting["lines"]), ask=False)
        elif waiting and source["kind"] == "CAMPUS_PROGRAM":  # it cannot be asked from here, but what it sent is still there
            result = self._import(tenant_id, source["plan"], unpacked(waiting["lines"]), apply=False, source_id=source_id)
        else:
            lines, notes = self._read(tenant_id, {"kind": "SAVED", "source_id": source_id}, source["plan"])
            result = self._take(source, lines)
        return {"result": {**result, "notes": notes}, "source": self._shown(source)}

    def received(self, tenant_id: str, source_id: str, lines: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Lines from the program inside the campus."""
        source = self.store.get_by_tenant(self.store.data_sources, tenant_id, source_id)
        if source["kind"] != "CAMPUS_PROGRAM":
            raise ValueError("This source is not one that the campus program sends.")
        result = self._take(source, lines)
        return {"state": source["state"], "problem": source["problem"], "lines": len(lines), "left_out": [a for a in result["anomalies_flagged"] if a["left_out"]][:50]}

    def change(self, tenant_id: str, source_id: str, every_hours: int) -> Dict[str, Any]:
        source = self.store.get_by_tenant(self.store.data_sources, tenant_id, source_id)
        source["every_hours"] = every_hours
        source["next_read_at"] = _in_hours(every_hours) if every_hours and source["kind"] != "CAMPUS_PROGRAM" else None
        return self._shown(source)

    def stop(self, tenant_id: str, source_id: str) -> Dict[str, Any]:
        """Forget the connection and its password. What was imported stays."""
        source = self.store.get_by_tenant(self.store.data_sources, tenant_id, source_id)
        del self.store.data_sources[source_id]
        self.store.emit_event(tenant_id, "DATA_SOURCE_STOPPED", {"name": source["name"]})
        return {"stopped": source_id}

    def listed(self, tenant_id: str) -> Dict[str, Any]:
        self.store._assert_tenant(tenant_id)
        return {"sources": [self._shown(s) for s in self.store.data_sources.values() if s["tenant_id"] == tenant_id]}

    @staticmethod
    def _shown(source: Dict[str, Any]) -> Dict[str, Any]:
        waiting = source.get("waiting")
        return {
            **{k: v for k, v in source.items() if k != "secret"}, "password_saved": bool(source.get("secret")),
            "waiting": {k: waiting[k] for k in ("id", "since")} if waiting else None,
        }

    # -- by itself -----------------------------------------------------------
    def run_due(self, persistence: Any) -> Dict[str, int]:
        """Read every source whose time has come. Asking the source happens without keeping anybody else waiting."""
        persistence.refresh(self.store)
        due = [
            (s["tenant_id"], s["source_id"]) for s in self.store.data_sources.values()
            if s["next_read_at"] and s["state"] != "WAITING_FOR_YOU" and parse_iso(s["next_read_at"]) <= utc_now()
        ]
        failed = 0
        for tenant_id, source_id in due:
            try:
                lines, _ = self._read(tenant_id, {"kind": "SAVED", "source_id": source_id}, self.store.data_sources[source_id]["plan"])
                with persistence.change(self.store, tenant_id):  # all of it is saved, or nothing
                    if source_id in self.store.data_sources:  # not stopped in the meantime
                        self._take(self.store.data_sources[source_id], lines)
                continue
            except (ValueError, TenantIsolationError, PermissionDeniedError) as exc:
                problem = str(exc)
            except Exception as exc:  # whatever it is, the other sources still get their turn
                problem = f"It could not be read ({type(exc).__name__})."
            with persistence.change(self.store, tenant_id):
                source = self.store.data_sources.get(source_id)
                if source is None:
                    continue
                failed += 1
                source["failures"] += 1
                source.update(state="FAILED", problem=problem, next_read_at=_in_hours(min(source["every_hours"], 2 ** source["failures"])))
                if source["failures"] == 3:  # once, and not for a short break
                    self._needs_you(source)
        return {"due": len(due), "failed": failed}

    # -- inside ----------------------------------------------------------------
    def _read(self, tenant_id: str, given: Dict[str, Any], plan: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[str]]:
        columns = {meaning: column for meaning, column in plan["columns"].items() if column}
        with self._open(tenant_id, given) as source:
            if plan["what"] == "ROOMS":
                return source_reader.room_lines(source.read(plan["table"], list(columns.values())), columns), []
            names = {}
            for meaning, column in columns.items():
                link = (plan.get("links") or {}).get(column)
                if link:
                    rows = source.read(link["table"], [link["key"], link["text"]])
                    key, text = rows.columns.index(link["key"]), rows.columns.index(link["text"])
                    names[meaning] = {source_reader.text_of(row[key]): source_reader.text_of(row[text]) for row in rows.rows if len(row) > max(key, text)}
            more = {
                "rooms": [s["code"] for s in self.store.spaces.values() if s["tenant_id"] == tenant_id], "periods": plan.get("periods"),
                "first_day_number": plan.get("first_day_number") or "MONDAY_1", "names": names}
            if plan["table"] == source_reader.ALL_SHEETS:
                sheets = source_reader.together(source.tables())
                if not sheets:
                    raise SourceProblem("There are no longer several sheets of the same kind in it. Please choose the sheet.")
                return source_reader.lines_together([source.read(t.name, list(columns.values())) for t in sheets], columns, **more)
            return source_reader.timetable_lines(source.read(plan["table"], list(columns.values())), columns, **more)

    def _import(
        self, tenant_id: str, plan: Dict[str, Any], lines: List[Dict[str, Any]], *, apply: bool, by: Optional[str] = None, source_id: str = "",
        may_be_empty: bool = False,
    ) -> Dict[str, Any]:
        if plan["what"] == "ROOMS":
            return self._import_rooms(tenant_id, lines, apply)
        first, last = plan.get("first_day"), plan.get("last_day")
        dates = sorted(x["date"] for x in lines if re.fullmatch(r"\d{4}-\d{2}-\d{2}", x.get("date") or ""))
        if not (first and last) and dates and not any("day" in x for x in lines):  # every line says its own day
            first, last = max(dates[0], utc_now().date().isoformat()), dates[-1]
            last = max(first, min(last, (utc_now().date() + timedelta(days=360)).isoformat()))
        elif not (first and last) and not lines:
            first = last = utc_now().date().isoformat()
        missing = [] if lines or may_be_empty else ["any line with a class"]
        return self.timetable.import_lines(
            tenant_id, [{"room_code": "", **line} for line in lines], first, last, apply=apply and not missing, created_by=by, missing=missing,
            source=f"source:{source_id}" if source_id else SanitizedETLWorker.SOURCE, whole=bool(source_id))

    def _take(self, source: Dict[str, Any], lines: List[Dict[str, Any]], ask: bool = True) -> Dict[str, Any]:
        """Import what was read. If that would cancel surprisingly much, keep it and `ask` first."""
        tenant_id, plan = source["tenant_id"], source["plan"]
        details = {"by": source["created_by"], "source_id": source["source_id"], "may_be_empty": bool(source.get("last_result"))}
        source.update(last_read_at=iso_now(), failures=0, next_read_at=_in_hours(source["every_hours"]) if source["every_hours"] and source["kind"] != "CAMPUS_PROGRAM" else None)
        if plan["what"] == "TIMETABLE" and ask:
            before = self._import(tenant_id, plan, lines, apply=False, **details)
            gone, had = before["classes_to_cancel"], before["classes_from_here"]
            if gone * MAY_CANCEL > had:
                self._wait_for_a_yes(source, lines, before)
                return before
        result = self._import(tenant_id, plan, lines, apply=True, **details)
        source.update(state="OK", problem="", waiting=None, last_result={
            k: result[k] for k in ("rows_processed", "classes_to_add", "already_there", "classes_to_change", "classes_to_cancel", "rooms_to_add", "rooms_to_change", "buildings_to_add") if k in result
        } | {"left_out": sum(a["left_out"] for a in result["anomalies_flagged"])})
        if ask and result.get("over_bookings"):  # nobody is looking when it is read by itself, so say it
            source["problem"] = "The new timetable needs a room that somebody else has booked: " + "; ".join(
                f"{o['room_code']}, {' and '.join(o['classes'])}, first {campus_when(o['first_time'], o['first_time'], self.store.organizations[tenant_id]).partition(' to ')[0]}" for o in result["over_bookings"][:5]
            ) + ". Please move or cancel one of them."
            self._needs_you(source)
        return result

    def _wait_for_a_yes(self, source: Dict[str, Any], lines: List[Dict[str, Any]], before: Dict[str, Any]) -> None:
        gone, had, new = before["classes_to_cancel"], before["classes_from_here"], before["classes_to_add"]
        which = [f"{c['course']} in {c['room_code']} ({plural_times(c['times'])})" for c in before["to_cancel"][:5]]
        which += ["and others"] if len(before["to_cancel"]) > 5 else []
        source.update(state="WAITING_FOR_YOU", problem=(
            (f"{source['name']} is empty now: all {had} coming classes from it would be cancelled" if not lines
             else f"{source['name']} now has much less in it: {gone} of its {had} coming classes would be cancelled")
            + f": {', '.join(which)}." + (f" {new} would be added." if new else "") + " Nothing was changed yet."))
        packed = _packed(lines)
        known, this = source.get("waiting"), hashlib.sha256(packed.encode()).hexdigest()[:16]
        if not known or known["id"] != this:  # the same thing again is no news
            source["waiting"] = {"id": this, "since": iso_now(), "lines": packed}
            self._needs_you(source)

    def _needs_you(self, source: Dict[str, Any]) -> None:
        self.store.emit_event(source["tenant_id"], "DATA_SOURCE_NEEDS_YOU", {"name": source["name"], "problem": source["problem"]})
        self.tell(source["tenant_id"], f"{source['name']} needs you", source["problem"])

    def _import_rooms(self, tenant_id: str, lines: List[Dict[str, Any]], apply: bool) -> Dict[str, Any]:
        """Add new rooms and buildings, change what is different. Rooms that are not in the list stay as they are."""
        self.store._assert_tenant(tenant_id)
        buildings = {b["name"].strip().lower(): b for b in self.store.buildings.values() if b["tenant_id"] == tenant_id}
        room_called = rooms_by_code(s for s in self.store.spaces.values() if s["tenant_id"] == tenant_id)
        flagged: List[Dict[str, Any]] = []
        new_buildings: Dict[str, str] = {}
        added, changed, same, seen = [], [], 0, set()

        def flag(line: Dict[str, Any], detail: str, left_out: bool = True) -> None:
            flagged.append({"line": line["line"], "type": "ROOM", "detail": detail, "left_out": left_out})

        for line in lines:
            code, building = line["code"].upper(), " ".join((line["building"] or "").split())
            old = room_called(code)
            if old and old["code"].upper() != code:
                flag(line, f"'{line['code']}' was taken for room {old['code']}, which is already here.", left_out=False)
                code = old["code"].upper()
            if not code or not (building or old or len(buildings) == 1):
                flag(line, "It has no code." if not code else f"It does not say in which building {code} is.")
                continue
            if code in seen:
                flag(line, f"{code} is already on another line.")
                continue
            seats, level, kind = line["capacity"], line["floor"], line.get("type")
            if seats is None and not old:
                flag(line, f"{code}: the number of seats is missing or is not a number.")
                continue
            if seats is not None and not 1 <= seats <= MAX_CAPACITY:
                flag(line, f"{code}: it cannot have {seats} seats. The number must be between 1 and {MAX_CAPACITY}.")
                continue
            if level is not None and level > self.campus.MOST_FLOORS:
                flag(line, f"{code}: there is no floor {level}. The highest is {self.campus.MOST_FLOORS}.")
                continue
            if line.get("floor_text"):
                flag(line, f"{code}: the floor '{line['floor_text']}' is not clear, so {'it stays on the floor where it is' if old else 'it was put on the first floor'}.", left_out=False)
            seen.add(code)
            home = buildings.get(building.lower()) if building else None
            if building and home is None:
                new_buildings.setdefault(building.lower(), building)
                if apply:
                    home = buildings[building.lower()] = self.campus.add_building("CENTRAL_ADMIN", tenant_id, tenant_id, building, 1)["building"]
            if old:  # only what the list says, and only where it is different
                if kind == "lab":
                    kind = None if old["type"].endswith("lab") else "wet_lab"
                if kind and old["type"] in HARD_EXCLUDED_SPACE_TYPES and kind not in HARD_EXCLUDED_SPACE_TYPES:
                    flag(line, f"{code} is protected here ({old['type'].replace('_', ' ')}), and the list calls it a {kind.replace('_', ' ')}. "
                               "That was not taken over. If the list is right, change it by hand.", left_out=False)
                    kind = None
                here = {
                    "name": old["name"], "capacity": old["capacity"], "building_id": old["building_id"], "space_type": old["type"],
                    "floor_number": resolve_floor_level(self.store.floors.get(old["floor_id"], {})),
                }
                said = {
                    "name": line["name"] or None, "capacity": seats, "building_id": home["building_id"] if home else "new" if building else None,
                    "space_type": kind, "floor_number": level,
                }
                wanted = {k: v for k, v in said.items() if v is not None and v != here[k]}
                if not wanted:
                    same += 1
                    continue
                changed.append(code)
                if apply:
                    self.campus.edit_unit("CENTRAL_ADMIN", tenant_id, tenant_id, old["space_id"], wanted)
                continue
            added.append(code)
            if apply:
                home = home or next(iter(buildings.values()))
                self.campus.add_architectural_unit(
                    "CENTRAL_ADMIN", tenant_id, tenant_id, home["building_id"], 1 if level is None else level, code, line["name"] or code,
                    space_type={None: "classroom", "lab": "wet_lab"}.get(kind, kind), capacity=seats)  # an unknown lab is protected, to be careful
        return {
            "rows_processed": len(lines), "anomalies_flagged": flagged, "applied": apply, "rooms_to_add": len(added), "rooms_to_change": len(changed),
            "already_there": same, "buildings_to_add": len(new_buildings), "new_buildings": list(new_buildings.values())[:50],
        }


def _suggested(table: Table, what: str) -> Dict[str, str]:
    if table.grid:
        return {"course_code": "class", "day": "day", "start_time": "from", "end_time": "to"} if what == "TIMETABLE" else {}
    return source_reader.guess(table.columns, what)


def _packed(lines: List[Dict[str, Any]]) -> str:
    """Small enough to keep, and without anything private, like the timetable itself."""
    clean = [{k: SanitizedETLWorker.hide_private(v)[0] if isinstance(v, str) else v for k, v in line.items()} for line in lines]
    return base64.b64encode(zlib.compress(json.dumps(clean, sort_keys=True).encode())).decode()


def unpacked(text: str) -> List[Dict[str, Any]]:
    return list(json.loads(zlib.decompress(base64.b64decode(text))))


def plural_times(count: int) -> str:
    return "once" if count == 1 else f"{count} times"


def _in_hours(hours: float) -> str:
    return (utc_now() + timedelta(hours=hours)).isoformat()


def _bytes(text: str) -> bytes:
    try:
        data = base64.b64decode(text.partition(",")[2] if text.startswith("data:") else text, validate=False)
    except ValueError:
        raise SourceProblem("The file did not arrive completely. Please choose it again.") from None
    if len(data) > LARGEST_FILE:
        raise SourceProblem("This file is too large. At most 15 MB can be read.")
    return data


def _download(url: str) -> Tuple[str, bytes]:
    """The file behind a link. A Google Sheet is fetched as an Excel file with all its tabs."""
    url = url.strip()
    if not url.startswith("https://"):
        raise SourceProblem("Please enter the whole address. It starts with https://.")
    sheet = SHEET.match(url)
    if sheet:
        url = f"https://docs.google.com/spreadsheets/d/{sheet[1]}/export?format=xlsx"
    closed = (
        "This sheet is not open for OmniSpace. In Google Sheets choose Share, then 'Anyone with the link' as Viewer." if sheet
        else "There is a web page behind this address, not a file. It must open an Excel or CSV file without signing in.")
    try:
        answer = outbound.urlopen(urllib.request.Request(url, headers={"User-Agent": "OmniSpace"}), timeout=20)
        try:
            data, kind = answer.read(LARGEST_FILE + 1), str(answer.headers.get("Content-Type") or "")
        finally:
            answer.close()
    except urllib.error.HTTPError as exc:
        raise SourceProblem(closed if exc.code in (401, 403, 404) else f"The address answers with an error ({exc.code}).") from exc
    except OSError as exc:
        raise SourceProblem("The address does not answer. Please check it.") from exc
    if len(data) > LARGEST_FILE:
        raise SourceProblem("This file is too large. At most 15 MB can be read.")
    if "html" in kind.lower():
        raise SourceProblem(closed)
    name = "sheet" if sheet else url.split("?")[0].rstrip("/").rpartition("/")[2] or "file.csv"
    return name, data

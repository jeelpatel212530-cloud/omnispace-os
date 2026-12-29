"""
What the rooms will be needed for: the past weeks added up, a forecast with a range, and "what if".

Every finished week is added up once (`_week`) and kept, so that nobody has to read years of classes for a forecast. Only numbers are
kept, nothing about a person. The forecast itself is backend/forecast.py: tried on the past, and no better than it says.
Each week the forecast for the next one is written down. When that week is over, it is compared with what happened (`kept_its_word`).
If it lies outside its range too often, the page says that the forecast cannot be trusted at the moment.

"What if" is not a forecast. It is counting: the classes of one week, with more students or fewer rooms, against the seats. It leaves
out equipment and ways, so what it finds missing is the least that is missing.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta
from itertools import zip_longest
from time import monotonic
from typing import Any, Dict, Iterable, List, Optional, Tuple

from backend.allocation import people_in, special_kind
from backend.core import LEISURE_SPACE_TYPES, OmniSpaceStore, campus_timezone, class_title, for_teaching, iso_now, parse_iso, utc_now
from backend.days_off import names_on
from backend.exams import _key, groups_in
from backend.forecast import VERSION, forecast

WEEKS_BACK, WEEKS_AHEAD, KEEP_WORDS = 52, 6, 60
SECONDS = 4.0  # for one count of a week: somebody is waiting
FEWEST_CHECKS = 6  # finished weeks before anything is said about how good the forecasts were
MEASURES = {
    "hours": "Hours that rooms are booked, on a day with classes",
    "peak": "Most rooms in use at the same moment",
    "empty": "Booked hours in which the sensors saw nobody, of 100",
}
WEEK = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MOST_NEW_ROOMS, MOST_CLASSES_SHOWN = 200, 30


class CannotLookAhead(ValueError):
    """Said in plain words, for the person who asked."""


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _most_at_once(times: Iterable[Tuple[datetime, datetime]]) -> int:
    steps = sorted(step for start, end in times for step in ((start, 1), (end, -1)))  # who leaves at ten goes before who comes at ten
    most = now = 0
    for _, change in steps:
        now += change
        most = max(most, now)
    return most


def _without(classes: List[Tuple[datetime, datetime, int]], rooms: List[int], give_up_at: float) -> Tuple[List[int], bool]:
    """
    The fewest classes (start, end, students) that get no room, when each class keeps one room from its start to its end, and whether
    it is certain that no other way of giving the rooms (seats) out serves more. All of one kind of room.
    """
    order = sorted(range(len(classes)), key=lambda n: (classes[n][0], -classes[n][2]))
    until: List[List[Any]] = [[seats, None] for seats in sorted(rooms)]  # first simply one after the other: mostly that is enough
    given: Dict[int, int] = {}
    for n in order:
        start, end, students = classes[n]
        room = next((r for r in until if r[0] >= students and (r[1] is None or r[1] <= start)), None)
        if room:
            room[1], given[n] = end, room[0]
    left = [n for n in range(len(classes)) if n not in given]
    if not left:
        return [], True
    from ortools.sat.python import cp_model  # takes a second to load

    model, count = cp_model.CpModel(), Counter(rooms)
    in_room = {(n, seats): model.new_bool_var("") for n in range(len(classes)) for seats in count if seats >= classes[n][2]}
    for n in range(len(classes)):
        model.add_at_most_one(in_room[n, seats] for seats in count if (n, seats) in in_room)
    for moment in {start for start, _, _ in classes}:  # rooms with the same number of seats are as good as each other
        on = [n for n, (start, end, _) in enumerate(classes) if start <= moment < end]
        for seats, there in count.items():
            some = [in_room[n, seats] for n in on if (n, seats) in in_room]
            if len(some) > there:
                model.add(sum(some) <= there)
    most = sum(students for _, _, students in classes) + 1  # as many classes as possible, then as many students
    model.maximize(sum((most + classes[n][2]) * var for (n, _), var in in_room.items()))
    for (n, seats), var in in_room.items():
        model.add_hint(var, given.get(n) == seats)
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max(0.2, give_up_at - monotonic())
    solver.parameters.num_workers = 4
    status = solver.solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return left, False
    served = {n for (n, _), var in in_room.items() if solver.value(var)}
    return [n for n in range(len(classes)) if n not in served], status == cp_model.OPTIMAL


class Foresight:
    def __init__(self, store: OmniSpaceStore, persistence: Any = None) -> None:
        self.store, self.persistence = store, persistence

    # ------------------------------------------------------------------
    # The past, week by week
    # ------------------------------------------------------------------
    def _span(self, tenant_id: str, monday: date) -> Tuple[datetime, datetime]:
        zone = campus_timezone(self.store.organizations.get(tenant_id))
        return datetime.combine(monday, time(), zone), datetime.combine(monday + timedelta(days=7), time(), zone)

    def _classes(self, tenant_id: str, monday: date) -> List[Dict[str, Any]]:
        start, end = self._span(tenant_id, monday)
        found = {ev["event_id"]: ev for ev in self.store.classes_between(tenant_id, start, end)}
        if self.persistence and start < utc_now() - timedelta(days=30):
            for ev in self.persistence.archived_about(tenant_id, "schedules", "", start, end + timedelta(days=1)):
                if parse_iso(ev["start_time"]) < end and parse_iso(ev["end_time"]) > start:
                    found.setdefault(ev["event_id"], ev)
        together: Dict[Tuple[str, ...], List[Dict[str, Any]]] = defaultdict(list)
        for ev in found.values():
            if ev["status"] == "ACTIVE":  # a lecture for two groups is two entries, but one room
                together[ev["space_id"], ev["start_time"], ev["end_time"], ev.get("sync_source") or ev["event_id"]].append(ev)
        lists = {_key(g["name"]): g["count"] for g in self.store.student_groups.values() if g["tenant_id"] == tenant_id}
        return [{**some[0], "attendee_count": self._people(some, lists)} for some in together.values()]

    def _people(self, some: List[Dict[str, Any]], lists: Dict[str, int]) -> int:
        """As the timetable says, or the lists of the groups. 0 when nobody knows."""
        return people_in(some) or sum(lists.get(_key(g), 0) for g in {g for ev in some for g in groups_in(ev.get("cohort_id"))})

    def _week(self, tenant_id: str, monday: date) -> Dict[str, Any]:
        org = self.store.organizations[tenant_id]
        zone = campus_timezone(org)
        begin, over = self._span(tenant_id, monday)
        hours: Counter[str] = Counter()
        times: Dict[str, List[Tuple[datetime, datetime]]] = defaultdict(list)
        days = set()
        classes = self._classes(tenant_id, monday)
        for ev in classes:
            start, end = max(parse_iso(ev["start_time"]), begin), min(parse_iso(ev["end_time"]), over)
            space = self.store.spaces.get(ev["space_id"], {})
            for scope in ("", f"b:{space.get('building_id', '')}", f"t:{space.get('type', '')}"):
                hours[scope] += (end - start).total_seconds() / 3600  # type: ignore[assignment]
                times[scope].append((start, end))
            day = start.astimezone(zone).date()
            if not names_on(org, day):
                days.add(day)
        return {
            "classes": len(classes), "days": len(days),
            "hours": {scope: round(n, 1) for scope, n in hours.items()}, "peak": {scope: _most_at_once(found) for scope, found in times.items()},
        }

    def _known(self, tenant_id: str) -> Dict[str, Any]:
        return self.store.foresight.get(tenant_id, {"weeks": {}, "said": []})

    def _weeks(self, tenant_id: str) -> Dict[str, Dict[str, Any]]:
        """The finished weeks by their Monday, oldest first, from the first one with a class. What is missing is added up now."""
        this = _monday(utc_now().astimezone(campus_timezone(self.store.organizations.get(tenant_id))).date())
        known = self._known(tenant_id)["weeks"]
        found: Dict[str, Dict[str, Any]] = {}
        for back in range(WEEKS_BACK, 0, -1):
            monday = this - timedelta(weeks=back)
            week = known.get(monday.isoformat()) or self._week(tenant_id, monday)
            if week["classes"] or found:
                found[monday.isoformat()] = week
        return found

    def _seen(self, tenant_id: str) -> Dict[str, Tuple[int, int]]:
        """Per week: how many booked hours of rooms with a sensor there were, and in how many of them nobody was seen."""
        since = (utc_now() - timedelta(weeks=WEEKS_BACK)).date().isoformat()
        rows = self.persistence.booked_and_empty(tenant_id, since) if self.persistence else []
        found: Dict[str, Tuple[int, int]] = {}
        for day, booked, empty in rows:
            monday = _monday(date.fromisoformat(day)).isoformat()
            before = found.get(monday, (0, 0))
            found[monday] = (before[0] + booked, before[1] + empty)
        return found

    def _row(self, tenant_id: str, measure: str, scope: str, weeks: Dict[str, Dict[str, Any]]) -> List[Tuple[str, float]]:
        """The numbers to forecast. A week without classes, like a break, says nothing about a week with classes."""
        if measure == "empty":
            seen = self._seen(tenant_id)
            return [(monday, round(100 * seen[monday][1] / seen[monday][0], 1)) for monday in weeks if seen.get(monday, (0, 0))[0] >= 20]
        if measure == "peak":
            return [(monday, week["peak"].get(scope, 0)) for monday, week in weeks.items() if week["days"]]
        return [(monday, round(week["hours"].get(scope, 0) / week["days"], 1)) for monday, week in weeks.items() if week["days"]]

    # ------------------------------------------------------------------
    # The forecast, and whether earlier ones were right
    # ------------------------------------------------------------------
    def ahead(self, tenant_id: str, measure: str = "hours", scope: str = "") -> Dict[str, Any]:
        """`scope`: "" for the whole campus, "b:<building>" or "t:<type of room>"."""
        self._check(tenant_id, measure, scope)
        weeks = self._weeks(tenant_id)
        row = self._row(tenant_id, measure, scope, weeks)
        rooms = self._rooms(tenant_id, scope)
        comes = self._forecast(tenant_id, measure, scope, row)
        this = _monday(utc_now().astimezone(campus_timezone(self.store.organizations[tenant_id])).date())
        points = []
        for n, point in enumerate(comes.get("points", [])):
            monday = this + timedelta(weeks=n)
            booked = self._row(tenant_id, measure, scope, {monday.isoformat(): self._week(tenant_id, monday)}) if measure != "empty" else []
            points.append({"from": monday.isoformat(), "booked": booked[0][1] if booked else None, **point})
        return {
            "measure": measure, "title": MEASURES[measure], "scope": scope, "rooms": len(rooms),
            "points": [{"from": monday, "value": value} for monday, value in row],
            "forecast": {**comes, "points": points}, "word": self.kept_its_word(tenant_id, measure) if not scope else None,
            "scopes": self._scopes(tenant_id),
        }

    def _forecast(self, tenant_id: str, measure: str, scope: str, row: List[Tuple[str, float]]) -> Dict[str, Any]:
        """The one forecast there is, for the page and for what is written down. The method depends on how far it looks ahead, so both look equally far."""
        return forecast([value for _, value in row], WEEKS_AHEAD, 0, 0, 100 if measure == "empty" else len(self._rooms(tenant_id, scope)) if measure == "peak" else None)

    def _check(self, tenant_id: str, measure: str, scope: str) -> None:
        if measure not in MEASURES:
            raise CannotLookAhead(f"Choose one of: {', '.join(MEASURES)}.")
        if scope and scope not in {s["id"] for s in self._scopes(tenant_id)}:
            raise CannotLookAhead("This building or type of room does not exist (any more).")
        if scope and measure == "empty":
            raise CannotLookAhead("What the sensors saw is only added up for the whole campus.")

    def _rooms(self, tenant_id: str, scope: str = "") -> List[Dict[str, Any]]:
        return [s for s in self.store.spaces.values() if s["tenant_id"] == tenant_id and (not scope or scope in (f"b:{s['building_id']}", f"t:{s['type']}"))]

    def _scopes(self, tenant_id: str) -> List[Dict[str, str]]:
        rooms = self._rooms(tenant_id)
        return [{"id": "", "name": "The whole campus" + (", with courts and fields" if any(s["type"] in LEISURE_SPACE_TYPES for s in rooms) else "")}] + [
            {"id": f"b:{b['building_id']}", "name": b["name"]} for b in self.store.buildings.values() if b["tenant_id"] == tenant_id
        ] + [{"id": f"t:{kind}", "name": kind.replace("_", " ").capitalize()} for kind in sorted({s["type"] for s in rooms})]

    def every_week(self, tenant_id: str) -> Optional[Dict[str, Any]]:
        """What to keep: the finished weeks, and the forecast for this one if it was not made yet. None when there is nothing new."""
        weeks, known = self._weeks(tenant_id), self._known(tenant_id)
        this = _monday(utc_now().astimezone(campus_timezone(self.store.organizations[tenant_id])).date()).isoformat()
        said = list(known["said"])
        if weeks and not any(s["week"] == this for s in said):
            for measure in MEASURES:
                comes = self._forecast(tenant_id, measure, "", self._row(tenant_id, measure, "", weeks))
                if comes.get("points"):
                    said.append({"week": this, "measure": measure, "made": iso_now(), "method": comes["method"], "version": VERSION, "off": comes["off"], **comes["points"][0]})
        if weeks.keys() == known["weeks"].keys() and len(said) == len(known["said"]):
            return None
        return {"weeks": weeks, "said": said[-KEEP_WORDS * len(MEASURES):]}

    def kept_its_word(self, tenant_id: str, measure: str) -> Dict[str, Any]:
        """The forecasts that were written down, next to what happened."""
        happened = dict(self._row(tenant_id, measure, "", self._weeks(tenant_id)))
        checked = [{**s, "happened": happened[s["week"]], "held": s["low"] <= happened[s["week"]] <= s["high"]}
                   for s in self._known(tenant_id)["said"] if s["measure"] == measure and s["version"] == VERSION and s["week"] in happened]
        last = checked[-12:]
        held = sum(s["held"] for s in last)
        # Eight of ten should hold. "Drifted": so few that this would be a rare accident (below 5 %) if the ranges were right.
        chance = sum(math.comb(len(last), k) * 0.8 ** k * 0.2 ** (len(last) - k) for k in range(held + 1))
        enough = len(last) >= FEWEST_CHECKS
        return {"checked": len(last), "held": held, "enough": enough, "drifted": enough and chance < 0.05, "weeks": checked[-12:]}

    # ------------------------------------------------------------------
    # What if
    # ------------------------------------------------------------------
    def what_if(self, tenant_id: str, week: str, more_students: int, closed: List[str], new_rooms: List[Tuple[int, int]]) -> Dict[str, Any]:
        """`closed`: buildings or rooms by id. `new_rooms`: (how many, seats)."""
        if not -90 <= more_students <= 300:
            raise CannotLookAhead("Enter between 90 % fewer and 300 % more students.")
        if any(count < 1 or not 1 <= seats <= 5000 for count, seats in new_rooms) or sum(count for count, _ in new_rooms) > MOST_NEW_ROOMS:
            raise CannotLookAhead(f"New rooms need between 1 and 5000 seats, and there can be up to {MOST_NEW_ROOMS} of them.")
        try:
            monday = _monday(date.fromisoformat(week))
        except ValueError:
            raise CannotLookAhead("Choose a day of the week to look at.") from None
        rooms = self._rooms(tenant_id)
        unknown = set(closed) - {s["space_id"] for s in rooms} - {b["building_id"] for b in self.store.buildings.values() if b["tenant_id"] == tenant_id}
        if unknown:
            raise CannotLookAhead("One of the closed rooms or buildings does not exist (any more).")
        classes = sorted(self._classes(tenant_id, monday), key=lambda ev: (parse_iso(ev["start_time"]), ev["event_id"]))
        if not classes:
            raise CannotLookAhead(f"There are no classes in the week from {monday.isoformat()}. Choose a week of the term.")
        kinds = {s["space_id"]: special_kind(s) for s in rooms}
        shut = self.store.closed_rooms(tenant_id)
        asked_for = {kinds.get(ev["space_id"], "") for ev in classes}  # a class in the library or on a court: then such rooms count too
        usable = [s for s in rooms if s["space_id"] not in shut and (for_teaching(s) or kinds[s["space_id"]] in asked_for)]
        now = [(int(s["capacity"]), kinds[s["space_id"]]) for s in usable]
        then = [(int(s["capacity"]), kinds[s["space_id"]]) for s in usable if not {s["space_id"], s["building_id"]} & set(closed)]
        then += [(seats, "") for count, seats in new_rooms for _ in range(count)]
        sizes = [int(ev.get("attendee_count") or 0) for ev in classes]
        grown = [math.ceil(round(n * (100 + more_students) / 100, 6)) for n in sizes]
        before, after = self._count(tenant_id, classes, sizes, kinds, now), self._count(tenant_id, classes, grown, kinds, then)
        notes = ["Counted are seats and types of rooms. Equipment, ways and what a department may use are not looked at, so more can be missing than this says.",
                 "The timetable stays as it is: another hour could solve some of it."]
        if shut:
            notes.append(f"{len(shut)} room{'s are' if len(shut) != 1 else ' is'} closed today and not counted, in neither column.")
        if not all(sizes):
            notes.append(f"{sizes.count(0)} of {len(classes)} classes have no number of students, so any room counts as big enough for them.")
        if not (before["certain"] and after["certain"]):
            notes.append("There are too many classes to try every way of giving the rooms out in this time, so a few more of them may find a room than this says.")
        if before["without"]:
            notes.append("Some classes have too few seats already today. They are in both columns.")
        return {"week": monday.isoformat(), "classes": len(classes), "now": before, "then": after, "notes": notes}

    def _count(self, tenant_id: str, classes: List[Dict[str, Any]], sizes: List[int], kinds: Dict[str, str], rooms: List[Tuple[int, str]]) -> Dict[str, Any]:
        """The fewest classes without a room in this week, and the rooms that would be needed for them."""
        zone, give_up_at = campus_timezone(self.store.organizations[tenant_id]), monotonic() + SECONDS
        times = [(parse_iso(ev["start_time"]), parse_iso(ev["end_time"])) for ev in classes]
        by_time: Dict[str, List[List[int]]] = defaultdict(list)  # by kind: classes that hang together in time, so that each lot is a small question
        ends: Dict[str, datetime] = {}
        for n in range(len(classes)):
            kind = kinds.get(classes[n]["space_id"], "")
            if kind not in ends or times[n][0] >= ends[kind]:
                by_time[kind].append([])
            by_time[kind][-1].append(n)
            ends[kind] = max(ends.get(kind, times[n][1]), times[n][1])
        without: List[int] = []
        missing: Dict[str, List[int]] = {}
        certain = True
        for kind, lots in by_time.items():
            there = [seats for seats, k in rooms if k == kind]
            for lot in lots:
                left, sure = _without([(*times[n], sizes[n]) for n in lot], there, give_up_at)
                certain = certain and sure
                without += [lot[n] for n in left]
                for moment in {times[lot[n]][0] for n in left}:
                    on = sorted((sizes[lot[n]] for n in left if times[lot[n]][0] <= moment < times[lot[n]][1]), reverse=True)
                    known = missing.get(kind, [])  # the largest room that is ever missing, the second largest, and so on
                    missing[kind] = [max(a, b) for a, b in zip_longest(known, on, fillvalue=0)]
        fullest: Dict[str, Any] = {"in_use": 0, "at": None}
        running: List[datetime] = []
        for start, end in times:
            running = [e for e in running if e > start] + [end]
            if len(running) > fullest["in_use"]:
                fullest = {"in_use": len(running), "at": start.astimezone(zone).isoformat()}
        by_day: Counter[str] = Counter(WEEK[times[n][0].astimezone(zone).weekday()] for n in without)
        return {
            "rooms": len(rooms), "seats": sum(seats for seats, _ in rooms), "without": len(without), "certain": certain, "fullest": fullest,
            "missing": [{"kind": kind.replace("_", " ") or "room for classes", "seats": seats[:20], "count": len(seats)} for kind, seats in sorted(missing.items())],
            "by_day": [{"day": day, "classes": by_day[day]} for day in WEEK if by_day[day]],
            "shown": [{"title": class_title(classes[n]), "start_time": classes[n]["start_time"], "students": sizes[n]} for n in sorted(without)[:MOST_CLASSES_SHOWN]],
        }

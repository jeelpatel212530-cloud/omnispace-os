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
from bisect import bisect_left
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta
from typing import Any, Dict, Iterable, List, Optional, Tuple

from backend.core import OmniSpaceStore, campus_timezone, class_title, iso_now, parse_iso, takes_classes, utc_now
from backend.days_off import names_on
from backend.exams import _key, groups_in
from backend.forecast import VERSION, forecast

WEEKS_BACK, WEEKS_AHEAD, KEEP_WORDS = 52, 6, 60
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


def _no_room(classes: List[Tuple[int, str]], rooms: List[Tuple[int, str]]) -> List[int]:
    """
    Which classes (seats, kind) of one moment get no room (seats, kind). Small classes take the smallest room that is big enough. As
    every room that fits a big class also fits a small one, no other way of giving them out would serve more classes.
    """
    free: Dict[str, List[int]] = defaultdict(list)
    for seats, kind in sorted(rooms):
        free[kind].append(seats)
    left = []
    for n in sorted(range(len(classes)), key=lambda n: classes[n]):
        seats, kind = classes[n]
        found = bisect_left(free[kind], seats)
        if found < len(free[kind]):
            free[kind].pop(found)
        else:
            left.append(n)
    return left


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
        said = [int(ev.get("attendee_count") or 0) for ev in some]
        seats = int(self.store.spaces.get(some[0]["space_id"], {}).get("capacity") or 0)
        return max(max(said), min(seats, sum(said))) or sum(lists.get(_key(g), 0) for g in {g for ev in some for g in groups_in(ev.get("cohort_id"))})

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
        return [{"id": "", "name": "The whole campus"}] + [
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
        kinds = {s["space_id"]: "" if takes_classes(s) else s["type"] for s in rooms}
        now = [(int(s["capacity"]), kinds[s["space_id"]]) for s in rooms]
        then = [(int(s["capacity"]), kinds[s["space_id"]]) for s in rooms if not {s["space_id"], s["building_id"]} & set(closed)]
        then += [(seats, "") for count, seats in new_rooms for _ in range(count)]
        sizes = [int(ev.get("attendee_count") or 0) for ev in classes]
        grown = [math.ceil(round(n * (100 + more_students) / 100, 6)) for n in sizes]
        before, after = self._count(tenant_id, classes, sizes, kinds, now), self._count(tenant_id, classes, grown, kinds, then)
        notes = ["Counted are seats and types of rooms. Equipment, ways and what a department may use are not looked at, so more can be missing than this says.",
                 "The timetable stays as it is: another hour could solve some of it."]
        if not all(sizes):
            notes.append(f"{sizes.count(0)} of {len(classes)} classes have no number of students, so any room counts as big enough for them.")
        if before["without"]:
            notes.append("Some classes have too few seats already today. They are in both columns.")
        return {"week": monday.isoformat(), "classes": len(classes), "now": before, "then": after, "notes": notes}

    def _count(self, tenant_id: str, classes: List[Dict[str, Any]], sizes: List[int], kinds: Dict[str, str], rooms: List[Tuple[int, str]]) -> Dict[str, Any]:
        """Looks at every moment at which a class begins: only then can it get tighter."""
        zone = campus_timezone(self.store.organizations[tenant_id])
        times = [(parse_iso(ev["start_time"]), parse_iso(ev["end_time"])) for ev in classes]
        kind_of = [kinds.get(ev["space_id"], "") for ev in classes]
        without: set[int] = set()
        fullest: Dict[str, Any] = {"in_use": 0, "at": None}
        missing: Dict[str, List[int]] = {}  # by kind: the sizes of rooms missing at the worst moment
        on: List[int] = []
        for moment in sorted({start for start, _ in times}):
            on = [n for n in on if times[n][1] > moment] + [n for n in range(bisect_left(times, moment, key=lambda t: t[0]), len(times)) if times[n][0] == moment]
            left = [on[n] for n in _no_room([(sizes[n], kind_of[n]) for n in on], rooms)]
            without |= set(left)
            by_kind: Dict[str, List[int]] = defaultdict(list)
            for n in left:
                by_kind[kind_of[n]].append(sizes[n])
            for kind, seats in by_kind.items():
                if (len(seats), sum(seats)) > (len(missing.get(kind, [])), sum(missing.get(kind, []))):
                    missing[kind] = sorted(seats, reverse=True)
            if len(on) > fullest["in_use"]:
                fullest = {"in_use": len(on), "at": moment.astimezone(zone).isoformat()}
        by_day: Counter[str] = Counter(WEEK[times[n][0].astimezone(zone).weekday()] for n in without)
        return {
            "rooms": len(rooms), "seats": sum(seats for seats, _ in rooms), "without": len(without), "fullest": fullest,
            "missing": [{"kind": kind.replace("_", " ") or "room for classes", "seats": seats[:20], "count": len(seats)} for kind, seats in sorted(missing.items())],
            "by_day": [{"day": day, "classes": by_day[day]} for day in WEEK if by_day[day]],
            "shown": [{"title": class_title(classes[n]), "start_time": classes[n]["start_time"], "students": sizes[n]} for n in sorted(without)[:MOST_CLASSES_SHOWN]],
        }

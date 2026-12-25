"""
Reads calendar files (.ics, RFC 5545) in the forms universities export: time zones, all-day events, lengths,
daily and weekly repeats, left-out, extra, changed and cancelled dates.

Whatever cannot be read with certainty is listed with the reason, never guessed.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone, tzinfo
from typing import Dict, Iterator, List, Optional, Set, Tuple
from zoneinfo import ZoneInfo

# Repeating classes are added from the past half year up to a good year ahead.
KEEP_PAST = timedelta(days=200)
LOOK_AHEAD = timedelta(days=400)
OLDEST_SERIES = timedelta(days=5 * 366)
MOST_CLASSES = 50_000

PRIVATE_PROPERTIES = {"ORGANIZER", "ATTENDEE", "CONTACT", "X-MS-OLK-SENDER"}
WEEKDAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")

_PARAMETER = r';([^=:;]+)=((?:"[^"]*"|[^":;])*)'
_LINE = re.compile(rf"([A-Za-z0-9-]+)((?:{_PARAMETER})*):(.*)", re.S)
_LENGTH = re.compile(r"([+-]?)P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?")

Value = Tuple[Dict[str, str], str]  # the parameters and the text of one property


class CannotRead(Exception):
    """Why one event was left out, as the end of a sentence about it."""


@dataclass
class CalendarClass:
    uid: str
    occurrence: str  # which date of a series: its original start in UTC. Empty for a single event.
    start: datetime
    end: datetime
    name: str
    location: str


@dataclass
class CalendarFile:
    classes: List[CalendarClass] = field(default_factory=list)
    cancelled: Set[Tuple[str, Optional[str]]] = field(default_factory=set)  # (uid, occurrence), or None for all of it
    problems: List[Dict[str, str]] = field(default_factory=list)
    complete: Set[str] = field(default_factory=set)  # uids of which this file holds every date
    events: int = 0
    private_lines: int = 0
    until: Optional[datetime] = None


class _Event:
    def __init__(self) -> None:
        self.values: Dict[str, List[Value]] = {}

    def first(self, name: str) -> Optional[Value]:
        return self.values.get(name, [None])[0]

    def text(self, name: str) -> str:
        found = self.first(name)
        return re.sub(r"\\(.)", lambda m: "\n" if m[1] in "nN" else m[1], found[1], flags=re.S).strip() if found else ""

    @property
    def uid(self) -> str:
        if self.text("UID"):
            return self.text("UID")
        same = ":".join((self.text("SUMMARY"), self.text("LOCATION"), self.text("DTSTART")))
        return f"ics-{hashlib.sha256(same.encode()).hexdigest()[:12]}"

    @property
    def version(self) -> int:
        return int(self.text("SEQUENCE")) if self.text("SEQUENCE").isdigit() else 0


def read_calendar(text: str, campus_zone: tzinfo, now: datetime) -> CalendarFile:
    result = CalendarFile(until=now + LOOK_AHEAD)
    events, zones, method = _split(text, result)
    result.events = len(events)
    reader = _Reader(campus_zone, zones, now)

    masters: Dict[str, _Event] = {}
    changes: Dict[Tuple[str, str], _Event] = {}
    for event in events:
        if not event.first("RECURRENCE-ID"):
            kept = masters.setdefault(event.uid, event)
            if kept is not event and event.version == kept.version:
                _problem(result, event, "another event in this file has the same ID.")
            elif event.version > kept.version:
                masters[event.uid] = event
            continue
        try:
            key = (event.uid, reader.changed_date(event))
            if key not in changes or event.version >= changes[key].version:
                changes[key] = event
        except CannotRead as reason:
            _problem(result, event, str(reason))

    def is_cancelled(event: _Event) -> bool:
        return method == "CANCEL" or event.text("STATUS").upper() == "CANCELLED"

    found: Dict[Tuple[str, str], CalendarClass] = {}
    for uid, event in masters.items():
        if is_cancelled(event):
            result.cancelled.add((uid, None))
            continue
        try:
            found.update({(uid, c.occurrence): c for c in reader.classes(event)})
            result.complete.add(uid)
        except CannotRead as reason:
            _problem(result, event, str(reason))
        if len(found) > MOST_CLASSES:
            raise ValueError("This calendar holds too many classes to add in one go. Split it into smaller files.")

    for (uid, occurrence), event in changes.items():
        if is_cancelled(event):
            found.pop((uid, occurrence), None)
            result.cancelled.add((uid, occurrence))
            continue
        try:
            start, end = reader.span(event)
            whole = masters.get(uid, event)
            found[(uid, occurrence)] = CalendarClass(
                uid, occurrence, start, end, _name(event) or _name(whole), event.text("LOCATION") or whole.text("LOCATION"))
        except CannotRead as reason:
            _problem(result, event, str(reason))

    result.classes = sorted(found.values(), key=lambda c: c.start)
    return result


def _name(event: _Event) -> str:
    return event.text("SUMMARY")


def _problem(result: CalendarFile, event: _Event, reason: str) -> None:
    result.problems.append({
        "uid": event.uid, "summary": _name(event), "location": event.text("LOCATION"), "reason": f"Left out: {reason}"})


def _split(text: str, result: CalendarFile) -> Tuple[List[_Event], Dict[str, tzinfo], str]:
    """The events of the file, the time zones it describes itself, and its METHOD."""
    lines = re.sub(r"\r\n?", "\n", text.lstrip("\ufeff"))
    lines = re.sub(r"\n[ \t]", "", lines)  # a long line continues on the next one after a space
    events: List[_Event] = []
    zones: Dict[str, tzinfo] = {}
    method, zone_name, offsets = "", "", set()
    inside: List[str] = []
    for line in lines.split("\n"):
        match = _LINE.fullmatch(line)
        if not match:
            continue
        name, value = match[1].upper(), match[5].strip()
        if name == "BEGIN":
            inside.append(value.upper())
            if inside == ["VCALENDAR", "VEVENT"]:
                events.append(_Event())
            elif inside == ["VCALENDAR", "VTIMEZONE"]:
                zone_name, offsets = "", set()
        elif name == "END":
            if not inside or inside.pop() != value.upper():
                raise ValueError("This calendar file is damaged. Export it again.")
            if value.upper() == "VTIMEZONE" and len(offsets) == 1 and (offset := _offset(offsets.pop())):
                zones[zone_name] = offset
        elif inside == ["VCALENDAR", "VEVENT"]:  # not the reminders inside an event
            if name in PRIVATE_PROPERTIES:
                result.private_lines += 1
                continue
            parameters = {key.upper(): given.strip('"') for key, given in re.findall(_PARAMETER, match[2])}
            events[-1].values.setdefault(name, []).append((parameters, value))
        elif inside == ["VCALENDAR", "VTIMEZONE"] and name == "TZID":
            zone_name = value
        elif inside[:2] == ["VCALENDAR", "VTIMEZONE"] and name == "TZOFFSETTO":
            offsets.add(value)
        elif inside == ["VCALENDAR"] and name == "METHOD":
            method = value.upper()
    if not re.search(r"^BEGIN:VCALENDAR\s*$", lines, re.M | re.I):
        raise ValueError("This is not a calendar file. Export the timetable as .ics and try again.")
    if inside:
        raise ValueError("This calendar file is incomplete. Export or download it again.")
    return events, zones, method


def _offset(text: str) -> Optional[tzinfo]:
    match = re.fullmatch(r"([+-])(\d\d)(\d\d)(?:\d\d)?", text)
    if not match:
        return None
    ahead = timedelta(hours=int(match[2]), minutes=int(match[3]))
    return timezone(ahead if match[1] == "+" else -ahead)


class _Reader:
    def __init__(self, campus_zone: tzinfo, zones: Dict[str, tzinfo], now: datetime) -> None:
        self.campus_zone = campus_zone
        self.zones = zones
        self.earliest, self.latest, self.oldest = now - KEEP_PAST, now + LOOK_AHEAD, now - OLDEST_SERIES

    def zone(self, name: str) -> tzinfo:
        try:
            return ZoneInfo(name)
        except (KeyError, ValueError, OSError):  # names from Outlook and others are described in the file itself
            if name in self.zones:
                return self.zones[name]
        raise CannotRead(f"its time zone '{name}' is not known.")

    def moment(self, parameters: Dict[str, str], text: str) -> Tuple[datetime, bool]:
        """A date with its zone, and whether it is a whole day rather than a time."""
        try:
            if parameters.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", text):
                return datetime.combine(datetime.strptime(text, "%Y%m%d"), time(), tzinfo=self.campus_zone), True
            if text.endswith("Z"):
                return datetime.strptime(text, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc), False
            local = datetime.strptime(text, "%Y%m%dT%H%M%S")
        except ValueError:
            raise CannotRead(f"'{text}' is not a date or time.") from None
        return local.replace(tzinfo=self.zone(parameters["TZID"]) if parameters.get("TZID") else self.campus_zone), False

    def moments(self, event: _Event, name: str) -> Iterator[Tuple[datetime, bool]]:
        for parameters, values in event.values.get(name, []):
            if parameters.get("VALUE") == "PERIOD":
                raise CannotRead("its extra dates are given as periods, which cannot be read.")
            for text in filter(None, values.split(",")):
                yield self.moment(parameters, text.strip())

    def start(self, event: _Event) -> Tuple[datetime, bool]:
        given = event.first("DTSTART")
        if not given:
            raise CannotRead("it has no start time.")
        return self.moment(*given)

    def end(self, event: _Event, start: datetime, all_day: bool) -> datetime:
        if given := event.first("DTEND"):
            end = self.moment(*given)[0]
        elif event.first("DURATION"):
            end = self.after(start, event.text("DURATION"))
        elif all_day:
            end = start + timedelta(days=1)
        else:
            raise CannotRead("it has no end time.")
        if end <= start:
            raise CannotRead("it ends before it starts.")
        return end

    @staticmethod
    def after(start: datetime, length: str) -> datetime:
        match = _LENGTH.fullmatch(length)
        if not match or not any(match.groups()[1:]):
            raise CannotRead(f"'{length}' is not a length of time.")
        weeks, days, hours, minutes, seconds = (int(n or 0) for n in match.groups()[1:])
        sign = -1 if match[1] == "-" else 1
        # Days are calendar days; hours are exact, also when clocks change.
        shifted = (start + sign * timedelta(weeks=weeks, days=days)).astimezone(timezone.utc)
        return shifted + sign * timedelta(hours=hours, minutes=minutes, seconds=seconds)

    def span(self, event: _Event) -> Tuple[datetime, datetime]:
        start, all_day = self.start(event)
        return start.astimezone(timezone.utc), self.end(event, start, all_day).astimezone(timezone.utc)

    def changed_date(self, event: _Event) -> str:
        parameters, text = event.first("RECURRENCE-ID")
        if parameters.get("RANGE"):
            raise CannotRead("it changes all later dates of a series at once, which cannot be read.")
        moment, whole_day = self.moment(parameters, text)
        if whole_day and not (event.first("DTSTART") and self.start(event)[1]):
            raise CannotRead("it does not say at what time the class it changes begins.")
        return _stamp(moment)

    def classes(self, event: _Event) -> List[CalendarClass]:
        first, all_day = self.start(event)
        length = self.end(event, first, all_day)
        uid, name, location = event.uid, _name(event), event.text("LOCATION")
        if not event.first("RRULE") and not event.first("RDATE"):
            return [CalendarClass(uid, "", first.astimezone(timezone.utc), length.astimezone(timezone.utc), name, location)]

        starts = {first.astimezone(timezone.utc): first}
        rules = event.values.get("RRULE", [])
        if len(rules) > 1 or event.first("EXRULE"):
            raise CannotRead("it has more than one repeat rule.")
        if rules:
            starts = {s.astimezone(timezone.utc): s for s in self.repeats(rules[0][1], first)}
        starts.update({s.astimezone(timezone.utc): s for s, _ in self.moments(event, "RDATE")})
        left_out_times, left_out_days = set(), set()
        for moment, whole_day in self.moments(event, "EXDATE"):
            left_out_times.add(moment.astimezone(timezone.utc))
            if whole_day:
                left_out_days.add(moment.date())
        return [
            CalendarClass(uid, _stamp(s), utc, (s + (length - first)).astimezone(timezone.utc), name, location)
            for utc, s in sorted(starts.items())
            if utc not in left_out_times and s.date() not in left_out_days and self.earliest <= utc <= self.latest
        ]

    def repeats(self, rule: str, first: datetime) -> Iterator[datetime]:
        """The starts a daily or weekly rule gives, from the first one up to the latest date we add."""
        parts = dict(part.split("=", 1) for part in rule.upper().split(";") if "=" in part)
        how_often = parts.get("FREQ", "")
        if how_often not in ("DAILY", "WEEKLY"):
            raise CannotRead(f"it repeats {how_often.lower()}, and only daily and weekly repeats can be read." if how_often
                             else "its repeat rule cannot be read.")
        if unknown := sorted(set(parts) - {"FREQ", "INTERVAL", "COUNT", "UNTIL", "BYDAY", "WKST"}):
            raise CannotRead(f"its repeat rule uses {', '.join(unknown)}, which cannot be read.")
        if first < self.oldest:
            raise CannotRead("it began more than five years ago.")
        every, count = self.number(parts.get("INTERVAL", "1")), self.number(parts["COUNT"]) if "COUNT" in parts else None
        days = parts["BYDAY"].split(",") if "BYDAY" in parts else [WEEKDAYS[first.weekday()]] if how_often == "WEEKLY" else list(WEEKDAYS)
        if wrong := [d for d in [*days, parts.get("WKST", "MO")] if d not in WEEKDAYS]:
            raise CannotRead(f"its repeat rule uses the day '{wrong[0]}', which cannot be read.")
        if WEEKDAYS[first.weekday()] not in days:
            raise CannotRead("its first date is not one of the weekdays it repeats on.")
        until, until_day = self.moment({}, parts["UNTIL"]) if "UNTIL" in parts else (self.latest, False)
        if until_day:
            until = datetime.combine(until, time.max, tzinfo=first.tzinfo)

        given = 0
        for day in self.dates(first.date(), how_often, every, days, parts.get("WKST", "MO")):
            start = datetime.combine(day, first.time(), tzinfo=first.tzinfo)
            if start > until or start > self.latest or given == count:
                return
            given += 1
            yield start

    @staticmethod
    def number(text: str) -> int:
        if not re.fullmatch(r"[1-9]\d{0,3}", text):
            raise CannotRead(f"its repeat rule has '{text.lower()}' where a number belongs.")
        return int(text)

    @staticmethod
    def dates(first: date, how_often: str, every: int, days: List[str], week_start: str) -> Iterator[date]:
        if how_often == "DAILY":
            day = first
            while True:
                if WEEKDAYS[day.weekday()] in days:
                    yield day
                day += timedelta(days=every)
        begin = WEEKDAYS.index(week_start)
        week = first - timedelta(days=(first.weekday() - begin) % 7)
        in_week = sorted((WEEKDAYS.index(d) - begin) % 7 for d in set(days))
        while True:
            yield from (day for offset in in_week if (day := week + timedelta(days=offset)) >= first)
            week += timedelta(weeks=every)


def _stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

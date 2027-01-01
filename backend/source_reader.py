"""
Reads rooms and timetables from where an institution already keeps them: Excel, CSV, PostgreSQL, MySQL, SQL Server.

It only reads, only the columns that were chosen, and never columns about people, except the name of the teacher if the admin chose it. The result is plain lines that the
timetable import understands. This file needs nothing else from OmniSpace, because the program that runs inside a
campus uses it too. See docs/connect_your_data.md.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import re
import socket
import ssl
import zipfile
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

MOST_ROWS = 50_000
MOST_UNPACKED = 15_000_000  # bytes of an Excel file after unpacking; opened it needs about 25 times as much memory
MOST_CELLS = 1_000_000  # of all sheets together, counted from the first cell to the last one, also the empty ones between them
SECONDS = 30  # for one question to a database
PORTS = {"POSTGRESQL": 5432, "MYSQL": 3306, "SQL_SERVER": 1433}
WEEK = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
FIRST_DAY_NUMBERS = {"MONDAY_1": 1, "MONDAY_0": 0, "SUNDAY_1": 2, "SUNDAY_0": 1}  # the number that means Monday


class SourceProblem(ValueError):
    """Why something could not be read, in a sentence for the person who set it up."""


@dataclass
class Table:
    name: str
    columns: List[str]
    rows: List[List[Any]] = field(default_factory=list)
    first_line: int = 2  # where the first row is in the file
    title: str = ""  # what stands above the table
    grid: bool = False  # it was drawn as a week: days on one side, times on the other
    group: str = ""  # who sits in these classes, when the sheet or the file is named after them


# ----------------------------------------------------------------------------
# Which column is what
# ----------------------------------------------------------------------------
KNOWN_NAMES: Dict[str, Dict[str, str]] = {
    "TIMETABLE": {
        "course_code": "coursecode subjectcode papercode coursename subjectname course subject paper title eventname event classname module activity class courseid subjectid paperid",
        "room_code": "roomcode roomno roomnumber room roomname hallno hall venue classroom lecturehall location place roomid venueid hallid",
        "day": "day weekday dayname dayofweek dayorder dayno dayid",
        "date": "date classdate lecturedate eventdate ondate",
        "start_time": "starttime start fromtime from timefrom begintime begin startsat startat startdatetime",
        "end_time": "endtime end totime to timeto till finish endsat endat enddatetime",
        "time_range": "timeslot slot time timing timings hours",
        "period": "periodno period lectureno hourno slotno periodid slotid",
        "expected_headcount": "expectedheadcount strength enrolled noofstudents studentcount students batchsize headcount count",
        "group": "studentgroup groupname section sectionname classsection batch batchname division cohort",
        "building": "building buildingname block blockname wing",
    },
    "ROOMS": {
        "code": "roomcode roomno roomnumber hallno code room number venuecode",
        "name": "roomname hallname nameoftheroom nameofroom name description title",
        "building": "building buildingname block blockname wing",
        "floor": "floor floorno floornumber level storey",
        "capacity": "seats seatingcapacity capacity noofseats strength size",
        "type": "roomtype type category kind",
    },
    # Read only for attendance (backend/attendance.py), never when data is connected
    "STUDENTS": {
        "roll": "rollno rollnumber roll enrollmentno enrolmentno enrollmentnumber enrolmentnumber enrollment enrolment studentid regno registrationno registrationnumber registerno prn usn admissionno grno studentno id",
        "name": "studentname name fullname nameofstudent nameofthestudent candidatename student",
        "email": "email emailid emailaddress mail mailid studentemail universityemail collegeemail",
        "group": "studentgroup group groupname section sectionname classsection batch batchname division div cohort class",
    },
}
OF_THE_FAMILY = re.compile(r"father|mother|guardian|parent|spouse|husband")
KNOWN_NAMES["PUNCHES"] = {  # the list that attendance machines keep: a number and a time, nothing else is ever read
    "person": "userid empcode employeecode enrollno enrollnumber badgenumber pin rollno cardno studentid employeeid personid empid emppin",
    "at": "logdate punchtime punchdatetime logdatetime checktime eventtime attdatetime datetime logtime timestamp punchdate",
    "direction": "direction punchstate checktype inoutmode inout attdirection iotype",
    "device": "deviceid terminalsn machineno sensorid deviceserialno serialno terminalid deviceno readerid",
}
NOT_FROM_A_MACHINE = re.compile(r"name|phone|mobile|mail|photo|image|picture|template|finger|face|bio|temperature|address")
ABOUT_PEOPLE = re.compile(
    r"student|faculty|teacher|professor|instructor|lecturer|staff|employee|person|guardian|parent|e?mail|phone|mobile|contact|aadhaa?r|rollno|roll$|enrol+mentno|^pan(no)?$"
    r"|caretaker|incharge|warden|^hod|headof|peon|guard|supervisor|coordinator|principal|^dean|invigilator|assistant|technician|attendant|custodian|owner|manager|operator|director"
    r"|managedby|allott?edto|assignedto|bookedby|responsible")
A_COUNT = re.compile(r"count|noof|numberof|total|strength|^students$")


def _short(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def about_people(column: str) -> bool:
    return bool(ABOUT_PEOPLE.search(_short(column))) and not A_COUNT.search(_short(column))


# The one column about people that a timetable may name, and only if the admin chooses it: who teaches the class. Never an address or a number.
NAMES_A_TEACHER = re.compile(r"(?:name(?:s)?of(?:the)?)?(?:faculty|teacher|professor|prof|instructor|lecturer|staff|teachingstaff)s?(?:member)?(?:full|short)?(?:names?|initials?|incharge|assigned|allotted)?|taughtby|teachernames?")
WITH_TITLE = re.compile(r"^\W*(?:(?:dr|prof|professor|mr|mrs|ms|miss|shri|smt|er)\b\.?\s*)+[^\W\d_][^\d@]{1,60}$", re.I)  # "Dr. Rao" in a cell of a drawn week


def may_name_a_teacher(column: str) -> bool:
    return bool(NAMES_A_TEACHER.fullmatch(_short(column)))


def teacher_column(table: "Table") -> str:
    """Where the teachers of a timetable are, or ''. In a drawn week they stand in the cell of the class, and only a name with a title is sure to be one."""
    if table.grid:
        place = table.columns.index("class")
        return "class" if any(teachers_in_a_cell(text_of(row[place])) for row in table.rows) else ""
    found = [c for c in table.columns if c and may_name_a_teacher(c)]
    return min(found, key=lambda c: ("name" not in _short(c), "short" in _short(c) or "initial" in _short(c)), default="")


def teachers_in_a_cell(text: str) -> str:
    return " / ".join(line.strip(" ()[],") for line in re.split(r"[\n|]+", text) if WITH_TITLE.match(line.strip(" ()[],")))


def _may_be_read(short: str, column: str, what: str) -> bool:
    if what == "STUDENTS":
        return not OF_THE_FAMILY.search(short)
    return not (NOT_FROM_A_MACHINE.search(short) if what == "PUNCHES" else about_people(column))


def guess(columns: Sequence[str], what: str) -> Dict[str, str]:
    """
    Which column probably holds what: {"course_code": "Subject", ...}. An exact name counts more than a part of one. In a
    list of rooms "... name" is not enough for the name of the room: it can be the name of anything, or of anybody.
    """
    left = {column: _short(column) for column in columns if column and _may_be_read(_short(column), column, what)}
    found: Dict[str, str] = {}
    for same in (lambda known, short: known == short, lambda known, short: len(known) > 3 and known in short):
        for meaning, names in KNOWN_NAMES[what].items():
            for known in names.split() if meaning not in found else ():
                match = next((column for column, short in left.items() if same(known, short) and (short == known or (what, known) != ("ROOMS", "name"))), None)
                if match is not None:
                    found[meaning] = match
                    del left[match]
                    break
    return found


def fits(columns: Sequence[str], what: str) -> int:
    """How much of what is needed is there."""
    has = guess(columns, what)
    if what == "PUNCHES":
        return ("person" in has and "at" in has) * 2 + ("device" in has) + ("direction" in has)
    if what == "ROOMS":
        return sum(name in has for name in ("code", "building", "capacity"))
    return sum(("course_code" in has, "room_code" in has, "day" in has or "date" in has, "start_time" in has or "time_range" in has or "period" in has))


def best_first(tables: Iterable[Table], what: str) -> List[Table]:
    return sorted(tables, key=lambda t: (-9 if t.grid and what == "TIMETABLE" else -fits(t.columns, what), t.name.lower()))


def links(table: Table, tables: Sequence[Table]) -> Dict[str, Dict[str, str]]:
    """Columns that hold only a number of another table: {"room_id": {"table": "rooms", "key": "id", "text": "room_no"}}."""
    found = {}
    for column in guess(table.columns, "TIMETABLE").values():
        short = _short(column)
        if not short.endswith("id") or len(short) < 4:
            continue
        stem = short[:-2]
        for other in tables:
            name = _short(other.name.rpartition(".")[2])
            if other is table or not (name in (stem, stem + "s", stem + "es") or name.endswith((stem, stem + "s"))):
                continue
            key = next((c for c in other.columns if _short(c) in (short, "id")), None)
            code = guess(other.columns, "ROOMS").get("code") if stem in ("room", "hall", "venue") else None
            texts = [c for c in other.columns if c != key and not (about_people(c))]
            text = code or next((c for part in ("name", "code", "title", "no") for c in texts if part in _short(c)), None)
            if key and text:
                found[column] = {"table": other.name, "key": key, "text": text}
                break
    return found


def check_columns(chosen: Dict[str, str], available: Sequence[str], person: bool = False) -> None:
    """`person`: the number of a person may be read, for the list of an attendance machine. A name never."""
    for meaning, column in chosen.items():
        if NOT_FROM_A_MACHINE.search(_short(column)) if person else about_people(column) and not (meaning == "teacher" and may_name_a_teacher(column)):
            raise SourceProblem(f"The column '{column}' looks personal. OmniSpace does not read names, email addresses or phone numbers.")
        if meaning == "teacher" and not may_name_a_teacher(column) and column != "class":
            raise SourceProblem(f"The column '{column}' does not look like the names of teachers.")
        if column not in available:
            raise SourceProblem(f"There is no column '{column}' in this table.")


# ----------------------------------------------------------------------------
# Days, times and texts as people write them
# ----------------------------------------------------------------------------
_TIME = r"(\d{1,2})(?:[:.](\d{2}))?(?::\d{2}(?:\.\d+)?)?\s*([ap]\.?\s?m\.?)?"
_ONE_TIME = re.compile(rf"^{_TIME}$", re.I)
_RANGE = re.compile(rf"^{_TIME}\s*(?:-|–|—|to|till)\s*{_TIME}$", re.I)
_SHORT_DAYS = {"m": 0, "mo": 0, "t": 1, "tu": 1, "w": 2, "we": 2, "th": 3, "f": 4, "fr": 4, "sa": 5, "su": 6}
_NO_CLASS = re.compile(r"^\W*$|^\W*(tea|short|lunch)?\s*(break|lunch|recess|holiday|free|nil|none|na|n/a|x)\W*$", re.I)


def text_of(value: Any) -> str:
    """A cell as text: 60.0 is '60', a time is '09:30'."""
    if value is None:
        return ""
    if isinstance(value, dt.datetime):
        return value.isoformat(sep=" ", timespec="minutes")
    if isinstance(value, dt.time):
        return value.strftime("%H:%M")
    if isinstance(value, dt.timedelta):  # how MySQL gives a time of day
        minutes = int(value.total_seconds()) // 60
        return f"{minutes // 60:02d}:{minutes % 60:02d}"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, (bytes, bytearray, memoryview)):
        return ""
    return str(value).strip()


def _minutes(hour: str, minute: Optional[str], half: Optional[str]) -> Optional[int]:
    h, m = int(hour), int(minute or 0)
    if (h, m) == (24, 0) and not half:
        return 24 * 60  # the end of a day
    if half:
        if not 1 <= h <= 12:
            return None
        h = h % 12 + (12 if half.lower().startswith("p") else 0)
    return h * 60 + m if h < 24 and m < 60 else None


# How a time was written: with AM or PM (or as a moment of a certain day), as 02:00, or as 2:00.
SURE, PADDED, PLAIN = "SURE", "PADDED", "PLAIN"


def clock(value: Any) -> Tuple[Optional[int], str]:
    """(minutes after midnight, how it was written)."""
    text, how = text_of(value), ""
    if len(text) > 10 and text[4:5] == "-":  # a date and a time
        text, how = text[11:], SURE
    if re.fullmatch(r"\d{3,4}", text):
        text = f"{text[:-2]}:{text[-2:]}"
    match = _ONE_TIME.match(text)
    if not match:
        return None, SURE
    return _minutes(*match.groups()), how or (SURE if match[3] else PADDED if match[1][0] == "0" else PLAIN)


def _read_the_clock(times: List[Tuple[Dict[str, Any], str, int, str]]) -> bool:
    """
    Fill in start and end of the lines. A table that never says 14:00 is on a clock of twelve hours: what is before seven
    and without AM or PM is in the afternoon. Excel keeps a typed 2:00 as 02:00, so the zero says nothing, only 06:00 alone
    may be a morning. True if afternoon was understood.
    """
    unsure = [(minutes, how) for *_, minutes, how in times if how != SURE]
    afternoon = not any(minutes >= 13 * 60 for minutes, _ in unsure) and any(60 <= minutes < (7 if how == PLAIN else 6) * 60 for minutes, how in unsure)
    for line, meaning, minutes, how in times:
        if afternoon and how != SURE and minutes < 7 * 60:
            minutes += 12 * 60
        begin = line.get("start_time") or ""
        if afternoon and how != SURE and meaning == "end_time" and minutes < 12 * 60 and begin > f"{minutes // 60:02d}:{minutes % 60:02d}":
            minutes += 12 * 60  # 5:30 to 7:00
        line[meaning] = f"{minutes // 60:02d}:{minutes % 60:02d}"
    return afternoon


AFTERNOON = "Times from 1:00 to 6:59 without AM or PM are read as afternoon, because nothing in this table is written like 14:00."


def read_the_times(lines: List[Dict[str, Any]]) -> List[str]:
    """The same for lines whose start_time and end_time are still as they were typed. What is no time stays as it is."""
    times = [(line, meaning, *clock(line[meaning])) for line in lines for meaning in ("start_time", "end_time") if line.get(meaning)]
    return [AFTERNOON] if _read_the_clock([t for t in times if t[2] is not None]) else []  # type: ignore[misc]


def time_range(value: Any) -> Optional[Tuple[int, int, str]]:
    """'9:00-10:00', '2 to 3 PM' as (start, end, how it was written)."""
    match = _RANGE.match(text_of(value))
    if not match:
        return None
    h1, m1, half1, h2, m2, half2 = match.groups()
    if half2 and not half1:
        half1 = half2
        first, last = _minutes(h1, m1, half1), _minutes(h2, m2, half2)
        if first is not None and last is not None and first >= last:
            half1 = "am" if half2.lower().startswith("p") else "pm"
    start, end = _minutes(h1, m1, half1), _minutes(h2, m2, half2)
    if start is None or end is None:
        return None
    return start, end, SURE if half1 or half2 else PADDED if h1[0] == "0" else PLAIN


def _day_numbers(text: str) -> List[int]:
    """'Mon', 'Tue/Thu', 'MWF', 'TTh' as 0 for Monday; empty if it is no day."""
    days: List[int] = []
    for word in re.split(r"[\s,;/&+]+", text.strip().rstrip(".")):
        low = word.lower().rstrip(".")
        full = [n for n, name in enumerate(WEEK) if len(low) >= 3 and name.lower().startswith(low) or low in ("tues", "thur", "thurs") and name.lower().startswith(low)]
        if full:
            days.append(full[0])
        elif low in _SHORT_DAYS:
            days.append(_SHORT_DAYS[low])
        elif re.fullmatch(r"(?:Th|Tu|Sa|Su|M|T|W|F)+", word):
            days += [_SHORT_DAYS[d.lower()] for d in re.findall(r"Th|Tu|Sa|Su|M|T|W|F", word)]
        else:
            return []
    return sorted(set(days))


_DATE_WORDS = ("%d-%b-%Y", "%d %b %Y", "%d %B %Y", "%d-%b-%y", "%d %b %y", "%b %d %Y", "%B %d %Y")
_DATE_NUMBERS = re.compile(r"(\d{1,2})([/.-])(\d{1,2})\2(\d{4}|\d{2})(?: 00:00(?::00)?)?")
MONTH_FIRST = "Dates like 01/25/2027 are read with the month first, because some of them have no other meaning."
DAY_FIRST = "Dates like 05/01/2027 are read with the day first: {day}."


def read_the_dates(lines: List[Dict[str, Any]]) -> List[str]:
    """
    Write `date` of the lines like 2027-01-05. Numbers have the day first, as in India, unless one of them can only have the month
    first: then all of them do, because one list is written in one way. What is no date stays as it is.
    """
    numbers = [(line, match) for line in lines if (match := _DATE_NUMBERS.fullmatch(str(line.get("date") or "").strip()))]
    month_first = any(int(m[3]) > 12 >= int(m[1]) for _, m in numbers) and not any(int(m[1]) > 12 for _, m in numbers)
    unsure = ""
    for line, m in numbers:
        day, month = (int(m[3]), int(m[1])) if month_first else (int(m[1]), int(m[3]))
        try:
            on = dt.date(int(m[4]) + (2000 if len(m[4]) == 2 else 0), month, day)
        except ValueError:
            continue
        line["date"] = on.isoformat()
        if day <= 12 and day != month:
            unsure = unsure or f"{m[0]} is {on.day} {on:%B %Y}"
    for line in lines:
        text = " ".join(str(line.get("date") or "").replace(",", " ").split())
        if re.match(r"\d{4}-\d{2}-\d{2}[ T]", text):
            line["date"] = text[:10]
        elif re.search(r"[A-Za-z]", text):
            for form in _DATE_WORDS:
                try:
                    line["date"] = dt.datetime.strptime(text, form).date().isoformat()
                    break
                except ValueError:
                    continue
    return [MONTH_FIRST] if month_first else [DAY_FIRST.format(day=unsure)] if unsure and not any(int(m[1]) > 12 for _, m in numbers) else []


# ----------------------------------------------------------------------------
# From a table to the lines the import understands
# ----------------------------------------------------------------------------
def timetable_lines(
    table: Table, columns: Dict[str, str], *, rooms: Sequence[str] = (), periods: Optional[Dict[str, Sequence[str]]] = None,
    first_day_number: str = "MONDAY_1", names: Optional[Dict[str, Dict[str, str]]] = None,
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """
    One line per class, with day or date, start and end; and remarks about how the table was understood.
    `periods`: {"1": ["09:00", "09:50"]}. `names`: what the numbers of a column stand for, {"room_code": {"7": "LH-204"}}.
    `rooms`: the known room codes, to find them inside a longer text.
    """
    check_columns(columns, table.columns)
    place = {meaning: table.columns.index(column) for meaning, column in columns.items()}
    lines: List[Dict[str, Any]] = []
    times: List[Tuple[Dict[str, Any], str, int, str]] = []
    monday = FIRST_DAY_NUMBERS[first_day_number]

    for number, row in enumerate(table.rows, table.first_line):
        def cell(meaning: str, row: Sequence[Any] = row) -> Any:
            where = place.get(meaning)
            return row[where] if where is not None and where < len(row) else None

        def said(meaning: str) -> str:
            text = text_of(cell(meaning))
            return (names or {}).get(meaning, {}).get(text, text)

        if not any(text_of(value) for value in row):
            continue
        line: Dict[str, Any] = {"line": number, "course_code": said("course_code"), "room_code": said("room_code")}
        clocks: List[Tuple[str, int, str]] = []
        if "group" in place or table.group:
            line["group"] = said("group") if "group" in place else table.group
        if "teacher" in place:
            line["teacher"] = teachers_in_a_cell(text_of(cell("teacher"))) if table.grid else said("teacher")
        if table.grid:
            line["line"] = row[table.columns.index("line")]
        if "date" in place:
            line["date"] = text_of(cell("date"))
        elif "day" in place:
            day = said("day")
            line["day"] = WEEK[(int(day) - monday) % 7] if re.fullmatch(r"\d", day) else "/".join(WEEK[d][:3] for d in _day_numbers(day)) if re.fullmatch(r"[A-Za-z]{1,2}|(?:Th|Tu|Sa|Su|M|T|W|F){2,}", day) else day
        elif isinstance(cell("start_time"), dt.datetime) or re.match(r"\d{4}-\d{2}-\d{2}[ T]", text_of(cell("start_time"))):
            line["date"] = text_of(cell("start_time"))[:10]
        else:
            line["day"] = table.name if _day_numbers(table.name) else ""  # one sheet for each day
        both = time_range(cell("time_range")) if "time_range" in place else None
        if both:
            start, end, how = both
            clocks += [("start_time", start, how), ("end_time", end, how)]
        elif "period" in place and "start_time" not in place:
            for meaning, text in zip(("start_time", "end_time"), (periods or {}).get(said("period"), ("", "")), strict=False):
                minutes, how = clock(text)
                line[meaning] = text
                if minutes is not None:
                    clocks.append((meaning, minutes, how))
        else:
            for meaning in ("start_time", "end_time"):
                minutes, how = clock(cell(meaning))
                if minutes is None:
                    line[meaning] = text_of(cell(meaning) if meaning in place else cell("time_range"))
                else:
                    clocks.append((meaning, minutes, how))
        for meaning in ("expected_headcount", "building"):
            if meaning in place:
                line[meaning] = said(meaning)
        here = _cells_of_a_grid(line["course_code"], rooms, table) if table.grid else [(line["course_code"], line["room_code"])]
        if len({course for course, _ in here}) > 1:
            line.pop("teacher", None)  # several classes in one cell: it does not say who teaches which
        for course, room in here:
            lines.append({**line, "course_code": course, "room_code": room})
            times += [(lines[-1], *clock_time) for clock_time in clocks]

    afternoon, dates = _read_the_clock(times), read_the_dates(lines)
    order = ("line", "course_code", "room_code", "day", "date", "start_time", "end_time", "expected_headcount", "group", "building", "teacher")
    return [{k: line[k] for k in order if k in line} for line in lines], [*([AFTERNOON] if afternoon else []), *dates]


ALL_SHEETS = "*"  # instead of the name of one table: all that belong together


def together(tables: Sequence[Table], what: str = "TIMETABLE") -> List[Table]:
    """
    The sheets of a file that are the same kind of timetable, one for each section, room or day, or the same kind of list of
    rooms, one for each building or floor. Empty if there are not at least two.
    """
    families: Dict[Any, List[Table]] = {}
    for table in tables:
        a_timetable = table.grid or fits(table.columns, "TIMETABLE") >= 3
        if a_timetable if what == "TIMETABLE" else not a_timetable and fits(table.columns, what) >= 2:
            families.setdefault("grid" if table.grid else tuple(table.columns), []).append(table)
    largest = max(families.values(), key=len, default=[])
    return largest if len(largest) > 1 else []


def lines_together(tables: Sequence[Table], columns: Dict[str, str], **more: Any) -> Tuple[List[Dict[str, Any]], List[str]]:
    """The lines of several sheets as one timetable. Each line knows its sheet."""
    lines: List[Dict[str, Any]] = []
    notes: Dict[str, None] = {}
    for table in tables:
        found, remarks = timetable_lines(table, columns, **more)
        lines += [{**line, "sheet": table.name} for line in found]
        notes.update(dict.fromkeys(remarks))
    return lines, list(notes)


def plain_code(code: str) -> str:
    """To see that 'A-101', 'a 101' and 'Room A101' are one room. Between two numbers the mark stays: 1-11 is not 11-1."""
    code = re.sub(r"^\s*(?:ROOM|RM)\b\W*(?:NO\b\W*)?", "", code.upper())
    return re.sub(r"\W+|_+", "-", re.sub(r"(?<!\d)[\W_]+|[\W_]+(?!\d)", "", code))


Place = Tuple[int, int, str, bool]  # where a room stands in a text: from, to, its code, and whether it is written exactly like that


@lru_cache(maxsize=8)
def _room_finder(rooms: Tuple[str, ...]) -> Callable[[str], List[Place]]:
    """Finds the rooms in a text, in order: as they are written, and also 'LH 204' for LH-204. The longer one counts, so that is not 204."""
    def pattern(written: Iterable[str], before: str) -> Any:
        return re.compile(rf"(?<!{before})(?:{'|'.join(sorted(written, key=len, reverse=True))})(?![\w-])", re.I)

    exact = {room.upper(): room for room in rooms if room.strip()}
    similar: Dict[str, List[str]] = {}
    for room in exact.values():
        similar.setdefault(plain_code(room), []).append(room)
    several = [re.findall(r"[A-Z]+|\d+", code) for code, same in similar.items() if len(same) == 1]
    several = [parts for parts in several if len(parts) > 1 and parts[0].isalpha()]
    as_it_is = pattern(map(re.escape, exact), r"[\w-]") if exact else None
    otherwise = pattern([r"[\s._/-]*".join(parts) for parts in several], r"\w") if several else None

    def find(words: str) -> List[Place]:
        seen = [(m.start(), m.end(), exact[m[0].upper()], True) for m in as_it_is.finditer(words)] if as_it_is else []
        seen += [(m.start(), m.end(), similar[plain_code(m[0])][0], False) for m in otherwise.finditer(words) if plain_code(m[0]) in similar] if otherwise else []
        found: List[Place] = []
        for place in sorted(seen, key=lambda p: (p[0] - p[1], not p[3])):
            if all(place[1] <= start or end <= place[0] for start, end, *_ in found):
                found.append(place)
        return sorted(found)

    return find


def _tidy(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip(" -,:;/|()[]&+")


def _cells_of_a_grid(text: str, rooms: Sequence[str], table: Table) -> List[Tuple[str, str]]:
    """
    'DBMS\\nLH-204\\nDr. Rao' is the class DBMS in LH-204, and 'B1 DBMS LAB 1 / B2 OS LAB 2' are two classes at the same
    time. A sheet that is about one room names it above or on its tab.
    """
    find = _room_finder(tuple(rooms))
    places = find(text)

    def named(part: str, last: bool) -> str:
        """The line of a part that names the class: what stands further away from the room is mostly a teacher."""
        said = [line for line in map(_tidy, re.split(r"[\n|]+", part)) if line]
        return said[-1 if last else 0] if said else ""

    if len({room for _, _, room, _ in places}) > 1:
        ends = [0, *(end for _, end, *_ in places)]
        before = [named(text[ends[n]:start], n > 0) for n, (start, *_) in enumerate(places)]
        if not before[0]:  # the room comes first
            starts = [*(start for start, *_ in places), len(text)]
            before = [named(text[end:starts[n + 1]], False) for n, (_, end, *_) in enumerate(places)]
        found: Dict[str, str] = {}
        course = ""
        for (_, _, room, _), said in zip(places, before, strict=True):
            course = said or course  # 'DBMS A101/A102' is one class in two rooms
            if course:
                found.setdefault(room, course)
        if found:
            return [(course, room) for room, course in found.items()]
    if not places:
        elsewhere = [*find(table.name), *find(table.title)]
        return [(named(text, False) or text.strip(), elsewhere[0][2] if elsewhere else "")]
    room = max(places, key=lambda p: (p[3], p[1] - p[0]))[2]
    rest = text
    for start, end, code, _ in reversed(places):
        if code == room:
            rest = f"{rest[:start]} {rest[end:]}"
    return [(named(rest, False) or text.strip(), room)]


def punch_lines(table: Table, columns: Dict[str, str], rooms: Dict[str, str]) -> List[Dict[str, str]]:
    """What a machine noted, as {"person", "at", "room", "direction"}. `rooms`: which machine stands at which room."""
    check_columns(columns, table.columns, person=True)
    place = {meaning: table.columns.index(column) for meaning, column in columns.items()}
    lines = []
    for row in table.rows:
        person, at = text_of(row[place["person"]]), row[place["at"]]
        way = text_of(row[place["direction"]]).strip().lower() if "direction" in place else ""
        room = rooms.get(text_of(row[place["device"]]), "") if "device" in place else ""
        if person and at:
            line = {"person": person, "at": at.isoformat(timespec="seconds") if isinstance(at, dt.datetime) else text_of(at), "room": room,
                    "direction": "IN" if way in ("in", "i", "0", "4", "checkin") else "OUT" if way in ("out", "o", "1", "5", "checkout") else ""}
            lines.append({name: value for name, value in line.items() if value})
    return lines


def tables_of_these_days(chosen: str, tables: Iterable[Table], moments: Iterable[dt.datetime]) -> List[str]:
    """Some programs begin a new table each month (DeviceLogs_12_2026). Then the ones of these moments, or else the chosen one."""
    monthly = re.fullmatch(r"(.*?)(\d{1,2})_(\d{4})", chosen)
    if not monthly:
        return [chosen]
    there = {t.name for t in tables}
    names = dict.fromkeys(f"{monthly[1]}{month}_{m.year}" for m in moments for month in (str(m.month), f"{m.month:02d}"))
    return [name for name in names if name in there]


_ROOM_TYPES = (
    ("operating_theatre", r"operat(ing|ion) (theat|room)|surg|\bot\b"), ("icu", r"\bicu\b|intensive"), ("cold_storage", r"cold stor|cold room"),
    ("seminar_room", r"moot"), ("canteen", r"canteen|cafe|\bmess\b|dining|food court"), ("hostel_room", r"hostel|dormitor|bed ?room"), ("guest_room", r"guest ?(room|house)"), ("gym", r"\bgym|fitness"), ("swimming_pool", r"swim|\bpool"),
    ("sports_court", r"\bcourts?\b|badminton|tennis|squash|sports? hall"), ("playing_field", r"play ?ground|(cricket|football|hockey|sports?|practi[cs]e|athletics?) (ground|field|pitch|track)|running track"),
    ("study_room", r"reading (hall|room)|library"), ("lecture_hall", r"lecture (hall|room|theat)|auditor|exam\w* hall"), ("seminar_room", r"(seminar|tutorial|conference) (room|hall)"), ("classroom", r"class ?room"),
    ("computer_lab", r"comput|\bit\b|language lab"), ("wet_lab", r"wet lab|chem|bio|physics|workshop"), ("lab", r"\blab"), ("server_room", r"server|data cent"),
    ("lecture_hall", r"lecture|auditor|theatre|hall"), ("seminar_room", r"seminar|tutorial|conference"), ("boardroom", r"board|meeting"), ("study_room", r"study|library|reading"),
    ("classroom", r"class|theory"),
)


def room_type(words: str) -> Optional[str]:
    """The kind of room that is meant, or None."""
    return next((name for name, pattern in _ROOM_TYPES if re.search(pattern, words.lower())), None)


_FLOOR_WORDS = {
    **{word: n for n, word in enumerate("ground first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth".split())},
    **{word: n for n, word in enumerate("i ii iii iv v vi vii viii ix x".split(), 1)}, "g": 0, "gf": 0, "gr": 0, "ff": 1, "sf": 2, "tf": 3,
}


def floor_of(text: str) -> Optional[int]:
    """'Ground' is 0, '1st', 'First floor' and 'I' are 1. None: not clear, as a basement or two floors at once."""
    words = re.sub(r"\b(?:floor|flr|fl|level|storey)\b|\.", "", text.lower().replace("g.f", "gf")).strip()
    if words in _FLOOR_WORDS:
        return _FLOOR_WORDS[words]
    number = re.fullmatch(r"(?:floor|f|l)?\s*(\d+)\s*(?:st|nd|rd|th)?", words)
    return int(number[1]) if number else None


def floor_of_sheet(name: str) -> str:
    """The name of a sheet if that is a floor: 'Ground Floor', 'GF'. Not '1', which can be anything."""
    return name if floor_of(name) is not None and not name.strip().isdigit() else ""


def room_lines(table: Table, columns: Dict[str, str], building: str = "") -> List[Dict[str, Any]]:
    """
    One line per room. What the list does not say is None: the seats, the floor, the type. `floor_text` is a floor that is
    not clear. The type "lab" means that it does not say which kind of lab. `building`: where a room is if its line does not say it.
    """
    check_columns(columns, table.columns)
    place = {meaning: table.columns.index(column) for meaning, column in columns.items()}
    lines = []
    for number, row in enumerate(table.rows, table.first_line):
        def said(meaning: str, row: Sequence[Any] = row) -> str:
            where = place.get(meaning)
            return text_of(row[where]) if where is not None and where < len(row) else ""

        if not any(text_of(value) for value in row):
            continue
        floor, seats, kind = said("floor") if "floor" in place else floor_of_sheet(table.name), said("capacity"), said("type").lower()
        level = floor_of(floor)
        lines.append({
            "line": number, "code": said("code"), "name": said("name"), "building": said("building") or building,
            "floor": level, **({"floor_text": floor} if floor and level is None else {}),
            "capacity": int(seats) if seats.isdigit() else None,
            "type": room_type(kind),
        })
    return lines


# ----------------------------------------------------------------------------
# Files
# ----------------------------------------------------------------------------
def tables_of_file(name: str, data: bytes) -> List[Table]:
    low = name.lower()
    if not data.strip():
        raise SourceProblem("This file is empty.")
    if low.endswith(".xls") or data[:4] == b"\xd0\xcf\x11\xe0":
        raise SourceProblem("This is an old Excel file. Open it in Excel and save it as .xlsx.")
    if data[:2] == b"PK" or low.endswith((".xlsx", ".xlsm")):
        sheets = read_excel(data)
    elif b"\0" in data[:2000] or data[:4] == b"%PDF":
        raise SourceProblem("This file cannot be read. Use an Excel file (.xlsx) or a CSV file.")
    else:
        sheets = [(re.sub(r"\.\w+$", "", name) or "file", _csv(data))]
    found = [_table(title, rows) for title, rows in sheets if any(any(text_of(v) for v in row) for row in rows)]
    if not found:
        raise SourceProblem("There is nothing in this file.")
    many = together(found)
    for table in found:  # a week is mostly drawn for one group, and one of many equal sheets is about one
        about = table.name if not re.fullmatch(r"(sheet|table|tabelle)\s*\d*", table.name, re.I) else re.sub(r"\.\w+$", "", name)
        if (table.grid or table in many) and not _day_numbers(about):
            table.group = about
    return found


def _csv(data: bytes) -> List[List[Any]]:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise SourceProblem("This file is not readable as text. Save it as CSV (UTF-8).")
    top = "\n".join(text.splitlines()[:20])
    mark = max(",;\t|", key=top.count)
    csv.field_size_limit(1_000_000)
    rows: List[List[Any]] = []
    for row in csv.reader(io.StringIO(text), delimiter=mark):
        rows.append(list(row))
        if len(rows) > MOST_ROWS:
            raise SourceProblem(f"This file has more than {MOST_ROWS:,} lines. Split it into smaller files.")
    return rows


Sheets = List[Tuple[str, List[List[Any]]]]


def read_excel_here(data: bytes) -> Sheets:
    try:
        import openpyxl
    except ImportError as exc:
        raise SourceProblem("This server cannot read Excel files, because a part of it is missing. Save the file as CSV, or ask whoever runs OmniSpace "
                            "to install it: pip install openpyxl") from exc
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as packed:
            if sum(part.file_size for part in packed.infolist()) > MOST_UNPACKED:
                raise SourceProblem(_TOO_LARGE)
            for part in packed.namelist():
                if part.startswith("xl/worksheets/") and part.endswith(".xml"):
                    _look_before_opening(packed.read(part))
        book = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    except SourceProblem:
        raise
    except Exception as exc:
        raise SourceProblem("This Excel file could not be opened. Save it again as .xlsx, without a password.") from exc
    sheets = []
    if sum(sheet.max_row * min(sheet.max_column, 200) for sheet in book.worksheets) > MOST_CELLS or any(sheet.max_row > MOST_ROWS for sheet in book.worksheets):
        raise SourceProblem(_TOO_LARGE)
    for sheet in book.worksheets:
        rows = [list(row) for row in sheet.iter_rows(values_only=True, max_col=min(sheet.max_column, 200))]
        for area in sheet.merged_cells.ranges:  # a merged cell counts for every cell it covers
            value = rows[area.min_row - 1][area.min_col - 1] if area.min_row <= len(rows) and area.min_col <= len(rows[0]) else None
            for r in range(area.min_row - 1, min(area.max_row, len(rows))):
                for c in range(area.min_col - 1, min(area.max_col, len(rows[r]))):
                    rows[r][c] = value
        sheets.append((sheet.title, rows))
    return sheets


_TOO_LARGE = "This Excel file is too large. Keep only the sheets with the rooms or the timetable, and delete empty lines and columns after the table."
_ROW = re.compile(rb"<(?:\w+:)?row[\s/>]")
_MERGED = re.compile(rb"<(?:\w+:)?mergeCell\s[^<>]*?ref=[\"']([A-Z]{1,3})(\d{1,7}):([A-Z]{1,3})(\d{1,7})[\"']")


def _look_before_opening(sheet: bytes) -> None:
    """A few bytes can say 'one million lines' or 'one cell over the whole sheet', and opening that would take all the memory."""
    if sum(1 for _ in _ROW.finditer(sheet)) > MOST_ROWS:
        raise SourceProblem(f"A sheet of this file has more than {MOST_ROWS:,} lines. Split it into smaller files.")

    def column(letters: bytes) -> int:
        number = 0
        for letter in letters:
            number = number * 26 + letter - 64
        return number

    covered = 0
    for left, top, right, bottom in _MERGED.findall(sheet):
        covered += (abs(column(right) - column(left)) + 1) * (abs(int(bottom) - int(top)) + 1)
        if covered > MOST_CELLS // 4:
            raise SourceProblem("Merged cells in this Excel file cover far more than a table. Undo them and save the file again.")


# The server puts a reader in its place that works in a program of its own (backend/file_reading.py).
read_excel: Callable[[bytes], Sheets] = read_excel_here


def _table(name: str, rows: List[List[Any]]) -> Table:
    """Finds the line with the column names, or the week that was drawn as a grid."""
    drawn = _grid(name, rows)
    if drawn:
        return drawn
    top = [(max(fits([text_of(v) for v in row], "TIMETABLE"), fits([text_of(v) for v in row], "ROOMS")), -n) for n, row in enumerate(rows[:20])]
    head = -max(top)[1] if max(top)[0] >= 2 else next(n for n, row in enumerate(rows) if any(text_of(v) for v in row))
    columns = [text_of(v) for v in rows[head]]
    used = [n for n, column in enumerate(columns) if column]
    return Table(name, [columns[n] for n in used], [[row[n] if n < len(row) else None for n in used] for row in rows[head + 1:]], head + 2, _above(rows, head))


def _above(rows: List[List[Any]], line: int) -> str:
    return " ".join(dict.fromkeys(text_of(v) for row in rows[:line] for v in row if text_of(v)))[:300]


def _grid(name: str, rows: List[List[Any]]) -> Optional[Table]:
    for head, row in enumerate(rows[:20]):
        across_times = {c: time_range(v) for c, v in enumerate(row) if time_range(v)}
        across_days = {c: _day_numbers(text_of(v)) for c, v in enumerate(row) if len(text_of(v)) >= 2 and _day_numbers(text_of(v))}
        if len(across_times) >= 2 or len(across_days) >= 2:
            break
    else:
        return None
    by_time = len(across_times) >= 2
    slots: List[Tuple[str, int, int, str, str, int]] = []  # day, start, end, how it was written, text, line
    side: Any = None
    first = min(across_times if by_time else across_days)
    for number, row in enumerate(rows[head + 1:], head + 2):
        named = [v for v in row[:first] if (_day_numbers(text_of(v)) if by_time else time_range(v))]
        side = named[0] if named else side if by_time else None
        if side is None:
            continue
        for column, across in (across_times if by_time else across_days).items():
            text = text_of(row[column]) if column < len(row) else ""
            if _NO_CLASS.match(text):
                continue
            start, end, how = across if by_time else time_range(side)  # type: ignore[misc]
            day = text_of(side) if by_time else text_of(rows[head][column])
            slots.append((day, start, end, how, text, number))
    if not slots:
        return None
    # A class over two slots stands in both of them.
    lines: List[List[Any]] = []
    for day, start, end, how, text, number in sorted(slots, key=lambda s: (_day_numbers(s[0]), s[4], s[5] if by_time else 0, s[1])):
        last = lines[-1] if lines else None
        if last and last[0] == day and last[4] == text and last[2] == start and (last[5] == number or not by_time):
            last[2] = end
        else:
            lines.append([day, start, end, how, text, number])
    lines.sort(key=lambda s: (s[5], s[1]) if by_time else (_day_numbers(s[0]), s[1]))

    def said(minutes: int, how: str) -> str:
        if how == SURE:
            return f"{(minutes // 60 - 1) % 12 + 1}:{minutes % 60:02d} {'PM' if minutes >= 720 else 'AM'}"
        return f"{minutes // 60:{'02d' if how == PADDED else 'd'}}:{minutes % 60:02d}"

    return Table(
        name, ["class", "day", "from", "to", "line"], [[text, day, said(start, how), said(end, how), number] for day, start, end, how, text, number in lines],
        head + 2, _above(rows, head), grid=True)


# ----------------------------------------------------------------------------
# Databases
# ----------------------------------------------------------------------------
def _any_address(host: str, port: int) -> str:
    return str(socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)[0][4][0])


class Database:
    """An open connection that can only list tables and read columns."""

    LIST = (
        "SELECT table_schema, table_name, column_name FROM {catalog} WHERE table_schema NOT IN "
        "('pg_catalog', 'information_schema', 'INFORMATION_SCHEMA', 'mysql', 'performance_schema', 'sys') ORDER BY table_schema, table_name, ordinal_position")

    def __init__(self, kind: str, connection: Any) -> None:
        self.kind, self.connection = kind, connection
        self._tables: Optional[List[Table]] = None

    def __enter__(self) -> "Database":
        return self

    def __exit__(self, *_: Any) -> None:
        try:
            self.connection.close()
        except Exception:  # nosec B110 - it is over anyway
            pass

    def _ask(self, sql: str, most: int, *params: Any) -> List[Any]:
        cursor = self.connection.cursor()
        try:
            cursor.execute(sql, params) if params else cursor.execute(sql)
            return list(cursor.fetchmany(most))
        except Exception as exc:
            raise _in_plain_words(exc, "") from exc
        finally:
            cursor.close()

    def tables(self) -> List[Table]:
        if self._tables is None:
            catalog = "INFORMATION_SCHEMA.COLUMNS" if self.kind == "SQL_SERVER" else "information_schema.columns"
            sql = self.LIST.replace("{catalog}", catalog)
            if self.kind == "SQL_SERVER":  # names there can count capital letters
                sql = re.sub(r"(table_schema|table_name|column_name|ordinal_position)", lambda m: m[1].upper(), sql)
            found: Dict[str, Table] = {}
            for schema, name, column in self._ask(sql, 100_000):
                found.setdefault(f"{text_of(schema)}.{text_of(name)}", Table(f"{text_of(schema)}.{text_of(name)}", [])).columns.append(text_of(column))
            if not found:
                raise SourceProblem("This login sees no tables. Ask whoever looks after the database to let it read the tables with the rooms and the timetable.")
            self._tables = list(found.values())
        return self._tables

    def _quoted(self, name: str) -> str:
        if self.kind == "MYSQL":
            return "`" + name.replace("`", "``") + "`"
        if self.kind == "SQL_SERVER":
            return "[" + name.replace("]", "]]") + "]"
        return '"' + name.replace('"', '""') + '"'

    def read(self, table_name: str, columns: Sequence[str], *, since: Optional[Tuple[str, Any]] = None, person: bool = False, teacher: str = "") -> Table:
        """
        These columns of this table. Both must be in the list of tables, so nothing else ever gets into the statement.
        `since`: (column, moment), only lines from then on. `teacher`: the one of them that the admin chose as the teacher's.
        """
        known = next((t for t in self.tables() if t.name == table_name), None)
        if known is None:
            raise SourceProblem(f"There is no table '{table_name}' any more, or this login may not read it.")
        wanted = list(dict.fromkeys(columns))
        check_columns({"teacher" if c == teacher else c: c for c in [*wanted, *([since[0]] if since else [])]}, known.columns, person)
        names = ", ".join(self._quoted(c) for c in wanted)
        place = ".".join(self._quoted(part) for part in table_name.split(".", 1))
        top, limit = (f"TOP {MOST_ROWS + 1} ", "") if self.kind == "SQL_SERVER" else ("", f" LIMIT {MOST_ROWS + 1}")
        if since:
            names, place, by = (part.replace("%", "%%") for part in (names, place, self._quoted(since[0])))
            rows = self._ask(f"SELECT {top}{names} FROM {place} WHERE {by} >= %s ORDER BY {by}{limit}", MOST_ROWS + 1, since[1])  # nosec B608
        else:
            rows = self._ask(f"SELECT {top}{names} FROM {place}{limit}", MOST_ROWS + 1)  # nosec B608 - names from the database's own list, quoted
        if len(rows) > MOST_ROWS:
            raise SourceProblem(f"'{table_name}' has more than {MOST_ROWS:,} lines. Ask for a view that holds only this term.")
        return Table(table_name, wanted, [list(row) for row in rows], first_line=1)


def open_database(
    kind: str, host: str, database: str, user: str, password: str, port: int = 0, *, own_certificate: bool = False, plain: bool = False,
    address_of: Callable[[str, int], str] = _any_address,
) -> Database:
    """
    Open it for reading only. The connection is encrypted; `own_certificate` accepts one that no known office signed, and
    `plain` also an open connection, for use inside one's own network. `address_of` decides where it may connect to.
    """
    if kind not in PORTS:
        raise SourceProblem("Choose PostgreSQL, MySQL or SQL Server.")
    host, port = host.strip(), int(port or PORTS[kind])
    if not host or not database.strip():
        raise SourceProblem("Enter the address and the name of the database.")
    try:
        address = address_of(host, port)
        opener = {"POSTGRESQL": _postgresql, "MYSQL": _mysql, "SQL_SERVER": _sql_server}[kind]
        return Database(kind, opener(host, port, address, database.strip(), user, password, own_certificate, plain))
    except SourceProblem:
        raise
    except ModuleNotFoundError as exc:
        package = {"POSTGRESQL": '"psycopg[binary]"', "MYSQL": "pymysql", "SQL_SERVER": "python-tds"}[kind]
        raise SourceProblem(f"The part that talks to this kind of database is missing. Install it with: pip install {package}") from exc
    except Exception as exc:
        if type(exc).__name__ == "PermissionDeniedError":
            raise
        raise _in_plain_words(exc, host) from exc


def _known_offices() -> str:
    return ssl.get_default_verify_paths().cafile or "/etc/ssl/certs/ca-certificates.crt"


def _postgresql(host: str, port: int, address: str, database: str, user: str, password: str, own_certificate: bool, plain: bool) -> Any:
    import psycopg

    mode = {"sslmode": "prefer"} if plain else {"sslmode": "require"} if own_certificate else {"sslmode": "verify-full", "sslrootcert": _known_offices()}
    connection = psycopg.connect(host=host, hostaddr=address, port=port, dbname=database, user=user, password=password, connect_timeout=10, **mode)  # type: ignore[arg-type]
    connection.read_only = True
    connection.execute(f"SET statement_timeout = {SECONDS * 1000}")
    return connection


def _mysql(host: str, port: int, address: str, database: str, user: str, password: str, own_certificate: bool, plain: bool) -> Any:
    import pymysql

    context = ssl.create_default_context()
    if own_certificate or plain:
        context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
    connection = pymysql.connect(
        host=host, port=port, user=user, password=password, database=database, ssl=context, charset="utf8mb4",
        connect_timeout=10, read_timeout=SECONDS, write_timeout=SECONDS, defer_connect=True)
    try:
        connection.connect(socket.create_connection((address, port), 10))
    except pymysql.err.OperationalError as exc:
        if not (plain and "SSL" in str(exc)):
            raise
        connection.ssl = False
        connection.connect(socket.create_connection((address, port), 10))
    if not plain and not isinstance(connection._sock, ssl.SSLSocket):
        connection.close()
        raise SourceProblem("This database does not offer an encrypted connection, so the password was not sent. Switch on TLS there, or use the campus program.")
    with connection.cursor() as cursor:
        cursor.execute("SET SESSION TRANSACTION READ ONLY")
        cursor.execute("START TRANSACTION READ ONLY")
    return connection


def _sql_server(host: str, port: int, address: str, database: str, user: str, password: str, own_certificate: bool, plain: bool) -> Any:
    import pytds

    if own_certificate and not plain:
        raise SourceProblem("For SQL Server a certificate from a known office is needed, as Azure has it. Otherwise use the campus program.")
    secure = {} if plain else {"cafile": _known_offices(), "validate_host": True}
    return pytds.connect(
        dsn=host, port=port, database=database, user=user, password=password, timeout=SECONDS, login_timeout=10, autocommit=False, readonly=True,
        sock=socket.create_connection((address, port), 10), **secure)


def _in_plain_words(exc: Exception, host: str) -> SourceProblem:
    text = f"{type(exc).__name__} {exc}".lower()
    for words, sentence in (
        (("certificate", "self-signed", "self signed"), "The database shows a certificate that no known office signed. If it is your own database, tick 'It uses its own certificate'."),
        (("does not support ssl", "ssl is required", "does not support tls"), "This database does not offer an encrypted connection, so the password was not sent. Switch on TLS there, or use the campus program."),
        (("password", "access denied", "login failed", "authentication"), "The user name or the password is not right, or this login may not open this database."),
        (("unknown database", "does not exist", "cannot open database"), "There is no database or table with this name."),
        (("permission denied", "command denied", "not authorized"), "This login may not read this table."),
        (("statement timeout", "canceling statement", "lost connection", "max_statement_time"), "The database took too long to answer. Ask for a view that holds only this term."),
        (("timeout", "timed out", "refused", "unreachable", "gaierror", "not known", "no route", "resolve"),
         f"{host or 'The database'} cannot be reached from here. If it is only reachable inside the campus, use the campus program."),
    ):
        if any(word in text for word in words):
            return SourceProblem(sentence)
    return SourceProblem("The database could not be read. Please check the address, the login and the table.")

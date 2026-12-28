"""
Reads the timetable, the rooms or the list of the attendance machines from a database inside the campus and sends the
finished lines to OmniSpace.

    pip install "psycopg[binary]" pymysql python-tds openpyxl      (only what your database needs)
    python omnispace_campus.py --setup       asks everything once
    python omnispace_campus.py --show        shows what would be sent
    python omnispace_campus.py               reads and sends once; put this into cron or the Task Scheduler
    python omnispace_campus.py --every 6     stays running and sends every 6 hours; for attendance: --every 5m

The address and the password of the database stay on this computer, in omnispace_campus.json. Only course, room, day,
times and numbers of people are sent, never a name. For attendance: the number of the person, the time and the room, never
a name, a picture or a fingerprint.
"""
# The part above and this import are replaced by backend/source_reader.py when the program is downloaded.
from __future__ import annotations

import argparse
import datetime as dt
import getpass
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List

from backend import source_reader
from backend.source_reader import (
    KNOWN_NAMES,
    PORTS,
    SourceProblem,
    best_first,
    guess,
    links,
    open_database,
    punch_lines,
    room_lines,
    tables_of_these_days,
    text_of,
    timetable_lines,
)

START = "# ---- the program ----"


def text() -> str:
    """The whole program as one file."""
    here = Path(__file__).read_text(encoding="utf-8")
    reader = Path(source_reader.__file__).read_text(encoding="utf-8")
    _, _, after = reader.partition('"""\n\nfrom __future__ import annotations\n')
    doc = here[:here.index('"""\n', 5) + 4]
    more = "import argparse\nimport getpass\nimport json\nimport os\nimport sys\nimport time\nimport urllib.error\nimport urllib.request\nfrom pathlib import Path\n"
    return f"{doc}\nfrom __future__ import annotations\n\n{more}{after.lstrip()}\n\n{here[here.rindex(START):]}"


# ---- the program ----
SETTINGS = "omnispace_campus.json"
SENT = "omnispace_campus.sent.json"  # what was sent in the last days, so that nothing is sent twice
LOOK_BACK = dt.timedelta(days=2)  # a machine that was offline gives its list later


def _ask(question: str, usual: str = "") -> str:
    return input(f"{question}{f' [{usual}]' if usual else ''}: ").strip() or usual


def _open(settings: Dict[str, Any]) -> Any:
    place = settings["database"]
    return open_database(
        place["kind"], place["host"], place["database"], place["user"], place["password"], int(place["port"]), own_certificate=True, plain=True)


def setup() -> None:
    what = {"r": "ROOMS", "a": "ATTENDANCE"}.get(_ask("What is read: timetable, rooms or attendance?", "timetable").lower()[:1], "TIMETABLE")
    print("OmniSpace: open " + ("Attendance > Settings > Smart attendance machines." if what == "ATTENDANCE" else "Timetable and booking > Import a timetable > From your own system, choose 'A database inside our campus'."))
    settings: Dict[str, Any] = {
        "omnispace": _ask("Address of OmniSpace, for example https://campus.example.org").rstrip("/"),
        "institution": _ask("Institution (shown there)"), "source": "" if what == "ATTENDANCE" else _ask("Number of the source (shown there, src-...)"),
        "key": getpass.getpass(f"Key (made under Room sensors for {'attendance' if what == 'ATTENDANCE' else 'timetables and other lists'}, it is not shown while you type): ").strip(), "what": what,
    }
    kind_of_table = "PUNCHES" if what == "ATTENDANCE" else what
    kinds, old = list(PORTS), {"kind": "MYSQL", "host": "localhost", "port": "", "database": "", "user": ""}
    while True:
        kind = kinds[int(_ask("Database: " + ", ".join(f"{n} {k}" for n, k in enumerate(kinds, 1)), str(kinds.index(old["kind"]) + 1))) - 1]
        settings["database"] = old = {
            "kind": kind, "host": _ask("Its address", old["host"]), "port": _ask("Port", old["port"] or str(PORTS[kind])), "database": _ask("Name of the database", old["database"]),
            "user": _ask("User (one that may only read)", old["user"]), "password": getpass.getpass("Password (not shown): ")}
        try:
            _open(settings).__exit__()
            break
        except SourceProblem as problem:
            print(f"\n{problem}\nTry again, or press Ctrl+C to stop.\n")
    with _open(settings) as database:
        tables = best_first(database.tables(), kind_of_table)
        for number, table in enumerate(tables[:15], 1):
            print(f"  {number:2}  {table.name}: {', '.join(table.columns[:8])}")
        table = tables[int(_ask("Which table? Its number", "1")) - 1]
        columns = guess(table.columns, kind_of_table)
        for meaning in KNOWN_NAMES[kind_of_table]:
            answer = _ask(f"  Column for {meaning.replace('_', ' ')} (- for none)", columns.get(meaning, "-"))
            columns.pop(meaning, None)
            if answer != "-":
                columns[meaning] = answer
        settings.update(table=table.name, columns=columns, links={c: x for c, x in links(table, tables).items() if c in columns.values()}, periods={})
    for column, link in settings["links"].items():
        print(f"  {column} is a number of {link['table']}; its text is taken from {link['text']}.")
    if what == "ATTENDANCE" and "device" in columns:
        print("  Which machine stands at the door of which room? Leave out those at a gate. Leave it empty to finish.")
        settings["rooms"] = {}
        while True:
            device = _ask(f"  {columns['device']} of the machine")
            if not device:
                break
            settings["rooms"][device] = _ask("  Room")
    if "period" in columns and "start_time" not in columns:
        print("  When does each period begin and end? For example 09:00-09:50. Leave it empty to finish.")
        while True:
            name = _ask("  Period")
            if not name:
                break
            begin, _, end = _ask("  From-to").partition("-")
            settings["periods"][name] = [begin.strip(), end.strip()]
    with open(os.open(SETTINGS, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as file:
        json.dump(settings, file, indent=1)
    print(f"Saved in {SETTINGS}, only for you. Now try: python {sys.argv[0]} --show")


def read(settings: Dict[str, Any]) -> List[Dict[str, Any]]:
    columns = settings["columns"]
    with _open(settings) as database:
        names = {}
        for meaning, column in columns.items():
            link = settings.get("links", {}).get(column)
            if link:
                names[meaning] = {text_of(key): text_of(word) for key, word in database.read(link["table"], [link["key"], link["text"]]).rows}
        table = database.read(settings["table"], list(columns.values()))
    if settings["what"] == "ROOMS":
        return room_lines(table, columns)
    return timetable_lines(table, columns, periods=settings.get("periods"), names=names)[0]


def read_punches(settings: Dict[str, Any], now: dt.datetime) -> List[Dict[str, Any]]:
    """What the machines noted in the last two days."""
    columns, since = settings["columns"], now - LOOK_BACK
    found: List[Dict[str, Any]] = []
    with _open(settings) as database:
        for name in tables_of_these_days(settings["table"], database.tables(), (since, now)):
            found += punch_lines(database.read(name, list(columns.values()), since=(columns["at"], since), person=True), columns, settings.get("rooms", {}))
    return found


def send_punches(settings: Dict[str, Any], punches: List[Dict[str, Any]]) -> None:
    before = set(json.loads(Path(SENT).read_text(encoding="utf-8"))) if os.path.exists(SENT) else set()
    marks = {"|".join(sorted(p.values())): p for p in punches}
    new, used, not_used = [p for mark, p in marks.items() if mark not in before], 0, []
    for n in range(0, len(new), 1000):
        result = _post(settings, "attendance", {"events": new[n:n + 1000]})
        used, not_used = used + result["used"], [*not_used, *result["not_used"]]
    with open(os.open(SENT, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as file:
        json.dump(sorted(marks), file)
    print(f"{time.strftime('%Y-%m-%d %H:%M')}  {len(new)} new, {used} used.")
    for left in not_used[:5]:
        print(f"  not used: {left['person']}, {left['at'][:16]}: {left['why']}")


def _post(settings: Dict[str, Any], path: str, content: Dict[str, Any]) -> Dict[str, Any]:
    if not re.match(r"https://|http://(localhost|127\.0\.0\.1)[:/]?", settings["omnispace"]):
        raise SourceProblem("The address of OmniSpace must start with https://, so that nobody on the way can read the key.")
    request = urllib.request.Request(
        f"{settings['omnispace']}/api/v1/connectors/{settings['institution']}/{path}",
        data=json.dumps(content).encode(),
        headers={"Content-Type": "application/json", "X-Connector-Key": settings["key"]}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=120) as answer:
            return dict(json.load(answer))
    except urllib.error.HTTPError as exc:
        raise SourceProblem(f"OmniSpace did not take it ({exc.code}): {exc.read().decode(errors='replace')[:300]}") from exc
    except OSError as exc:
        raise SourceProblem(f"OmniSpace cannot be reached: {exc}") from exc


def send(settings: Dict[str, Any], lines: List[Dict[str, Any]]) -> None:
    result = _post(settings, "source-lines", {"source_id": settings["source"], "lines": lines})
    print(f"{time.strftime('%Y-%m-%d %H:%M')}  {result['lines']} lines sent. {result['problem'] or 'All good.'}")
    for left in result["left_out"][:10]:
        print(f"  left out: {left['detail']}")


def _hours(text: str) -> float:
    """'6' is six hours, '5m' five minutes."""
    return max(1.0, float(text[:-1])) / 60 if text.endswith("m") else float(text)


def main() -> int:
    options = argparse.ArgumentParser(description="Sends the timetable, the rooms or the attendance of this campus to OmniSpace.")
    options.add_argument("--setup", action="store_true", help="ask everything and save it")
    options.add_argument("--show", action="store_true", help="show the first lines, send nothing")
    options.add_argument("--every", type=_hours, metavar="HOURS", help="stay running and send again and again: 6 for hours, 5m for minutes")
    given = options.parse_args()
    if given.setup:
        try:
            setup()
        except KeyboardInterrupt:
            print("\nStopped. Nothing was saved.")
            return 1
        return 0
    if not os.path.exists(SETTINGS):
        print(f"Nothing is set up yet. Run: python {sys.argv[0]} --setup")
        return 1
    settings = json.loads(Path(SETTINGS).read_text(encoding="utf-8"))
    while True:
        try:
            machine = settings["what"] == "ATTENDANCE"
            lines = read_punches(settings, dt.datetime.now()) if machine else read(settings)
            if given.show:
                for line in lines[:10]:
                    print(line)
                print(f"{len(lines)} lines. Nothing was sent.")
                return 0
            send_punches(settings, lines) if machine else send(settings, lines)
        except SourceProblem as problem:
            print(f"{time.strftime('%Y-%m-%d %H:%M')}  {problem}", file=sys.stderr)
            if not given.every:
                return 1
        if not given.every:
            return 0
        time.sleep(max(0.0 if settings["what"] == "ATTENDANCE" else 0.25, given.every) * 3600)


if __name__ == "__main__":
    raise SystemExit(main())

"""
Reads the timetable or the rooms from a database inside the campus and sends the finished lines to OmniSpace.

    pip install "psycopg[binary]" pymysql python-tds openpyxl      (only what your database needs)
    python omnispace_campus.py --setup       asks everything once
    python omnispace_campus.py --show        shows what would be sent
    python omnispace_campus.py               reads and sends once; put this into cron or the Task Scheduler
    python omnispace_campus.py --every 6     stays running and sends every 6 hours

The address and the password of the database stay on this computer, in omnispace_campus.json. Only course, room, day,
times and numbers of people are sent, never a name.
"""
# The part above and this import are replaced by backend/source_reader.py when the program is downloaded.
from __future__ import annotations

import argparse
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
    room_lines,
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


def _ask(question: str, usual: str = "") -> str:
    return input(f"{question}{f' [{usual}]' if usual else ''}: ").strip() or usual


def _open(settings: Dict[str, Any]) -> Any:
    place = settings["database"]
    return open_database(
        place["kind"], place["host"], place["database"], place["user"], place["password"], int(place["port"]), own_certificate=True, plain=True)


def setup() -> None:
    print("OmniSpace: open Timetable and booking > Import a timetable > From your own system, choose 'A database inside our campus'.")
    settings: Dict[str, Any] = {
        "omnispace": _ask("Address of OmniSpace, for example https://campus.example.org").rstrip("/"),
        "institution": _ask("Institution (shown there)"), "source": _ask("Number of the source (shown there, src-...)"),
        "key": getpass.getpass("Key (made under Room sensors, it is not shown while you type): ").strip(),
        "what": "ROOMS" if _ask("What is read, timetable or rooms?", "timetable").lower().startswith("r") else "TIMETABLE",
    }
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
        tables = best_first(database.tables(), settings["what"])
        for number, table in enumerate(tables[:15], 1):
            print(f"  {number:2}  {table.name}: {', '.join(table.columns[:8])}")
        table = tables[int(_ask("Which table? Its number", "1")) - 1]
        columns = guess(table.columns, settings["what"])
        for meaning in KNOWN_NAMES[settings["what"]]:
            answer = _ask(f"  Column for {meaning.replace('_', ' ')} (- for none)", columns.get(meaning, "-"))
            columns.pop(meaning, None)
            if answer != "-":
                columns[meaning] = answer
        settings.update(table=table.name, columns=columns, links={c: x for c, x in links(table, tables).items() if c in columns.values()}, periods={})
    for column, link in settings["links"].items():
        print(f"  {column} is a number of {link['table']}; its text is taken from {link['text']}.")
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


def send(settings: Dict[str, Any], lines: List[Dict[str, Any]]) -> None:
    if not re.match(r"https://|http://(localhost|127\.0\.0\.1)[:/]?", settings["omnispace"]):
        raise SourceProblem("The address of OmniSpace must start with https://, so that nobody on the way can read the key.")
    request = urllib.request.Request(
        f"{settings['omnispace']}/api/v1/connectors/{settings['institution']}/source-lines",
        data=json.dumps({"source_id": settings["source"], "lines": lines}).encode(),
        headers={"Content-Type": "application/json", "X-Connector-Key": settings["key"]}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=120) as answer:
            result = json.load(answer)
    except urllib.error.HTTPError as exc:
        raise SourceProblem(f"OmniSpace did not take it ({exc.code}): {exc.read().decode(errors='replace')[:300]}") from exc
    except OSError as exc:
        raise SourceProblem(f"OmniSpace cannot be reached: {exc}") from exc
    print(f"{time.strftime('%Y-%m-%d %H:%M')}  {result['lines']} lines sent. {result['problem'] or 'All good.'}")
    for left in result["left_out"][:10]:
        print(f"  left out: {left['detail']}")


def main() -> int:
    options = argparse.ArgumentParser(description="Sends the timetable or the rooms of this campus to OmniSpace.")
    options.add_argument("--setup", action="store_true", help="ask everything and save it")
    options.add_argument("--show", action="store_true", help="show the first lines, send nothing")
    options.add_argument("--every", type=float, metavar="HOURS", help="stay running and send again and again")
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
            lines = read(settings)
            if given.show:
                for line in lines[:10]:
                    print(line)
                print(f"{len(lines)} lines. Nothing was sent.")
                return 0
            send(settings, lines)
        except SourceProblem as problem:
            print(f"{time.strftime('%Y-%m-%d %H:%M')}  {problem}", file=sys.stderr)
            if not given.every:
                return 1
        if not given.every:
            return 0
        time.sleep(max(0.25, given.every) * 3600)


if __name__ == "__main__":
    raise SystemExit(main())

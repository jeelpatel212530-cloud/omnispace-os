"""
Reads the timetable, the rooms or the list of the attendance machines from a database inside the campus and sends the
finished lines to OmniSpace.

    pip install "psycopg[binary]" pymysql python-tds openpyxl      (only what your database needs)
    python omnispace_campus.py --setup       asks everything once
    python omnispace_campus.py --show        shows what would be sent
    python omnispace_campus.py               reads and sends once; put this into cron or the Task Scheduler
    python omnispace_campus.py --every 6     stays running and sends every 6 hours; for attendance: --every 5m

It can also lend this computer to OmniSpace for heavy work: planning rooms and exams on its processors, and a language model that
runs here (Ollama, vLLM), on its graphics card if it has one:

    pip install ortools                      (for planning)
    python omnispace_campus.py --setup       choose "computing"
    python omnispace_campus.py --compute     stays running and does what your institution asks for

The address and the password of the database stay on this computer, in omnispace_campus.json. Only course, room, day,
times and numbers of people are sent, never a name. For attendance: the number of the person, the time and the room, never
a name, a picture or a fingerprint.

It only calls OmniSpace, nobody can call in: no port has to be opened. With --compute it does four kinds of work and nothing else.
"""
# The part above and this import are replaced by backend/source_reader.py when the program is downloaded.
from __future__ import annotations

import argparse
import base64
import datetime as dt
import getpass
import gzip
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List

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
    more = "import argparse\nimport base64\nimport getpass\nimport gzip\nimport json\nimport os\nimport sys\nimport threading\nimport time\nimport urllib.error\nimport urllib.request\nfrom pathlib import Path\n"
    return f"{doc}\nfrom __future__ import annotations\n\n{more}{after.lstrip()}\n\n{here[here.rindex(START):]}"


# ---- the program ----
SETTINGS = "omnispace_campus.json"
COMPUTING = "omnispace_computing.json"
SENT = "omnispace_campus.sent.json"  # what was sent in the last days, so that nothing is sent twice
LOOK_BACK = dt.timedelta(days=2)  # a machine that was offline gives its list later


def _ask(question: str, usual: str = "") -> str:
    return input(f"{question}{f' [{usual}]' if usual else ''}: ").strip() or usual


def _save(name: str, content: Any) -> None:
    with open(os.open(name, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as file:
        json.dump(content, file, indent=1)


def _open(settings: Dict[str, Any]) -> Any:
    place = settings["database"]
    return open_database(
        place["kind"], place["host"], place["database"], place["user"], place["password"], int(place["port"]), own_certificate=True, plain=True)


def setup() -> None:
    what = {"r": "ROOMS", "a": "ATTENDANCE", "c": "COMPUTING"}.get(_ask("What is it for: timetable, rooms, attendance or computing?", "timetable").lower()[:1], "TIMETABLE")
    if what == "COMPUTING":
        return setup_computing()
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
    _save(SETTINGS, settings)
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


# ---- heavy work for OmniSpace ----
def setup_computing() -> None:
    print("OmniSpace: open Our institution > Computers of our institution.")
    settings: Dict[str, Any] = {
        "omnispace": _ask("Address of OmniSpace, for example https://campus.example.org").rstrip("/"), "institution": _ask("Institution (shown there)"),
        "key": getpass.getpass("Key (made there, it is not shown while you type): ").strip(), "chat": "", "embed": "", "pictures": "", "model_url": ""}
    if _can_solve():
        print("  OR-Tools is here: this computer can plan rooms and exams.")
    else:
        print("  OR-Tools is not here, so this computer does not plan rooms and exams. To change that: pip install ortools")
    if _ask("Does a language model run on this computer or in your network (Ollama, vLLM)? yes or no", "no").lower().startswith("y"):
        settings["model_url"] = _ask("Its address, with /v1 at the end", "http://localhost:11434/v1").rstrip("/")
        settings["chat"] = _ask("Name of the model that answers questions, for example qwen3:14b (- for none)", "-").strip("-")
        settings["pictures"] = _ask("Name of a model that reads pictures of floor plans, for example qwen3-vl:4b-instruct (- for none)", "-").strip("-")
        settings["embed"] = _ask("Name of a model that finds documents by their meaning, for example bge-m3 (- for none)", "-").strip("-")
    begin, _, end = _ask("From which hour to which hour should it be ready? Outside these hours it asks for nothing, so that a free server can sleep", "8-18").partition("-")
    settings["hours"] = [int(begin), int(end)]
    _save(COMPUTING, settings)
    print(f"Saved in {COMPUTING}, only for you. Now start it: python {sys.argv[0]} --compute")


def _can_solve() -> bool:
    try:
        from ortools.sat.python import cp_model  # noqa: F401
    except ImportError:
        return False
    return True


def packed(numbers: List[int]) -> str:
    return base64.b64encode(gzip.compress(json.dumps(numbers).encode())).decode()


def _solve(content: Dict[str, Any]) -> Dict[str, Any]:
    """A model of OR-Tools: only numbers, nothing in it says what they mean. All processors of this computer work on it."""
    from ortools.sat.python import cp_model

    model, solver = cp_model.CpModel(), cp_model.CpSolver()
    if not model.proto.parse_text_format(gzip.decompress(base64.b64decode(content["model"])).decode()):
        raise ValueError("The task did not arrive completely, or OR-Tools here is older than on the server: pip install --upgrade ortools")
    solver.parameters.max_time_in_seconds = float(content["seconds"])
    solver.parameters.num_workers = max(1, min(32, os.cpu_count() or 1))
    solver.parameters.random_seed = int(content.get("seed", 0))
    status = solver.solve(model)
    good = status in (cp_model.OPTIMAL, cp_model.FEASIBLE)
    return {"status": int(status), "objective": solver.objective_value if good else 0.0, "solution": packed(list(solver.response_proto.solution)) if good else packed([])}


def _ask_model(url: str, body: Dict[str, Any], seconds: float) -> Dict[str, Any]:
    request = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(request, timeout=seconds) as answer:
        return dict(json.load(answer))


def do(settings: Dict[str, Any], job: Dict[str, Any]) -> Dict[str, Any]:
    kind, content = job["kind"], job["content"]
    if kind == "solve":
        return _solve(content)
    if kind not in ("chat", "embed", "pictures") or not settings.get(kind):
        raise ValueError("This computer does not do that.")
    # The model and the address are those of this computer, whatever the task says.
    thinking, think_first = settings.get("thinking", True), bool(content.get("think_first"))  # "sums": only when the assistant asks for it
    content = {k: v for k, v in content.items() if k != "think_first"}
    at_once = {"reasoning_effort": "none"} if kind != "embed" and (not thinking or thinking == "sums" and not think_first) else {}
    return _ask_model(f"{settings['model_url']}/{'embeddings' if kind == 'embed' else 'chat/completions'}", {**content, **at_once, "model": settings[kind]}, float(job["seconds"]))


def about_this_computer() -> str:
    """For the page of the admin: processors, and the graphics card if there is one."""
    card = ""
    try:
        import subprocess
        card = subprocess.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"], capture_output=True, text=True, timeout=5).stdout.strip().splitlines()[0]
    except (OSError, IndexError, subprocess.SubprocessError):
        pass
    return f"{os.cpu_count() or 1} processors{f', {card}' if card else ''}"


def serve(settings: Dict[str, Any], kinds: List[str], stop: Callable[[], bool] = lambda: False) -> None:
    """Ask for work of these kinds, do it, bring the answer, again and again."""
    offers = {**({"solve": "OR-Tools"} if _can_solve() else {}), **{k: settings[k] for k in ("chat", "embed", "pictures") if settings.get(k)}, "about": about_this_computer()}
    wants = [k for k in kinds if k in offers]
    said = ""
    while wants and not stop():
        begin, end = settings.get("hours") or [0, 24]
        if not begin <= dt.datetime.now().hour < end:
            time.sleep(60)
            continue
        try:
            job = _post(settings, "jobs/take", {"offers": offers, "wants": wants, "wait": 20})["job"]
            if said:
                print(f"{time.strftime('%Y-%m-%d %H:%M')}  Connected again.")
                said = ""
        except SourceProblem as problem:
            if str(problem) != said:
                print(f"{time.strftime('%Y-%m-%d %H:%M')}  {problem}", file=sys.stderr)
            said = str(problem)
            time.sleep(15)
            continue
        if not job:
            continue
        began, answer, wrong = time.monotonic(), None, ""
        try:
            answer = do(settings, job)
        except Exception as exc:  # whatever it is, OmniSpace is told and this program goes on
            wrong = f"{type(exc).__name__}: {str(exc)[:200]}"
        print(f"{time.strftime('%Y-%m-%d %H:%M')}  {job['kind']}: {wrong or 'done'}, {time.monotonic() - began:.1f} s")
        try:
            _post(settings, f"jobs/{job['job_id']}/done", {"answer": answer, "problem": wrong})
        except SourceProblem as problem:
            print(f"{time.strftime('%Y-%m-%d %H:%M')}  The answer did not arrive: {problem}", file=sys.stderr)


def compute() -> int:
    if not os.path.exists(COMPUTING):
        print(f"Nothing is set up yet. Run: python {sys.argv[0]} --setup and choose computing.")
        return 1
    settings = json.loads(Path(COMPUTING).read_text(encoding="utf-8"))
    print(f"This computer works for {settings['institution']} now: {about_this_computer()}. Stop it with Ctrl+C.")
    # One for planning, one for the language model: a long plan keeps nobody waiting who asked a question.
    threading.Thread(target=serve, args=(settings, ["solve"]), daemon=True).start()
    threading.Thread(target=serve, args=(settings, ["chat", "embed", "pictures"]), daemon=True).start()
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        return 0


def _hours(text: str) -> float:
    """'6' is six hours, '5m' five minutes."""
    return max(1.0, float(text[:-1])) / 60 if text.endswith("m") else float(text)


def main() -> int:
    options = argparse.ArgumentParser(description="Sends the timetable, the rooms or the attendance of this campus to OmniSpace, or works for it.")
    options.add_argument("--setup", action="store_true", help="ask everything and save it")
    options.add_argument("--show", action="store_true", help="show the first lines, send nothing")
    options.add_argument("--every", type=_hours, metavar="HOURS", help="stay running and send again and again: 6 for hours, 5m for minutes")
    options.add_argument("--compute", action="store_true", help="stay running and do heavy work for OmniSpace on this computer")
    given = options.parse_args()
    if given.compute:
        return compute()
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

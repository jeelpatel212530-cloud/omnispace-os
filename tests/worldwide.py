"""
One large organisation with branches in many countries, all invented: how much memory it takes and how fast it answers.

    python -m tests.worldwide --branches 60 --size 11 [--report file.md]

It starts the test institution on this computer (scripts/test_campus.py) in a folder of its own, adds the branches through the app, fills them by
copying the rooms and classes of the test institution (27 rooms and 504 classes, `size` times for every branch), and measures. Takes about a minute.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path
from typing import Any, Dict, List, Tuple

ROOT = Path(__file__).resolve().parent.parent
PORT = 8791
MAIN = "test-campus-university"
COPIED = {"buildings": "building_id", "floors": "floor_id", "zones": "zone_id", "spaces": "space_id", "space_live_state": "space_id", "schedules": "event_id", "assets": "asset_id"}


def start(folder: str) -> Tuple[subprocess.Popen, float]:
    env = {**os.environ, "PYTHONPATH": folder, "RATE_LIMIT_DEFAULT_RPM": "100000", "RATE_LIMIT_WRITE_RPM": "100000", "RATE_LIMIT_AUTH_RPM": "100000", "OPENAI_API_KEY": "", "ANTHROPIC_API_KEY": ""}
    began = time.monotonic()
    with open(f"{folder}/log.txt", "w") as log:
        server = subprocess.Popen([sys.executable, "scripts/test_campus.py", "--port", str(PORT)], cwd=folder, env=env, stdout=log, stderr=subprocess.STDOUT)
    while time.monotonic() - began < 240 and server.poll() is None:
        if "Open http" in Path(f"{folder}/log.txt").read_text():
            return server, time.monotonic() - began
        time.sleep(0.05)
    server.kill()
    raise SystemExit("The test institution did not start:\n" + Path(f"{folder}/log.txt").read_text()[-2000:])


def stop(server: subprocess.Popen) -> None:
    server.terminate()
    server.wait(30)


def memory(server: subprocess.Popen, what: str = "VmRSS") -> int:
    """MB. What the system says a process holds now (VmRSS), or held at most (VmHWM)."""
    return int(next(line for line in Path(f"/proc/{server.pid}/status").read_text().splitlines() if line.startswith(what)).split()[1]) // 1024


class Person:
    def __init__(self, who: str) -> None:
        self.open = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar())).open
        self.open(f"http://127.0.0.1:{PORT}/test-login/{who}", timeout=60).read()

    def ask(self, method: str, path: str, body: Any = None, branch: str = "") -> Tuple[Any, float]:
        headers = {"Content-Type": "application/json", **({"X-Branch": branch} if branch else {})}
        request = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", method=method, data=None if body is None else json.dumps(body).encode(), headers=headers)
        began = time.perf_counter()
        try:
            with self.open(request, timeout=120) as answer:
                text = answer.read()
        except urllib.error.HTTPError as exc:
            raise SystemExit(f"{method} {path}: {exc.code} {exc.read().decode()[:300]}") from None
        return json.loads(text), (time.perf_counter() - began) * 1000


def places(count: int) -> List[Dict[str, str]]:
    """Invented branches, one per time zone, spread over the countries of the world."""
    countries = json.loads((ROOT / "frontend" / "world.json").read_text(encoding="utf-8"))["countries"]
    zones = [(code, zone) for code, said in countries.items() for zone in said["zones"]]
    step = len(zones) / count
    return [{"name": f"{zones[int(n * step)][1].split('/')[-1].replace('_', ' ')} {n}", "country": zones[int(n * step)][0], "timezone": zones[int(n * step)][1]} for n in range(count)]


def fill(database: str, branches: List[str], size: int) -> Dict[str, int]:
    """Rooms, classes and people for every branch, written the way the app keeps them."""
    db, made = sqlite3.connect(database), {"rooms": 0, "classes": 0, "people": 0}
    rows = {name: [json.loads(body) for (body,) in db.execute("SELECT body FROM omnispace_records WHERE tenant_id = ? AND collection = ? AND body IS NOT NULL", (MAIN, name))] for name in COPIED}
    ids = set(COPIED.values())
    for number, branch in enumerate(branches):
        new = []
        for copy in range(size):
            mark = f"-w{number}-{copy}"
            for name, key in COPIED.items():
                for record in rows[name]:
                    record = {**record, "tenant_id": branch, **{k: f"{record[k]}{mark}" for k in ids if record.get(k)}}
                    if "code" in record:
                        record["code"] = f"{record['code']}/{copy}"
                    if name == "buildings":
                        record["name"] = f"{record['name']} {copy + 1}"
                    new.append((branch, name, record[key], json.dumps(record)))
        member = {"tenant_id": branch, "role": "STANDARD_USER", "department": "", "permissions": [], "status": "ACTIVE", "created_at": "2026-12-01T08:00:00+00:00", "custom_role_ids": [], "individual_permissions": {}}
        for n in range(size * 20):
            new.append((branch, "governance_state", f"org_members/mem-{number}-{n}", json.dumps({**member, "member_id": f"mem-{number}-{n}", "display_name": f"Person {n}", "email": f"person{n}@branch{number}.invalid"})))
        (seq,) = db.execute("UPDATE omnispace_versions SET seq = seq + 1 WHERE tenant_id = ? RETURNING seq", (branch,)).fetchone()
        db.executemany("INSERT INTO omnispace_records (tenant_id, collection, record_id, body, seq) VALUES (?, ?, ?, ?, ?)", [(*row, seq) for row in new])
        made["rooms"] += len(rows["spaces"]) * size
        made["classes"] += len(rows["schedules"]) * size
        made["people"] += size * 20
    db.commit()
    db.close()
    return made


def middle(person: Person, method: str, path: str, body: Any = None, branch: str = "", times: int = 7) -> float:
    return statistics.median(person.ask(method, path, body, branch)[1] for _ in range(times))


def measure(count: int, size: int) -> Dict[str, Any]:
    folder = tempfile.mkdtemp(prefix="omnispace-world-")
    shutil.copytree(ROOT / "scripts", f"{folder}/scripts")
    for name in ("backend", "frontend", "db"):
        os.symlink(ROOT / name, f"{folder}/{name}")
    found: Dict[str, Any] = {}
    server, _ = start(folder)
    try:
        found["one campus, memory MB"] = memory(server)
        owner = Person("institution-owner")
        owner.ask("PATCH", f"/api/v1/branches/{MAIN}/{MAIN}", {"name": "Main campus", "country": "IN", "city": "Ahmedabad", "timezone": "Asia/Kolkata"})
        branches, took = [], []
        for place in places(count):
            made, ms = owner.ask("POST", f"/api/v1/branches/{MAIN}", place)
            branches.append(made["tenant_id"])
            took.append(ms)
        found["adding a branch, ms"] = round(statistics.median(took))
        stop(server)
        found.update(fill(f"{folder}/data/test_campus.db", branches, size))
        found["database MB"] = os.path.getsize(f"{folder}/data/test_campus.db") // 2**20

        server, seconds = start(folder)
        found["start, seconds"], found["after start, memory MB"], found["at most while starting, MB"] = round(seconds, 1), memory(server), memory(server, "VmHWM")
        owner, student = Person("institution-owner"), Person("student")
        found["all branches on one page, ms"] = round(middle(owner, "GET", f"/api/v1/branches/{MAIN}"))
        found["main campus, everything a page needs, ms"] = round(middle(student, "GET", f"/api/v1/state?tenant_id={MAIN}"))
        found["another branch opened for the first time, ms"] = round(statistics.median(student.ask("GET", f"/api/v1/state?tenant_id={b}")[1] for b in branches[:5]))
        found["a branch that is open already, ms"] = round(middle(student, "GET", f"/api/v1/state?tenant_id={branches[0]}"))
        question = {"tenant_id": MAIN, "role": "", "prompt": "Which rooms are free now?"}
        found["a question to the assistant, ms"] = round(middle(student, "POST", "/api/v1/copilot/chat", question))
        found["after opening five, memory MB"] = memory(server)
        for branch in branches[5:]:
            student.ask("GET", f"/api/v1/state?tenant_id={branch}")
        found["after opening all one after the other, memory MB"] = memory(server)
        found["at most, MB"] = memory(server, "VmHWM")
    finally:
        stop(server)
        shutil.rmtree(folder, ignore_errors=True)
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--branches", type=int, default=60)
    parser.add_argument("--size", type=int, default=11, help="how many times the 27 rooms and 504 classes of the test institution for every branch")
    parser.add_argument("--report", default="")
    args = parser.parse_args()
    lines = [f"- {name}: {value:,}" for name, value in measure(args.branches, args.size).items()]
    text = "\n".join([f"{args.branches} branches", "", *lines, ""])
    print(text)
    if args.report:
        Path(args.report).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()

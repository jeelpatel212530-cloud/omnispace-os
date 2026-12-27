"""
How fast the server answers, measured on the test campus (invented data, one worker process, SQLite, this computer):

    python -m tests.benchmarks report.md

Takes about a minute. Solving exams, giving rooms to classes and language models are measured separately, see the report.
"""

from __future__ import annotations

import json
import platform
import random
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple

from tests.e2e.test_daily_jobs import _start

PORT = 8790
BASE = f"http://127.0.0.1:{PORT}"
SECONDS = 6  # for each number of people


class Person:
    def __init__(self, who: str) -> None:
        self.open = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar())).open
        self.open(f"{BASE}/test-login/{who}", timeout=30).read()

    def ask(self, method: str, path: str, body: Any = None) -> Tuple[int, Any, float]:
        request = urllib.request.Request(BASE + path, method=method, data=None if body is None else json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        began = time.perf_counter()
        try:
            with self.open(request, timeout=60) as answer:
                status, text = answer.status, answer.read()
        except urllib.error.HTTPError as exc:
            status, text = exc.code, exc.read()
        return status, text, time.perf_counter() - began


def spread(took: List[float]) -> Tuple[float, float]:
    took = sorted(took)
    return statistics.median(took) * 1000, took[min(len(took) - 1, int(len(took) * 0.95))] * 1000


def used(pid: int) -> Tuple[float, str]:
    memory, cpu = subprocess.run(["ps", "-o", "rss=,time=", "-p", str(pid)], capture_output=True, text=True, check=True).stdout.split()  # noqa: S603, S607
    return int(memory) / 1024, cpu


def main(path: str) -> None:
    folder = tempfile.mkdtemp(prefix="omnispace-bench-")
    server = _start(folder, PORT)
    try:
        lines = ["## How fast the server answers", "", f"{platform.platform()}, Python {platform.python_version()}, one worker, SQLite. Asked from the same computer, so without a network.", ""]
        people = {who: Person(who) for who in ("student", "teacher", "manager", "institution-owner")}
        me = json.loads(people["manager"].ask("GET", "/api/auth/me")[1])
        tenant = me["user"]["tenant_id"]
        state = json.loads(people["manager"].ask("GET", f"/api/v1/state?tenant_id={tenant}")[1])
        day = time.strftime("%Y-%m-%d", time.localtime(time.time() + 20 * 86400))
        rnd = random.Random(1)  # noqa: S311

        def book(person: Person) -> Tuple[int, Any, float]:
            hour, minute = rnd.randint(6, 20), rnd.choice((0, 15, 30))
            return person.ask("POST", "/api/v1/scheduler/book", {"tenant_id": tenant, "role": "", "course_code": "BENCH", "title": "Bench", "min_capacity": 1, "priority_weight": 50,
                                                                "start_time": f"{day}T{hour:02d}:{minute:02d}", "end_time": f"{day}T{hour:02d}:{minute + 14:02d}"})

        kinds: Dict[str, Tuple[str, Callable[[Person], Tuple[int, Any, float]]]] = {
            "Everything a page needs (`/state`)": ("student", lambda p: p.ask("GET", f"/api/v1/state?tenant_id={tenant}")),
            "Free rooms": ("teacher", lambda p: p.ask("GET", f"/api/v1/scheduler/free-rooms?tenant_id={tenant}")),
            "A question to the assistant, without a model": ("student", lambda p: p.ask("POST", "/api/v1/copilot/chat", {"tenant_id": tenant, "role": "", "prompt": "Which rooms are free for 40 people?"})),
            "Tasks and approvals": ("manager", lambda p: p.ask("GET", f"/api/v1/tasks/{tenant}")),
            "Look ahead": ("manager", lambda p: p.ask("GET", f"/api/v1/foresight/{tenant}?measure=hours")),
            "Booking a room (saved)": ("teacher", book),
        }

        def table(title: str, times: int) -> None:
            lines.extend([f"### {title}", "", "| What | Asked | Middle | 95 of 100 within | Refused or failed |", "| --- | --- | --- | --- | --- |"])
            for name, (who, do) in kinds.items():
                answers = [do(people[who]) for _ in range(times)]
                middle, most = spread([a[2] for a in answers])
                lines.append(f"| {name} | {times} | {middle:.0f} ms | {most:.0f} ms | {sum(a[0] >= 400 for a in answers)} |")
            lines.append("")

        table(f"{len(state['spaces'])} rooms", 60)
        admin, first = people["institution-owner"], state["spaces"][0]
        for n in range(400):
            status, text, _ = admin.ask("POST", "/api/v1/grid-builder/spaces", {"tenant_id": tenant, "role": "", "building_id": first["building_id"], "floor_id": first["floor_id"], "zone_id": first["zone_id"],
                                                                              "code": f"BIG{n}", "name": f"Room {n}", "space_type": "classroom", "capacity": 40})
            assert status == 200, text
        table(f"{len(state['spaces']) + 400} rooms", 30)

        lines += [f"### Many people at once, {len(state['spaces']) + 400} rooms", "", "Nine of ten requests read, one books a room. Nobody waits between two requests, so one line here stands for many more real people.", "",
                  "| At once | Requests a second | Middle | 95 of 100 within | Server errors |", "| --- | --- | --- | --- | --- |"]
        reads = [name for name in kinds if "Booking" not in name]
        for many in (1, 10, 40):
            took: List[Tuple[int, float]] = []
            until = time.perf_counter() + SECONDS

            def work(until: float = until, took: List[Tuple[int, float]] = took) -> None:
                mine = {who: Person(who) for who in people}
                while time.perf_counter() < until:
                    who, do = kinds["Booking a room (saved)" if rnd.random() < 0.1 else rnd.choice(reads)]
                    status, _, seconds = do(mine[who])
                    took.append((status, seconds))

            threads = [threading.Thread(target=work) for _ in range(many)]
            began = time.perf_counter()
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            middle, most = spread([s for _, s in took])
            lines.append(f"| {many} | {len(took) / (time.perf_counter() - began):.0f} | {middle:.0f} ms | {most:.0f} ms | {sum(s >= 500 for s, _ in took)} |")
        memory, cpu = used(server.pid)
        size = sum(f.stat().st_size for f in Path(folder).rglob("*.db*") if f.is_file() and not f.is_symlink()) / 1e6
        lines += ["", f"After all of this the server used {memory:.0f} MB of memory and had computed for {cpu} (minutes:seconds). The database was {size:.1f} MB."]
        Path(path).write_text("\n".join(lines) + "\n")
        print("\n".join(lines))
    finally:
        server.terminate()
        server.wait(20)
        shutil.rmtree(folder, ignore_errors=True)


if __name__ == "__main__":
    main(sys.argv[1])

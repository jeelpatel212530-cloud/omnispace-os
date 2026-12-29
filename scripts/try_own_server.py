#!/usr/bin/env python3
"""
A first day at an own server that has just been installed and is still empty: the admin signs in with the code, draws a building, lets a
teacher in, the teacher books, rooms are planned, a document is read, and the language model answers if there is one. Needs nothing
but Python. Never on a server that people use: it leaves its building and its teacher there.

    FIRST_ADMIN_CODE=... python3 scripts/try_own_server.py https://localhost admin@campus.edu [first|again] [name of the language model]

"again" only looks whether everything of the first time is still there: after a restart, an update or a restored backup.
"""

from __future__ import annotations

import base64
import http.cookiejar
import json
import os
import re
import ssl
import statistics
import struct
import sys
import time
import urllib.error
import urllib.request
import zlib
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

RULES = """Rules for booking the main hall. The main hall may be booked for private events only with the written consent of the registrar.
The fee for private events is 4,500 rupees for each evening. Music has to end at 22:30.
Library rules. Books may be kept for 21 days. The fine for a late book is 2 rupees a day."""
# question, what has to be in a good answer
QUESTIONS = [
    ("Who has to agree before the main hall is given out for a wedding?", "registrar"),
    ("¿Cuánto cuesta usar el salón principal para un evento privado?", r"(?=[\s\S]*\b(?:el|cuesta|costo|rupias|por)\b)(?=[\s\S]*4[.,]?500)"),
    ("मुख्य हॉल में संगीत कब तक बज सकता है?", r"(?=[\s\S]*[\u0900-\u097f]{3})(?=[\s\S]*(?:22:30|10:30))"),
    ("I have 20 people for our chess club, which of our rooms would you take and why?", r"[A-Z]*\d{3}"),
    ("What do I pay if I bring a library book back 5 days late?", r"\b(?:10|2) rupees|₹ ?(?:10|2)\b"),
]
PASSWORDS = {"admin": "three green kettles 91", "teacher": "seven quiet lanterns 42"}  # nosec B105 - made up, for an empty server
TEACHER = "teacher@try.invalid"
failed: List[str] = []


def say(good: bool, what: str, more: str = "") -> bool:
    print(f"{'ok     ' if good else 'FAILED '} {what}{f': {more}' if more else ''}", flush=True)
    if not good:
        failed.append(what)
    return good


class Person:
    def __init__(self, base: str) -> None:
        context = ssl.create_default_context()
        if base.startswith("https://localhost"):  # the proxy made its own certificate
            context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
        self.base = base
        self.open = urllib.request.build_opener(urllib.request.HTTPSHandler(context=context), urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())).open
        self.tenant = ""

    def ask(self, method: str, path: str, body: Optional[Dict[str, Any]] = None, seconds: float = 200) -> Tuple[int, Any]:
        request = urllib.request.Request(self.base + path, json.dumps(body).encode() if body is not None else None, {"Content-Type": "application/json"}, method=method)
        try:
            with self.open(request, timeout=seconds) as answer:
                status, text = answer.status, answer.read()
        except urllib.error.HTTPError as problem:
            status, text = problem.code, problem.read()
        try:
            return status, json.loads(text)
        except ValueError:
            return status, text.decode("utf-8", "replace")

    def sign_in(self, email: str, password: str, code: str = "") -> int:
        status, _ = self.ask("POST", "/api/v1/auth/password", {"email": email, "password": password, "code": code})
        if status == 200:
            _, me = self.ask("GET", "/api/auth/me")
            self.tenant = me["user"]["tenant_id"]
        return status

    def state(self) -> Dict[str, Any]:
        return self.ask("GET", f"/api/v1/state?tenant_id={self.tenant}")[1]


def plan_as_png() -> bytes:
    """A floor plan with six rooms on both sides of a corridor, each with a door."""
    wide, high, wall = 1250, 850, 12
    rows = [bytearray(b"\xff" * wide) for _ in range(high)]

    def paint(x0: int, y0: int, x1: int, y1: int, ink: int) -> None:
        for y in range(y0, y1):
            rows[y][x0:x1] = bytes([ink]) * (x1 - x0)

    for top, low, door in ((100, 380, 380), (460, 740, 460)):
        for x in (100, 450, 800, 1150):
            paint(x - wall // 2, top, x + wall // 2, low, 0)
        for y in (top, low):
            paint(100 - wall // 2, y - wall // 2, 1150 + wall // 2, y + wall // 2, 0)
        for x in (100, 450, 800):
            paint(x + 40, door - wall // 2, x + 85, door + wall // 2, 255)
    data = zlib.compress(b"".join(b"\0" + bytes(row) for row in rows))
    parts = ((b"IHDR", struct.pack(">IIBBBBB", wide, high, 8, 0, 0, 0, 0)), (b"IDAT", data), (b"IEND", b""))
    return b"\x89PNG\r\n\x1a\n" + b"".join(struct.pack(">I", len(body)) + name + body + struct.pack(">I", zlib.crc32(name + body)) for name, body in parts)


def first(base: str, email: str) -> None:
    code = os.environ["FIRST_ADMIN_CODE"]
    admin = Person(base)
    say(Person(base).sign_in(email, "not the password 77") == 401, "a wrong password is refused")
    if not say(admin.sign_in(email, PASSWORDS["admin"], code) == 200, "the admin signs in with the code, without Google"):
        return
    say(Person(base).sign_in(email, "another password 55", code) == 401, "the code works only once")
    t = admin.tenant

    began = time.monotonic()
    status, plan = admin.ask("POST", f"/api/v1/building-plans/{t}", {"text": "Two-floor block called Curie Block with 6 classrooms on each floor, one lecture hall for 120, stairs and 1 lift"})
    if say(status == 200, "a building is drawn from a sentence", f"{time.monotonic() - began:.2f} s" if status == 200 else str(plan)[:200]):
        status, said = admin.ask("POST", f"/api/v1/building-plans/{t}/{plan['plan_id']}/publish", {"version": plan["version"]})
        say(status == 200, "it is put into the campus", "" if status == 200 else str(said)[:200])
    began = time.monotonic()
    status, plan = admin.ask("POST", f"/api/v1/building-plans/{t}/drawing", {"filename": "plan.png", "file_base64": base64.b64encode(plan_as_png()).decode()})
    rooms = sum(p["kind"] != "corridor" for p in plan["layout"]["parts"]) if status == 200 else 0
    say(rooms == 6, "a picture of a floor plan is read", f"{rooms} of 6 rooms in {time.monotonic() - began:.1f} s" if status == 200 else str(plan)[:200])

    status, member = admin.ask("POST", f"/api/v1/governance/org/{t}/members", {"tenant_id": t, "role": "", "display_name": "Try Teacher", "email": TEACHER, "member_role": "INSTRUCTOR", "department": "Physics"})
    say(status == 200, "a teacher is invited", "" if status == 200 else str(member)[:200])
    status, given = admin.ask("POST", f"/api/v1/auth/{t}/codes/{member.get('member_id')}", {})
    teacher = Person(base)
    say(status == 200 and teacher.sign_in(TEACHER, PASSWORDS["teacher"], given["code"]) == 200, "the teacher signs in with a code of the admin", "" if status == 200 else str(given)[:200])

    rooms = {s["code"]: s for s in teacher.state().get("spaces", []) if s.get("building_name") == "Curie Block"}
    say(len(rooms) >= 13, "the teacher sees the rooms", f"{len(rooms)}")
    building = next(iter(rooms.values()))["building_id"]
    say(bool(teacher.ask("GET", f"/api/v1/buildings/{building}/model")[1].get("model")), "and the building, flat and in 3D")
    upstairs = next(s for s in rooms.values() if "2" in s["floor_name"])
    way = teacher.ask("GET", f"/api/v1/way?tenant_id={t}&to={upstairs['space_id']}&start=&step_free=true")[1]
    say("lift" in str(way).lower(), "and the way to a room upstairs without steps", " ".join(way["parts"][0]["steps"]) if way.get("parts") else str(way)[:200])

    day = date.today() + timedelta(days=2)
    status, said = teacher.ask("POST", "/api/v1/copilot/chat", {"tenant_id": t, "role": "", "prompt": f"Book {upstairs['code']} on {day.isoformat()} from 10 am to 11 am for a seminar with 20 people"})
    say(status == 200 and any(s["space_id"] == upstairs["space_id"] for s in booked(teacher, day)), "the teacher books a room by asking for it", str(said.get("response", said) if isinstance(said, dict) else said)[:160])
    say(teacher.ask("GET", f"/api/v1/connectors/{t}/keys")[0] == 403, "the teacher cannot reach what is for the admin")

    monday = date.today() + timedelta(days=14 - date.today().weekday())
    classes = [{"code": f"C{n}", "students": 20 + n % 15, "days": [n % 5], "start": f"{9 + n % 7:02d}:00", "end": f"{10 + n % 7:02d}:00", "groups": [f"G{n % 12}"]} for n in range(150)]
    status, plan = admin.ask("POST", f"/api/v1/room-plans/{t}/plans", {"name": "Try", "first_day": str(monday), "last_day": str(monday + timedelta(days=6)), "classes": classes, "weights": {}})
    began = time.monotonic()
    status, plan = admin.ask("POST", f"/api/v1/room-plans/{t}/plans/{plan.get('plan_id')}/solve", {}) if status == 200 else (status, plan)
    say(status == 200 and not plan["result"]["without_room"], "150 classes get rooms", f"{time.monotonic() - began:.1f} s" if status == 200 else str(plan)[:200])

    status, said = admin.ask("POST", f"/api/v1/knowledge/{t}", {"file_name": "rules.txt", "file_base64": base64.b64encode(RULES.encode()).decode()})
    say(status == 200, "a document with rules is taken in", "" if status == 200 else str(said)[:200])


def booked(person: Person, day: date) -> List[Dict[str, Any]]:
    return [s for s in person.state().get("schedules", []) if s["start_time"][:10] in (day.isoformat(), (day - timedelta(days=1)).isoformat())]


def model(base: str, email: str, name: str) -> None:
    admin = Person(base)
    admin.sign_in(email, PASSWORDS["admin"])
    t = admin.tenant
    status, said = admin.ask("PATCH", "/api/v1/organization/settings", {"tenant_id": t, "role": "", "ai_copilot_mode": "LOCAL_LLM"})
    say(status == 200, "the admin chooses the language model on the own server", "" if status == 200 else str(said)[:200])
    times, right, by_model = [], 0, 0
    for question, good in QUESTIONS:
        began = time.monotonic()
        status, said = admin.ask("POST", "/api/v1/copilot/chat", {"tenant_id": t, "role": "", "prompt": question})
        took = time.monotonic() - began
        text = str(said.get("response", said) if isinstance(said, dict) else said)
        fits, its = bool(re.search(good, text, re.I)), isinstance(said, dict) and said.get("llm_provider") == "local_llm"
        right, by_model = right + fits, by_model + its
        if its:
            times.append(took)
        print(f"        {'right' if fits else 'WRONG'}, {took:.1f} s, by {'the model' if its else 'the rules'}: {question}\n            {re.sub(chr(10), ' ', text)[:300]}", flush=True)
        if not fits and isinstance(said, dict):
            print("            it asked:", json.dumps([[x.get("tool"), x.get("args")] for x in said.get("tool_traces", [])], ensure_ascii=False)[:500], flush=True)
    say(by_model >= 3, f"the language model {name} answers", f"{by_model} of {len(QUESTIONS)}" + (f", {statistics.median(times):.1f} s in the middle" if times else ""))
    say(right >= 4, "its answers are right", f"{right} of {len(QUESTIONS)}")


def again(base: str, email: str) -> None:
    admin, teacher = Person(base), Person(base)
    say(admin.sign_in(email, PASSWORDS["admin"]) == 200 and teacher.sign_in(TEACHER, PASSWORDS["teacher"]) == 200, "admin and teacher still sign in")
    say(sum(s.get("building_name") == "Curie Block" for s in teacher.state().get("spaces", [])) >= 13, "the rooms are still there")
    say(bool(booked(teacher, date.today() + timedelta(days=2))), "the booking is still there")
    said = teacher.ask("POST", "/api/v1/copilot/chat", {"tenant_id": teacher.tenant, "role": "", "prompt": "What does it cost to use the main hall for a private event?"})[1]
    say("4,500" in str(said), "the encrypted document can still be read")


def main() -> int:
    base, email = sys.argv[1:3]
    what, name = (*sys.argv[3:5], "first", "")[:2] if len(sys.argv) < 5 else sys.argv[3:5]
    name = "" if name == "first" else name
    status, ready = Person(base).ask("GET", "/health/ready")
    say(status == 200, "the server is ready", "; ".join(ready.get("problems", [])) or "no problems" if isinstance(ready, dict) else str(ready)[:200])
    if what == "again":
        again(base, email)
    else:
        first(base, email)
    if name:
        model(base, email, name)
    print("ALL GOOD" if not failed else f"NOT GOOD: {len(failed)} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

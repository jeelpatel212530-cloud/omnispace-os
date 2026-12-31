#!/usr/bin/env python3
"""
A test institution on your own computer, for trying every feature before real people join.

    ./.venv/bin/python scripts/test_campus.py           start it (creates it the first time)
    ./.venv/bin/python scripts/test_campus.py --fresh   delete the test data and start again
    ./.venv/bin/python scripts/test_campus.py --phone   also for your own phone in the same Wi-Fi

Then open http://localhost:8010/test-login and choose who to be. Login is switched on, exactly
as in production, but these accounts need no Google sign-in.

It is separate from everything real: its own database file (data/test_campus.db), invented
people, and it only answers on this computer. It never connects to the database in your .env.
With --phone it also answers in the Wi-Fi, but only somebody who has the code of this start can
sign in as one of the invented people. The camera and the position of a phone need https, so
they cannot be tried this way.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import secrets
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from importlib.util import find_spec
from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple

from fastapi import HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
DB = DATA / "test_campus.db"
INSTITUTION = "Test Campus University"

# key: (name, role shown on the sign-in page, what to try)
PEOPLE = {
    "institution-owner": ("Asha Rao", "Institution owner", "Runs Test Campus University: rooms, people, 3D model, who may see its data"),
    "manager": ("Vikram Shah", "Facility manager", "Repairs, staff shifts, sensors, visitor passes"),
    "teacher": ("Meera Iyer", "Teacher", "Books rooms, checks in, releases a room early"),
    "teacher-2": ("Arjun Pillai", "Teacher", "A second teacher, to try what happens when two want the same room"),
    "student": ("Kabir Das", "Student", "Finds free rooms and directions. Should not be able to change anything"),
    "student-2": ("Nisha Paul", "Student", "A second student, to check that one cannot see the other's personal storage"),
    "platform-owner": ("Platform owner", "You, the platform owner", "Creates institutions. Must ask before seeing an institution's data"),
    "master-admin": ("Master admin", "Your platform team", "Same rule: closed until the institution allows it"),
    "other-institution": ("Rahul Jain", "Admin of a different institution", "Must never see anything from Test Campus University"),
}


def missing_packages() -> List[str]:
    """What requirements.txt asks for and this Python does not have, for example after the code was updated."""
    imported_as = {"opencv-python-headless": "cv2", "python-tds": "pytds", "pyopenssl": "OpenSSL", "pyyaml": "yaml"}
    listed = ROOT / "requirements.txt"
    wanted = [re.match(r"[\w.-]+", line) for line in listed.read_text(encoding="utf-8").splitlines()] if listed.exists() else []
    return [m[0] for m in wanted if m and find_spec(imported_as.get(m[0].lower(), m[0].lower().replace("-", "_"))) is None]


def email(key: str) -> str:
    return f"{key}@test.invalid"


def configure() -> None:
    """Settings are fixed here, before the app loads, so nothing from .env can point at real data."""
    DATA.mkdir(exist_ok=True)
    secret_file = DATA / "test_campus.secret"
    if not secret_file.exists():
        secret_file.write_text(secrets.token_hex(32), encoding="utf-8")
        secret_file.chmod(0o600)
    os.environ.update({
        "DATABASE_URL": "", "OMNISPACE_SQLITE_PATH": str(DB), "OMNISPACE_DEV_MODE": "false",
        "DEPLOY_MODE": "saas", "REQUIRE_AUTH": "true", "JWT_SECRET": secret_file.read_text(encoding="utf-8"),
        "CONNECTOR_API_KEY": secrets.token_hex(16), "BACKUP_KEY": secrets.token_hex(32), "MASTER_OWNER_EMAIL": email("platform-owner"),
        **({"DEPLOY_MODE": "onprem", "LOCAL_ACCOUNTS": "true"} if os.getenv("TEST_CAMPUS_PASSWORDS") else {"LOCAL_ACCOUNTS": ""}),  # as on an own server
        "ADMIN_EMAILS": "", "ALLOWED_EMAIL_DOMAINS": "", "GOOGLE_CLIENT_ID": "", "GOOGLE_CLIENT_SECRET": "",
    })


def create_campus(base_url: str, sign_in: Callable[[str], str]) -> None:
    """Build the institution through the app's own API, the way a real one is set up."""

    def call(who: str, method: str, path: str, body: Dict[str, Any] | None = None) -> Dict[str, Any]:
        req = urllib.request.Request(  # nosec B310 - always this script's own server
            base_url + path, method=method, data=json.dumps(body or {}).encode(),
            headers={"Authorization": f"Bearer {sign_in(who)}", "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as res:  # nosec B310
                return json.loads(res.read())
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"Setting up the test campus failed at {method} {path}: {exc.code} {exc.read()[:300]!r}") from None

    made = call("platform-owner", "POST", "/api/v1/orgs/provision", {
        "name": INSTITUTION, "deployment_tier": "SAAS", "preferred_cloud": "AWS", "campus_name": "Main Campus",
        "admin_email": email("institution-owner"),
    })
    tid = made["organization"]["tenant_id"]
    base = {"tenant_id": tid, "role": "CENTRAL_ADMIN"}
    boss = "institution-owner"

    for key, role in (("manager", "FACILITY_MANAGER"), ("teacher", "INSTRUCTOR"), ("teacher-2", "INSTRUCTOR"), ("student", "STANDARD_USER"), ("student-2", "STANDARD_USER")):
        call(boss, "POST", f"/api/v1/governance/org/{tid}/members", {
            **base, "display_name": PEOPLE[key][0], "email": email(key), "member_role": role, "department": "Test"})

    rooms: List[Dict[str, Any]] = []
    plan = (
        ("Academic Block A", 3, (("classroom", 60), ("lecture_hall", 180), ("classroom", 45), ("seminar_room", 30))),
        ("Science Block", 3, (("computer_lab", 40), ("wet_lab", 30), ("classroom", 60))),
        ("Library and Hub", 2, (("study_room", 12), ("seminar_room", 24), ("study_room", 8))),
    )
    for b, (name, floors, units) in enumerate(plan):
        building = call(boss, "POST", f"/api/v1/campus/{tid}/buildings", {**base, "name": name, "floors_count": floors})
        building_id = (building.get("building") or building)["building_id"]
        for floor in range(1, floors + 1):
            for n, (kind, seats) in enumerate(units, 1):
                code = f"{'ASL'[b]}{floor}{n:02d}"
                unit = call(boss, "POST", f"/api/v1/spatial/{tid}/units", {
                    **base, "building_id": building_id, "floor_number": floor, "code": code, "name": f"{kind.replace('_', ' ').title()} {code}",
                    "space_type": kind, "capacity": seats, "wing": "NORTH" if n % 2 else "SOUTH"})
                rooms.append({"code": code, "kind": kind, "id": (unit.get("space") or unit.get("unit") or unit)["space_id"]})

    subjects = ("Physics I", "Data Structures", "Organic Chemistry", "Economics", "Thermodynamics", "Linear Algebra", "Constitutional Law")
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    events = []
    for day in range(-1, 6):
        for r, room in enumerate(rooms):
            for slot in range(4):
                if (r + slot + day) % 3 == 0:
                    continue
                start = now + timedelta(days=day, hours=slot * 2 - 2)
                stamp = "%Y%m%dT%H%M%SZ"
                events.append("\n".join((
                    "BEGIN:VEVENT", f"UID:{room['code']}-{day}-{slot}@test", f"DTSTART:{start.strftime(stamp)}",
                    f"DTEND:{(start + timedelta(minutes=90)).strftime(stamp)}", f"SUMMARY:{subjects[(r + slot + day) % len(subjects)]}",
                    f"LOCATION:{room['code']}", "END:VEVENT")))
    ics = "BEGIN:VCALENDAR\nVERSION:2.0\n" + "\n".join(events) + "\nEND:VCALENDAR"
    call(boss, "POST", "/api/v1/connectors/calendar/ics-import", {**base, "ics_text": ics})

    first = rooms[0]["id"]
    call("manager", "POST", "/api/v1/work-orders", {"tenant_id": tid, "role": "FACILITY_MANAGER", "space_id": first, "description": "Projector does not switch on"})
    call(boss, "PUT", f"/api/v1/org-profile/{tid}", {**base, "about_summary": "An invented university for testing OmniSpace."})
    call(boss, "POST", f"/api/v1/org-workspace/{tid}/tasks", {**base, "title": "Check every room code against the door sign"})
    print(f"Created {INSTITUTION} ({tid}): {len(plan)} buildings, {len(rooms)} rooms, {len(events)} classes, {len(PEOPLE)} people.")


def address_in_the_wifi() -> str:
    """How a phone in the same network reaches this computer. Nothing is sent for this."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as way_out:
        try:
            way_out.connect(("192.0.2.1", 9))
        except OSError:
            return ""
        found = str(way_out.getsockname()[0])
    return "" if found.startswith("127.") else found


def may_choose(host: str, said: str, code: str) -> bool:
    """Whether somebody may become one of the invented people: at this computer, or with the code of this start."""
    return host in ("127.0.0.1", "::1") or bool(code) and secrets.compare_digest(said.encode(), code.encode())


def build_app(code: str = "") -> Tuple[Any, Callable[[str], str]]:
    """The real app plus a sign-in page. Returns it with a function that signs a test person in. `code`: what a phone has to know."""
    from backend.auth import SESSION_COOKIE_NAME
    from backend.main import app, auth_manager, governance_engine, persistence, store

    if persistence.backend != "sqlite":
        raise SystemExit("Refusing to start: this would use a real database.")

    def sign_in(key: str) -> str:
        """Join the way a real person does at their first sign-in: by invitation."""
        address = email(key)
        with persistence.change(store):
            if key == "master-admin" and not persistence.get_user(address):
                auth_manager.invite_only = False
                auth_manager.upsert_login_user({"email": address, "name": PEOPLE[key][0]})
                auth_manager.invite_only = True
                persistence.update_user_role(address, "MASTER_ADMIN", "horizon-univ")
            if key == "other-institution" and not persistence.get_user(address):
                governance_engine.invite_first_admin("apex-coaching", address)
            user = auth_manager.upsert_login_user({"email": address, "name": PEOPLE[key][0]})
        return auth_manager.issue_session_token(user)

    def only_this_computer(request: Request) -> None:
        said = request.query_params.get("code") or request.cookies.get("test_code") or ""
        if not may_choose(request.client.host if request.client else "", said, code):
            raise HTTPException(status_code=404)

    @app.get("/test-login", response_class=HTMLResponse)
    def choose_person(request: Request, response: Response) -> str:
        only_this_computer(request)
        if code and request.query_params.get("code"):
            response.set_cookie("test_code", code, path="/test-login", httponly=True, samesite="lax")
        rows = "".join(
            f'<li><a href="/test-login/{key}"><strong>{html.escape(role)}</strong> ({html.escape(name)})</a><br>{html.escape(hint)}</li>'
            for key, (name, role, hint) in PEOPLE.items()
        )
        return (
            f"<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width'><title>Test sign-in</title><h1>{INSTITUTION}: who do you want to be?</h1>"
            "<p>Invented people on this computer only. To be two people at once, use a second browser or a private window.</p>"
            f"<ul>{rows}</ul></html>"
        )

    @app.post("/test-sensor/{space_id}")
    def sensor_sees_nobody(space_id: str, request: Request) -> Dict[str, str]:
        """To try how empty rooms are freed: a sensor in this room that saw people an hour ago, and sees nobody now."""
        only_this_computer(request)
        now = datetime.now(timezone.utc)
        with persistence.change(store):
            if space_id not in store.space_live_state:
                raise HTTPException(status_code=404)
            live = store.space_live_state[space_id]
            for known in ("people_seen_at", "seen_by"):
                live.pop(known, None)
            store.record_reading(space_id, "IOT_WEBHOOK", 20, now, [], now - timedelta(hours=1))
            store.record_reading(space_id, "IOT_WEBHOOK", 0, now, [])
        return {"room": store.spaces[space_id]["code"], "sensor": "saw people an hour ago, and nobody now"}

    @app.get("/test-login/{key}", response_class=RedirectResponse)
    def become(key: str, request: Request) -> RedirectResponse:
        only_this_computer(request)
        if key not in PEOPLE:
            raise HTTPException(status_code=404)
        res = RedirectResponse("/", status_code=302)
        res.set_cookie(SESSION_COOKIE_NAME, sign_in(key), path="/", httponly=True, samesite="lax")
        return res

    return app, sign_in


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a test institution on this computer.")
    parser.add_argument("--fresh", action="store_true", help="delete the test data first")
    parser.add_argument("--port", type=int, default=8010)
    parser.add_argument("--phone", action="store_true", help="also answer your own phone in the same Wi-Fi")
    args = parser.parse_args()
    missing = missing_packages()
    if missing:
        print(f"\n  Missing: {', '.join(missing)}. Some things will not work. Install them once: ./.venv/bin/pip install -r requirements.txt\n")
    if args.fresh:
        for suffix in ("", "-wal", "-shm", ".lock"):
            Path(f"{DB}{suffix}").unlink(missing_ok=True)
    configure()
    sys.path.insert(0, str(ROOT))
    code = secrets.token_hex(4) if args.phone else ""
    app, sign_in = build_app(code)

    import uvicorn

    from backend.main import rate_limiter, store

    server = uvicorn.Server(uvicorn.Config(app, host="0.0.0.0" if args.phone else "127.0.0.1", port=args.port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        if not thread.is_alive():
            raise SystemExit(f"Port {args.port} is already in use. Close the other window, or add --port 8011.")
        time.sleep(0.1)

    if not any(o["name"] == INSTITUTION for o in store.organizations.values()):
        print("Creating the test campus...")
        rate_limiter.enabled = False
        create_campus(f"http://127.0.0.1:{args.port}", sign_in)
        for key in PEOPLE:
            sign_in(key)
        rate_limiter.enabled = True

    print(f"\n  Open http://localhost:{args.port}/test-login   (Ctrl+C stops it)\n")
    if args.phone:
        here = address_in_the_wifi()
        print(f"  On your phone, in the same Wi-Fi: http://{here}:{args.port}/test-login?code={code}\n" if here else "  This computer is in no network, so a phone cannot reach it.\n")
    try:
        while thread.is_alive():
            thread.join(1)
    except KeyboardInterrupt:
        server.should_exit = True
        thread.join(10)


if __name__ == "__main__":
    main()

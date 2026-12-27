"""
Days of a small college, made up at random: classes, bookings, exams, scans at the door, sensors, repairs, cancelled classes and
attendance in any order. After every step the rules that must always hold are checked against notes that are kept here.
RANDOM_DAYS=200 plays more of them; RANDOM_FIRST=17 RANDOM_DAYS=1 plays day 17 again.
"""

from __future__ import annotations

import os
import random
from collections import Counter
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import backend
from backend import deps
from backend.core import ConflictError, OmniSpaceStore, parse_iso
from tests.campus_case import COLLEGE
from tests.test_attendance import AttendanceCase

DAYS, FIRST = int(os.getenv("RANDOM_DAYS", "4")), int(os.getenv("RANDOM_FIRST", "0"))
ROOMS = ("A101", "A102", "A103", "S101", "S102", "LAB1")
NAMES = ("Physics", "Maths", "DBMS", "Physics quiz", "Geology")
A_MINUTE = timedelta(minutes=1)


class TestRandomDays(AttendanceCase):
    def setUp(self) -> None:
        super().setUp()
        self.now = datetime(2027, 2, 1, 3, 0, 12, 345678, tzinfo=timezone.utc)  # a Monday, 08:30 in India
        modules = [m for n, m in vars(backend).items() if hasattr(m, "utc_now")]
        for module in modules + [__import__("tests.campus_case", fromlist=["x"])]:
            patcher = patch.object(module, "utc_now", lambda: self.now)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.add_room("LAB1", "sci", 40, "wet_lab")
        self.colleague = self.login("INSTRUCTOR", COLLEGE, "colleague@example.com")
        self.emails = {id(self.teacher): "instructor.north-college@example.com", id(self.colleague): "colleague@example.com",
                       id(self.manager): "facility_manager.north-college@example.com", id(self.admin): "central_admin.north-college@example.com"}
        self.doors = {code: deps.qr_plaque_renderer.build_checkin_url(COLLEGE, code, "http://x")[0] for code in ROOMS}
        self.addCleanup(self.store.notification_dispatch_log.clear)

    # ---- one day ------------------------------------------------------------------
    def begin(self, seed: int) -> None:
        self.dice, self.did = random.Random(seed), []
        dice = self.dice
        self.now = datetime(2027, 2, 1, 3, 0, 12, 345678, tzinfo=timezone.utc) + timedelta(days=dice.randrange(5), minutes=dice.randrange(30))
        with deps.persistence.change(self.store, COLLEGE):
            self.store.organizations[COLLEGE]["days_off"] = []
            for name in ("work_orders", "attendance_records", "attendance_totals"):
                for key in [k for k, v in getattr(self.store, name).items() if v.get("tenant_id") == COLLEGE]:
                    getattr(self.store, name).pop(key)
            for key in [k for k, v in self.store.schedules.items() if v["tenant_id"] == COLLEGE]:
                self.store.schedules.pop(key)
            for building in ("arts", "sci"):
                self.store.buildings[building]["operational_mode"] = "ACTIVE_RELEASE"
            for code in ROOMS:
                self.store.space_live_state[code] = {
                    "space_id": code, "tenant_id": COLLEGE, "is_occupied": False, "state_source": "CALENDAR_SYNC", "anon_device_count": 0,
                    "occupied_until": None, "override_active": False, "last_telemetry_at": None}
        n = 0
        with deps.persistence.change(self.store, COLLEGE):
            for room in ROOMS:
                at = dice.randrange(0, 40)
                while at < 420:
                    long, name = dice.choice((45, 50, 60, 90)), dice.choice(NAMES)
                    for week in (0, 1, 2):
                        n += 1
                        came = week and dice.random() < 0.6
                        start = at - week * 7 * 1440
                        self.store.schedules[f"d{seed}-{n}"] = {
                            "event_id": f"d{seed}-{n}", "tenant_id": COLLEGE, "space_id": room, "title": name, "course_or_dept_code": name, "cohort_id": "CSE 4A",
                            "start_time": self.at(start).isoformat(), "end_time": self.at(start + long).isoformat(), "priority_weight": 50, "buffer_mins": 10,
                            "status": "ACTIVE", "attendee_count": 25, "sync_source": "CSV_ETL", **({"checked_in_at": self.at(start + 2).isoformat()} if came else {})}
                    at += long + dice.choice((0, 5, 10, 40, 90))
        self.readings = {room: [] for room in ROOMS}  # (when, kind of sensor, people)
        self.came: dict = {}  # class -> why it counts as being there
        self.since: dict = {}  # class -> when it was moved to its room
        self.marks: dict = {}  # class -> what the teacher marked

    def snapshot(self) -> tuple:
        ours = {k: dict(v) for k, v in self.store.schedules.items() if v["tenant_id"] == COLLEGE}
        return ours, {code: dict(self.store.space_live_state[code]) for code in ROOMS}, set(self.store.closed_rooms(COLLEGE))

    def on(self, classes: dict, room: str, start: datetime, end: datetime) -> list:
        return [e for e in classes.values() if e["space_id"] == room and e["status"] == "ACTIVE" and parse_iso(e["start_time"]) < end and parse_iso(e["end_time"]) > start]

    # ---- what can happen ----------------------------------------------------------
    def step(self) -> None:
        dice = self.dice
        self.now += timedelta(seconds=dice.choice((5, 40, 60, 120, 240, 420)), microseconds=dice.randrange(1, 999))
        before = self.snapshot()
        who = dice.choice((self.teacher, self.teacher, self.colleague, self.manager, self.admin, self.student))
        room = dice.choice(ROOMS)
        what = dice.choices(
            ("scan", "book", "cancel", "iot", "wifi", "repair", "repaired", "attendance", "round", "tablet", "holiday"), (8, 4, 2, 6, 3, 1, 2, 3, 4, 4, 0.4))[0]
        res, note = None, ""
        if what == "scan":
            action, door = dice.choice(("CHECK_IN", "CLAIM_ADHOC", "CLASS_IS_HERE", "EARLY_RELEASE")), dice.random() < 0.6
            note = f"{action} {'door' if door else 'screen'}"
            res = self.post("/api/v1/connectors/qr-scan", who, qr_payload=self.doors[room] if door else room, action=action)
        elif what == "book":
            begins, long = dice.choice((0, 0, 1, 20, 70, 180)), dice.choice((30, 60, 90))
            exam, anyway = dice.random() < 0.3, dice.random() < 0.5
            note = f"in {begins} for {long}{' exam' if exam else ''}{' anyway' if anyway else ''}"
            res = self.post(
                "/api/v1/scheduler/book", who, course_code="Exam" if exam else "Tutorial", title="Exam" if exam else "Tutorial", min_capacity=20, priority_weight=95 if exam else 50,
                preferred_space_id=dice.choice((room, room, None)), start_time=self.at(begins).isoformat(), end_time=self.at(begins + long).isoformat(), although_in_use=anyway)
        elif what == "cancel":
            some = [e for e in before[0].values() if e["status"] == "ACTIVE" and parse_iso(e["end_time"]) > self.now]
            if some:
                ev = dice.choice(some)
                room = ev["space_id"]
                res = self.call("DELETE", f"/api/v1/scheduler/events/{ev['event_id']}", who, tenant_id=COLLEGE)
                note = ev["event_id"]
        elif what == "iot":
            people = dice.choice((0, 0, 0, 18))
            with deps.persistence.change(self.store, COLLEGE):
                deps.telemetry_engine.ingest_iot_webhook(COLLEGE, {"space_id": room, "anon_device_count": people, "active_session_mins": 5})
            self.readings[room].append((self.now, "IOT", people))
            note = str(people)
        elif what == "wifi":
            people, late = dice.choice((0, 0, 9)), timedelta(minutes=dice.choice((0, 0, 1, 8)))
            with deps.persistence.change(self.store, COLLEGE):
                deps.wifi_snmp_collector.ingest_ap_readings(
                    COLLEGE, {"timestamp": (self.now - late).isoformat(), "readings": [{"ap_id": f"ap-{room}", "space_id": room, "client_count": people}]}, pre_authorized=True)
            self.readings[room].append((self.now - late, "WIFI", people))
            note = f"{people}, {late} late"
        elif what == "repair":
            res = self.post("/api/v1/work-orders", self.manager, space_id=room, description="Ceiling")
        elif what == "repaired":
            some = [w for w in self.store.work_orders.values() if w["tenant_id"] == COLLEGE and w["status"] not in ("RESOLVED", "CLOSED")]
            if some:
                order = dice.choice(some)
                room = order["space_id"]
                res = self.post(f"/api/v1/work-orders/{order['ticket_id']}/resolve", self.manager)
        elif what == "attendance":
            some = [e for e in before[0].values() if e["status"] in ("ACTIVE", "RELEASED_GHOST") and e["title"] == "DBMS" and parse_iso(e["start_time"]) <= self.now < parse_iso(e["end_time"])]
            if some:
                ev = dice.choice(some)
                room, marks = ev["space_id"], {f"21CS00{i}": dice.choice("PPPLAE") for i in range(1, 5)}
                res = self.call("PUT", f"/api/v1/attendance/{COLLEGE}/classes/{ev['event_id']}", self.teacher, {"marks": marks})
                if res.status_code == 200:
                    self.marks[ev["event_id"]] = marks
                note = f"{ev['event_id']} {''.join(marks.values())}"
        elif what == "tablet":
            who, late = None, dice.choice((0, 0, 0, 1, 7, 20, 40))
            action = dice.choice(("QR_CHECK_IN", "QR_CHECK_IN", "CLASS_IS_HERE", "EARLY_RELEASE", "TURNOVER_COMPLETE"))
            self.pressed, note = self.now - late * A_MINUTE, f"{action} door, {late} late"
            try:
                with deps.persistence.change(self.store, COLLEGE):
                    done = deps.kiosk_engine.execute_kiosk_action(
                        COLLEGE, room, action, f"tap-{len(self.did)}-{self.now}", client_timestamp=self.pressed.isoformat(), sent_at=self.now.isoformat())
                note += " skipped" if done["result"]["outcome"].get("skipped") else " done"
            except (ValueError, ConflictError) as no:
                note += f" refused: {no}"
        elif what == "holiday":
            who = self.admin
            off = self.store.organizations[COLLEGE].get("days_off") or []
            if off:
                res = self.call("DELETE", f"/api/v1/scheduler/days-off/{off[0]['day_id']}", who, tenant_id=COLLEGE)
                note = f"over, {res.json()['classes']} back"
                if res.json()["overlaps"]:  # the office is told, and clears it up
                    for ev in [e for e in self.snapshot()[0].values() if e["status"] == "ACTIVE" and e.get("created_by")]:
                        others = [o for o in self.on(self.snapshot()[0], ev["space_id"], parse_iso(ev["start_time"]), parse_iso(ev["end_time"])) if o["event_id"] != ev["event_id"]]
                        if others and parse_iso(ev["end_time"]) > self.now:
                            self.call("DELETE", f"/api/v1/scheduler/events/{ev['event_id']}", who, tenant_id=COLLEGE)
            else:
                today = self.now.date().isoformat()
                res = self.post("/api/v1/scheduler/days-off", who, first_day=today, last_day=today, name="Uttarayan")
                note = f"today, {res.json()['classes']} pause"
        status = res.status_code if res is not None else ""
        name = {id(self.teacher): "teacher", id(self.colleague): "colleague", id(self.manager): "manager", id(self.admin): "admin", id(self.student): "student", id(None): ""}[id(who)]
        self.did.append(f"{self.now:%H:%M:%S} {what} {room} {name} {note} -> {status} {res.json().get('detail', '') if status and status != 200 else ''}")
        if status:
            assert status < 500, "an error of the server"
        self.after(before, what, note, room, who, status)
        before = self.snapshot()
        deps.free_empty_rooms(COLLEGE)
        self.after(before, "round", "", room, None, "")

    # ---- what must always hold ----------------------------------------------------
    def after(self, before: tuple, what: str, note: str, room: str, who: dict | None, status) -> None:
        (old, live_before, closed_before), (new, live, closed) = before, self.snapshot()
        now, boss = self.now, who is self.manager or who is self.admin
        me = self.emails.get(id(who))
        for key, ev in new.items():
            was = old.get(key)
            if was and was["space_id"] != ev["space_id"]:
                self.since[key] = now
        # Who is there
        if status == 200 and (what == "scan" and note.split()[0] in ("CHECK_IN", "CLAIM_ADHOC", "CLASS_IS_HERE") or what == "attendance"):
            here = self.on(new, room, now, now + timedelta(microseconds=1))
            for ev in here if what == "scan" else [new[note.split()[0]]]:
                if what == "scan" or set(note.split()[1]) & {"P", "L"}:
                    self.came.setdefault(ev["event_id"], f"{what} at {now:%H:%M:%S}")
            if what == "scan":
                assert self.store.people_present(live[room], now), "somebody checked in, and the room does not look used"
                assert room not in closed, "checked in to a closed room"
        if what == "tablet" and note.endswith("done"):
            for ev in self.on(new, room, now, now + timedelta(microseconds=1)):
                if note.startswith(("QR_CHECK_IN", "CLASS_IS_HERE")):
                    self.came.setdefault(ev["event_id"], f"the tablet at {self.pressed:%H:%M:%S}")
        for key, ev in new.items():  # a press on a tablet counts for the moment somebody pressed
            if what == "tablet" and ev.get("checked_in_at") and not old[key].get("checked_in_at") and not self.goes_on(ev, new):
                assert parse_iso(ev["start_time"]) <= self.pressed + 15 * A_MINUTE, f"{key} was checked in before anybody could be there"
            if what == "tablet" and ev["status"] == "RELEASED_EARLY" != old[key]["status"]:
                assert parse_iso(ev["start_time"]) <= self.pressed, f"{key} was ended by a press before it began"
            assert not (ev.get("sync_source") and ev["status"] == "ACTIVE" and key not in self.came and self.store.organizations[COLLEGE].get("days_off") and parse_iso(ev["end_time"]) > now
                        and ev["start_time"][:10] == now.date().isoformat()), f"{key} takes place on a holiday"
        # Two classes never share a room
        for code in ROOMS:
            on = sorted(self.on(new, code, now, now + timedelta(days=2)), key=lambda e: parse_iso(e["start_time"]))
            for first, second in zip(on, on[1:]):
                assert parse_iso(first["end_time"]) <= parse_iso(second["start_time"]), f"two classes in {code}: {first['event_id']} and {second['event_id']}"
        # A room is only taken away for a reason
        for key, ev in new.items():
            if ev["status"] == "RELEASED_GHOST" and old.get(key, {}).get("status") != "RELEASED_GHOST":
                self.freed(key, ev, new, live[ev["space_id"]], what)
        # Whoever uses a room keeps it
        for code in ROOMS:
            had, has = live_before[code].get("used_by"), live[code].get("used_by")
            if had and self.store.people_present(live_before[code], now) and has != had and not boss and me != had:
                # At the door they have met, and a class that is planned there now has the right to the room.
                freed_at_door = what == "scan" and code == room and status == 200 and (note.endswith("door") or note.startswith("CLASS_IS_HERE") and bool(self.on(old, room, now, now + A_MINUTE)))
                assert freed_at_door and has is None or what == "attendance" or what == "tablet" and code == room and has is None, f"{had} lost {code} to {has}"
            if has and has != had:
                assert code not in closed, "somebody uses a closed room"
        if what == "book" and status == 200:
            (made,) = set(new) - set(old)
            code = new[made]["space_id"]
            holder = live_before[code].get("used_by")
            if holder and holder != me and self.store.people_present(live_before[code], parse_iso(new[made]["start_time"])):
                assert boss and "anyway" in note, f"booked {code}, which {holder} uses"
            assert parse_iso(new[made]["start_time"]) > now or code not in closed, "booked a closed room for now"
        if what == "scan" and note.startswith("EARLY_RELEASE") and status == 200:
            assert not self.on(new, room, now, now + timedelta(microseconds=1)) and not self.store.people_present(live[room], now), "not free after it was freed"
        # The screens say the same
        states = self.store.room_states(COLLEGE)
        for code in ROOMS:
            on, label = self.on(new, code, now, now + timedelta(microseconds=1)), states[code]["live_state"]
            assert (label == "MAINTENANCE_ACTIVE") == (code in closed), f"{code} {label}"
            assert label != "AVAILABLE" or not on and not self.store.people_present(live[code], now), f"{code} looks free"
            assert label not in ("BOOKED", "GHOST_CANDIDATE") or on, f"{code} looks booked"
        for free in deps.scheduler_engine.free_rooms(COLLEGE, self.at(1).isoformat(), self.at(30).isoformat(), 1, None):
            assert not self.on(new, free["space_id"], self.at(1), self.at(30)) and free["space_id"] not in closed, f"{free['space_id']} is offered"
        # The percentages are those of the classes that took place
        if self.marks:
            should = {f"21CS00{i}": Counter() for i in range(1, 5)}
            for key, marks in self.marks.items():
                if new[key]["status"] != "CANCELLED":
                    for roll, mark in marks.items():
                        should[roll][mark] += 1
            for s in deps.attendance.report(COLLEGE, "CENTRAL_ADMIN", None, self.group)["students"]:
                found = Counter({"P": s["present"], "L": s["late"], "E": s["excused"], "A": s["absent"]})
                assert +found == should[s["roll"]], f"attendance of {s['roll']}: {found}, should be {should[s['roll']]}"

    def goes_on(self, ev: dict, new: dict) -> bool:
        """The next hour of a class that has checked in."""
        return any(
            o["space_id"] == ev["space_id"] and o["title"] == ev["title"] and o.get("created_by") == ev.get("created_by") and o.get("checked_in_at")
            and timedelta(0) <= parse_iso(ev["start_time"]) - parse_iso(o["end_time"]) <= 15 * A_MINUTE for o in new.values())

    def freed(self, key: str, ev: dict, new: dict, live: dict, what: str) -> None:
        room, now = ev["space_id"], self.now
        begun = max(parse_iso(ev["start_time"]), self.since.get(key, parse_iso(ev["start_time"])))
        assert what == "round", f"{key} was freed by {what}"
        assert "quiz" not in ev["title"] and "Exam" not in ev["title"] and room != "LAB1", f"{ev['title']} in {room} was freed"
        assert now >= begun + 15 * A_MINUTE, f"{key} was freed after {now - begun}"
        assert key not in self.came, f"{key} was freed although it was there: {self.came[key]}"
        assert not any(people and at >= begun + 5 * A_MINUTE for at, _, people in self.readings[room]), f"{key} was freed although a sensor saw it"
        asked = live.get("asked") or {}
        if asked.get("who"):
            assert asked["event_id"] == key and now >= parse_iso(asked["at"]) + 5 * A_MINUTE, f"{key}: its teacher had no time to answer"
        # Is there a reason?
        by_kind = {}
        for at, kind, people in sorted(self.readings[room], key=lambda r: r[0]):
            by_kind.setdefault(kind, []).append((at, people))
        sensor = any(
            not seen[-1][1] and seen[-1][0] >= max(begun + 5 * A_MINUTE, now - 15 * A_MINUTE) and any(p for _, p in seen) for seen in by_kind.values())
        same = sorted((e for e in new.values() if (e["title"], e.get("cohort_id"), e.get("created_by")) == (ev["title"], ev.get("cohort_id"), ev.get("created_by"))
                       and parse_iso(e["end_time"]) <= parse_iso(asked["at"]) and (e["status"] == "ACTIVE" or e["status"] == "RELEASED_EARLY" and e.get("checked_in_at"))), key=lambda e: (parse_iso(e["start_time"]), e["event_id"]))
        habit = len(same) >= 2 and all(e.get("checked_in_at") for e in same[-2:])
        assert sensor or habit, f"{key} was freed without a reason, begun {begun:%H:%M:%S}, readings {[(str(r[0])[11:19], *r[1:]) for r in self.readings[room][-6:]]}, same {[(e['event_id'], e['space_id'], e['start_time'][:16], e['end_time'][:16], e['status'], bool(e.get('checked_in_at'))) for e in same[-3:]]}, asked {asked}"

    # ---- the test -----------------------------------------------------------------
    def test_the_rules_hold_on_any_day(self) -> None:
        self.group = self.ready([{"course": "DBMS", "teacher": self.teacher_email}])
        total: Counter = Counter()
        for seed in range(FIRST, FIRST + DAYS):
            self.begin(seed)
            try:
                while self.now < self.start_of_day() + timedelta(hours=8):
                    self.step()
                self.saved()
            except AssertionError as problem:
                print("\n".join(self.did[-25:]))
                raise AssertionError(f"day {seed}: {problem}") from problem
            total.update(e["status"] for e in self.store.schedules.values() if e["tenant_id"] == COLLEGE)
            total.update(f"{line.split()[1]} {line.rsplit('->', 1)[1][:4].strip()}" for line in self.did)
        if os.getenv("RANDOM_DAYS"):
            print(dict(total))
        self.assertGreater(total["RELEASED_GHOST"], 0)

    def start_of_day(self) -> datetime:
        return self.now.replace(hour=3, minute=0, second=0, microsecond=0)

    def saved(self) -> None:
        again = OmniSpaceStore()
        assert deps.persistence.load_store(again)
        for name in ("schedules", "space_live_state", "work_orders", "attendance_records", "attendance_totals"):
            mine, theirs = ({k: v for k, v in getattr(s, name).items() if v.get("tenant_id") == COLLEGE} for s in (self.store, again))
            assert mine == theirs, f"{name} is not saved as it is"

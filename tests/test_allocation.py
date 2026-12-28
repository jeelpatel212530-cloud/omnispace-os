"""Rooms for many classes at once: every plan keeps every rule, an impossible one says why, and nothing happens without approval."""

import base64
import random
import re
from collections import defaultdict
from datetime import timedelta
from pathlib import Path

from backend import deps
from backend.core import EQUIPMENT, campus_timezone, equipment_of, parse_iso, takes_classes, utc_now
from tests.campus_case import COLLEGE
from tests.test_csv_timetable import CsvCase

BASE = f"/api/v1/room-plans/{COLLEGE}"


def cls(code: str, students: int = 30, days=(0,), start: str = "09:00", end: str = "10:00", **more) -> dict:
    groups = more.pop("groups", [code])
    return {"code": code, "students": students, "days": list(days), "start": start, "end": end, "groups": groups, **more}


class AllocationCase(CsvCase):
    def ask(self, method: str, path: str = "", who: dict | None = None, body: dict | None = None, status: int = 200):
        res = self.call(method, BASE + path, who or self.manager, body)
        self.assertEqual(res.status_code, status, res.text)
        return res.json()

    def plan(self, *classes: dict, weeks: int = 2, plan_id: str = "", status: int = 200, who: dict | None = None, **weights) -> dict:
        body = {"name": "Summer term", "first_day": str(self.monday), "last_day": str(self.monday + timedelta(days=7 * weeks - 1)), "classes": list(classes), "weights": weights}
        return self.ask("PUT" if plan_id else "POST", f"/plans/{plan_id}" if plan_id else "/plans", who, body, status)

    def do(self, plan: dict, what: str, who: dict | None = None, status: int = 200, **body):
        if what in ("ask-approval", "approve"):
            body = {"revision": plan["result"]["revision"], **body}
        return self.ask("POST", f"/plans/{plan['plan_id']}/{what}", who, body or None, status)

    def solved(self, *classes: dict, **how) -> dict:
        return self.do(self.plan(*classes, **how), "solve")

    def change(self, room: str, **what) -> None:
        with deps.persistence.change(self.store, COLLEGE):
            self.store.spaces[room].update(what)

    def rooms(self, plan: dict) -> dict:
        return {c["code"]: c["room"] for c in plan["result"]["classes"]}

    def check(self, plan: dict) -> None:
        """Every rule, looked at from outside: only the answer, the rooms and the timetable."""
        wanted = {c["class_id"]: c for c in plan["classes"]}
        result = plan["result"]
        self.assertEqual(sorted(wanted), sorted(c["class_id"] for c in result["classes"] + result["without_room"]))
        first, used = parse_iso(f"{plan['first_day']}T00:00:00+05:30"), defaultdict(list)
        days = (parse_iso(f"{plan['last_day']}T00:00:00+05:30") - first).days + 1
        for done in result["classes"]:
            c, room = wanted[done["class_id"]], self.store.spaces[done["space_id"]]
            self.assertGreaterEqual(room["capacity"], c["students"])
            self.assertLessEqual(set(c["needs"]), equipment_of(room))
            self.assertEqual(room["status"], "ACTIVE")
            self.assertTrue(room["type"] == c["kind"] if c["kind"] else takes_classes(room))
            self.assertTrue(room.get("step_free") or not c["step_free"])
            for n in range(days):
                day = first + timedelta(days=n)
                if day.weekday() in c["days"]:
                    used[done["space_id"]].append(tuple(day.replace(hour=int(c[k][:2]), minute=int(c[k][3:])) for k in ("start", "end")))
        for ev in self.rows():
            used[ev["space_id"]].append((parse_iso(ev["start_time"]), parse_iso(ev["end_time"])))
        for room, times in used.items():
            times.sort()
            for (_, ends), (begins, _) in zip(times, times[1:], strict=False):
                self.assertLessEqual(ends, begins, room)


class TestRooms(AllocationCase):
    def test_random_plans_keep_every_rule_and_never_leave_a_class_out_that_fits(self) -> None:
        with deps.persistence.change(self.store, COLLEGE):
            for n in range(6):
                self.add_room(f"R{n}", "sci" if n % 2 else "arts", 20 + 15 * n)
                self.store.spaces[f"R{n}"].update(has_projector=n % 3 > 0, step_free=n % 2 == 0, tags=["workstations"] if n > 3 else [])
        self.add("Physics,S102,Mon,09:00,11:00", "Maths,R5,Tue,10:00,12:00", head="course_code,room_code,day,start_time,end_time")
        rolls = random.Random(4)
        left_out = 0
        for _ in range(6):
            classes = []
            for n in range(28):
                begins = rolls.randint(8, 15)
                classes.append(cls(
                    f"C{n}", rolls.randint(5, 110), rolls.sample(range(6), rolls.randint(1, 3)), f"{begins:02d}:{rolls.choice(('00', '30'))}", f"{begins + rolls.randint(1, 2):02d}:45",
                    groups=[f"G{n % 7}"], needs=[k for k in ("projector", "workstations") if rolls.random() < 0.2], step_free=rolls.random() < 0.1))
            plan = self.solved(*classes)
            self.check(plan)
            self.assertTrue(plan["result"]["proven"])
            for left in plan["result"]["without_room"]:  # no room at all that is free for it as the others sit now
                rooms = self.ask("GET", f"/plans/{plan['plan_id']}/classes/{left['class_id']}/rooms")["rooms"]
                self.assertTrue(all(r["why_not"] or r["used_by"] for r in rooms), left)
                self.assertTrue(left["why"])
            left_out += len(plan["result"]["without_room"])
            self.ask("DELETE", f"/plans/{plan['plan_id']}")
        self.assertGreater(left_out, 0)  # otherwise this test says nothing about the reasons

    def test_small_classes_do_not_take_the_large_rooms_from_the_others(self) -> None:
        plan = self.solved(cls("SMALL", 20), cls("MIDDLE", 55), cls("LARGE", 100))
        self.check(plan)
        self.assertEqual(self.rooms(plan)["SMALL"], "A103")
        self.assertEqual(self.rooms(plan)["LARGE"], "S102")
        small = next(c for c in plan["result"]["classes"] if c["code"] == "SMALL")
        self.assertIn("30 seats for 20 students.", small["because"])
        self.assertEqual({a["room"] for a in small["alternatives"]} | {self.rooms(plan)["MIDDLE"]}, {"A101", "A102", "S101"})

    def test_what_a_class_needs_and_wishes(self) -> None:
        self.change("A101", tags=["workstations"])
        self.change("A102", step_free=True, department="Law")
        self.change("S101", department="Physics")
        plan = self.solved(
            cls("PC", needs=["workstations"]), cls("RAMP", start="11:00", end="12:00", step_free=True), cls("DEPT", start="13:00", end="14:00", department="physics", students=50),
            cls("PLACE", start="15:00", end="16:00", building_id="sci", students=50))
        self.assertEqual(self.rooms(plan), {"PC": "A101", "RAMP": "A102", "DEPT": "S101", "PLACE": "S101"})
        self.assertIn("It belongs to Physics.", next(c for c in plan["result"]["classes"] if c["code"] == "DEPT")["because"])

    def test_a_lab_or_a_store_only_for_who_asks_for_it(self) -> None:
        with deps.persistence.change(self.store, COLLEGE):
            for room in ("A101", "A102", "A103", "S101"):
                self.store.spaces[room]["status"] = "MAINTENANCE"
            self.store.spaces["S102"]["type"] = "wet_lab"
            self.add_room("STORE", "sci", 200, "storage_room")
        plan = self.solved(cls("TALK"), cls("LAB", kind="wet_lab"))
        self.assertEqual(self.rooms(plan), {"LAB": "S102"})
        self.assertIn("4 closed", plan["result"]["without_room"][0]["why"])
        free = self.call("GET", "/api/v1/scheduler/free-rooms", self.teacher, tenant_id=COLLEGE).json()["rooms"]
        self.assertNotIn("STORE", [r["code"] for r in free])

    def test_a_group_stays_near(self) -> None:
        self.call("PUT", "/api/v1/buildings/arts/walking-times", self.admin, {"tenant_id": COLLEGE, "role": "", "minutes": {"sci": 12}})
        both = [cls("FIRST", 25, building_id="sci", groups=["4A"]), cls("NEXT", 25, start="10:05", end="11:00", groups=["4a"])]
        self.assertEqual(self.rooms(self.solved(*both, seats=1, walking=10))["NEXT"][0], "S")
        far = self.solved(*both, seats=10, walking=0)
        self.assertEqual(self.rooms(far)["NEXT"], "A103")
        self.assertTrue(any("12 minutes on foot with 5 in between" in n for n in far["result"]["notes"]), far["result"]["notes"])


class TestNoRoom(AllocationCase):
    def none(self, plan: dict) -> dict:
        self.check(plan)
        self.assertEqual(len(plan["result"]["without_room"]), 1, plan["result"]["without_room"])
        return plan["result"]["without_room"][0]

    def test_it_names_the_classes_that_want_the_same_rooms(self) -> None:
        none = self.none(self.solved(cls("X", 100), cls("Y", 110, start="09:30", end="10:30"), cls("OTHER", 20), cls("LATER", 100, start="14:00", end="15:00")))
        self.assertIn("X, Y overlap in time, and only S102 can take any of them.", none["why"])
        self.assertNotIn("OTHER", none["why"])
        self.assertTrue(none["other_times"])
        for other in none["other_times"]:
            self.assertEqual(other["room"], "S102")
            self.assertNotIn(other["start"], ("09:00", "10:00", "14:00"))

    def test_it_counts_the_reasons_of_the_rooms(self) -> None:
        self.add("Physics,S102,Mon,09:00,11:00", head="course_code,room_code,day,start_time,end_time")
        none = self.none(self.solved(cls("BIG", 90)))
        self.assertIn("Of 5 rooms: 4 too few seats for 90, 1 taken at that time.", none["why"])
        self.assertIn("S102 is taken by Physics", none["helps"][0])
        self.assertIn("With at most 60 students", none["helps"][1])
        self.assertIn("without computers", self.none(self.solved(cls("PC", needs=["workstations"])))["why"].lower())

    def test_a_plan_with_a_class_without_a_room_cannot_be_approved(self) -> None:
        plan = self.solved(cls("X", 100), cls("Y", 100))
        for who, what in ((self.manager, "ask-approval"), (self.admin, "approve")):
            self.assertIn("has no room", self.do(plan, what, who, 409)["detail"])
        self.assertEqual(self.rows(), [])

    def test_a_class_on_no_day(self) -> None:
        self.post("/api/v1/scheduler/days-off", self.manager, first_day=str(self.monday), last_day=str(self.monday), name="Uttarayan")
        self.assertIn("X (Mon 09:00 to 10:00) is on no day", self.do(self.plan(cls("X"), weeks=1), "solve", status=400)["detail"])


class TestByHand(AllocationCase):
    def test_a_room_chosen_by_hand_moves_the_others_only_if_needed(self) -> None:
        plan = self.solved(cls("A", 20), cls("B", 50), cls("C", 50))
        before, ids = self.rooms(plan), {c["code"]: c["class_id"] for c in plan["classes"]}
        after = self.ask("POST", f"/plans/{plan['plan_id']}/classes/{ids['A']}/room", body={"space_id": before["B"]})
        self.check(after)
        self.assertEqual(self.rooms(after)["A"], before["B"])
        self.assertEqual(self.rooms(after)["C"], before["C"])
        self.assertIn("B from", after["result"]["notes"][0])
        open_again = self.ask("POST", f"/plans/{plan['plan_id']}/classes/{ids['A']}/room", body={"space_id": ""})
        self.assertEqual(next(c for c in open_again["classes"] if c["code"] == "A")["room"], "")

    def test_a_room_that_does_not_do_is_refused(self) -> None:
        plan = self.solved(cls("B", 50))
        path = f"/plans/{plan['plan_id']}/classes/{plan['classes'][0]['class_id']}/room"
        self.assertIn("A103 has 30 seats for 50 students", self.ask("POST", path, body={"space_id": "A103"}, status=409)["detail"])
        self.assertEqual(self.ask("GET")["plans"][0]["classes"][0]["room"], "")


class TestApproval(AllocationCase):
    def test_the_manager_plans_the_admin_approves(self) -> None:
        plan = self.solved(cls("PHY", 50, days=(0, 2), groups=["4A"]))
        self.do(plan, "approve", status=403)
        waiting = self.do(plan, "ask-approval")
        self.assertEqual((waiting["status"], self.rows()), ("WAITING", []))
        self.plan(cls("PHY"), plan_id=plan["plan_id"], status=409)
        self.assertEqual(self.do(plan, "send-back", self.admin, remark="Not in the science block")["remark"], "Not in the science block")
        self.do(plan, "ask-approval")
        self.assertEqual(self.do(plan, "approve", self.admin)["bookings"], 4)
        self.assertEqual({(ev["space_id"], ev["cohort_id"], ev["attendee_count"]) for ev in self.rows()}, {(plan["result"]["classes"][0]["space_id"], "4A", 50)})
        self.do(plan, "approve", self.admin, 409)
        self.do(plan, "withdraw", status=403)
        self.assertEqual(self.do(plan, "withdraw", self.admin)["bookings"], 4)
        self.assertEqual(self.rows(), [])

    def test_what_changed_in_between_stops_it(self) -> None:
        plan = self.solved(cls("PHY", 100))
        self.assertIn("worked this plan out again", self.do(plan, "approve", self.admin, 409, revision="old")["detail"])
        self.add("Exam,S102,Mon,09:30,10:30", head="course_code,room_code,day,start_time,end_time")
        self.assertIn("S102 is taken by Exam", self.do(plan, "approve", self.admin, 409)["detail"])
        self.assertEqual({ev["title"] for ev in self.rows()}, {"Exam"})

    def test_a_booking_that_was_moved_since_is_not_made_twice(self) -> None:
        plan = self.solved(cls("PHY", 50), weeks=1)
        self.do(plan, "approve", self.admin)
        booked = self.rows()[0]
        with deps.persistence.change(self.store, COLLEGE):
            self.store.schedules[booked["event_id"]].update(space_id="S102" if booked["space_id"] != "S102" else "A102")
        self.assertEqual(self.do(plan, "withdraw", self.admin)["bookings"], 1)
        self.assertEqual(self.rows(), [])
        self.do(plan, "approve", self.admin)
        self.assertEqual(len(self.rows()), 1)

    def test_a_group_that_grew_gets_a_larger_room(self) -> None:
        with deps.persistence.change(self.store, COLLEGE):
            self.store.student_groups["g1"] = {"group_id": "g1", "tenant_id": COLLEGE, "name": "4A", "count": 20}
        plan = self.solved(cls("PHY", 0, groups=["4A"]), cls("ART", 15, groups=["4A"], start="11:00", end="12:00"))  # 15 of them take art, somebody wrote
        with deps.persistence.change(self.store, COLLEGE):
            self.store.student_groups["g1"]["count"] = 100
        self.assertIn("PHY has 100 students now, not 20", self.do(plan, "approve", self.admin, 409)["detail"])
        saved = self.plan(*plan["classes"], plan_id=plan["plan_id"])  # saved again from a page that still shows 20
        self.assertEqual([c["students"] for c in saved["classes"]], [100, 100])
        plan = self.do(plan, "solve")
        self.check(plan)
        self.do(plan, "approve", self.admin)
        plan = self.solved(cls("PHY", 40, groups=["4A"], start="15:00", end="16:00"))  # fewer than the list, on purpose
        self.do(plan, "approve", self.admin)

    def test_others_do_not_see_plans(self) -> None:
        plan = self.solved(cls("PHY", 50))
        for who in (self.teacher, self.student):
            self.ask("GET", who=who, status=403)
            self.do(plan, "approve", who, 403)


class TestFromTheTimetable(AllocationCase):
    HEAD = "course_code,room_code,day,start_time,end_time,expected_headcount,group"

    def from_timetable(self, trouble: bool = True, status: int = 200) -> dict:
        return self.ask("POST", "/from-timetable", body={"first_day": str(self.monday), "last_day": str(self.monday + timedelta(days=13)), "only_trouble": trouble}, status=status)

    def test_a_room_closes_and_its_classes_move_and_come_back(self) -> None:
        self.add("Physics,A101,Mon,09:00,10:00,50,4A", "Maths,S101,Mon,09:00,10:00,50,4B", head=self.HEAD)
        self.from_timetable(status=400)
        self.change("A101", status="MAINTENANCE")
        self.assertEqual({t["why"] for t in self.ask("GET")["in_trouble"]}, {"A101 is closed"})
        plan = self.do(self.from_timetable(), "solve")
        self.assertEqual([c["code"] for c in plan["classes"]], ["Physics"])
        self.assertIn(self.rooms(plan)["Physics"], ("A102", "S102"))
        ids = {ev["event_id"] for ev in self.rows()}
        self.assertEqual(self.do(plan, "approve", self.admin), {"plan_id": plan["plan_id"], "status": "PUBLISHED", "bookings": 0, "moved": 2})
        self.assertEqual({ev["event_id"] for ev in self.rows()}, ids)  # the same classes, so attendance and changes stay with them
        self.assertEqual({ev["space_id"] for ev in self.rows() if ev["title"] == "Physics"}, {self.rooms(plan)["Physics"]})
        self.assertEqual(self.ask("GET")["in_trouble"], [])
        again = self.add("Physics,A101,Mon,09:00,10:00,50,4A", "Maths,S101,Mon,09:00,10:00,50,4B", head=self.HEAD)
        self.assertEqual((again["classes_to_add"], again["classes_to_cancel"]), (0, 0))
        self.assertEqual(self.do(plan, "withdraw", self.admin)["stay"], ["Physics"])  # the old room is still closed

    def test_taken_back_when_the_old_room_is_free(self) -> None:
        self.add("Physics,A101,Mon,09:00,10:00,20,4A", head=self.HEAD)
        plan = self.from_timetable(trouble=False)
        plan["classes"][0]["room"] = "S101"
        plan = self.do(self.plan(*plan["classes"], plan_id=plan["plan_id"]), "solve")
        self.assertEqual(self.rooms(plan), {"Physics": "S101"})
        self.do(plan, "approve", self.admin)
        self.assertEqual(self.do(plan, "withdraw", self.admin)["moved_back"], 2)
        self.assertEqual({(ev["space_id"], ev.get("relocated_from")) for ev in self.rows()}, {("A101", None)})

    def test_a_class_that_grew_since_does_not_go_into_a_small_room(self) -> None:
        self.add("Physics,A102,Mon,09:00,10:00,30,4A", head=self.HEAD)
        plan = self.from_timetable(trouble=False)
        small = next(r for r, sp in self.store.spaces.items() if sp["tenant_id"] == COLLEGE and 30 <= sp["capacity"] < 60 and takes_classes(sp))
        plan = self.do(plan, "solve")
        plan = self.ask("POST", f"/plans/{plan['plan_id']}/classes/{plan['classes'][0]['class_id']}/room", body={"space_id": small})
        self.assertEqual(self.rooms(plan), {"Physics": small})
        with deps.persistence.change(self.store, COLLEGE):
            for ev in self.rows():
                ev["attendee_count"] = 60
        self.assertIn("Physics has 60 students now, not 30", self.do(plan, "ask-approval", status=409)["detail"])
        self.do(plan, "approve", self.admin, 409)
        self.assertEqual({ev["space_id"] for ev in self.rows()}, {"A102"})
        rooms = self.ask("GET", f"/plans/{plan['plan_id']}/classes/{plan['classes'][0]['class_id']}/rooms")["rooms"]
        self.assertTrue(next(r for r in rooms if r["space_id"] == small)["why_not"])
        plan["classes"][0]["room"] = ""
        plan = self.do(self.plan(*plan["classes"], plan_id=plan["plan_id"]), "solve")
        self.assertEqual(plan["classes"][0]["students"], 60)
        self.do(plan, "approve", self.admin)
        self.assertTrue(all(self.store.spaces[ev["space_id"]]["capacity"] >= 60 for ev in self.rows()))

    def by_hand(self, plan: dict, *rooms: str) -> dict:
        """The plan worked out with these rooms, in the order of its classes."""
        for c, room in zip(plan["classes"], rooms, strict=True):
            c["room"] = room
        return self.do(self.plan(*plan["classes"], plan_id=plan["plan_id"], weeks=2), "solve")

    def test_an_older_plan_does_not_undo_a_newer_move(self) -> None:
        self.add("Physics,A101,Mon,09:00,10:00,10,4A", head=self.HEAD)
        old, new = self.by_hand(self.from_timetable(trouble=False), "S101"), self.by_hand(self.from_timetable(trouble=False), "S102")
        self.do(new, "approve", self.admin)
        self.assertIn("Physics was moved to S102", self.do(old, "approve", self.admin, 409)["detail"])
        self.assertEqual({ev["space_id"] for ev in self.rows()}, {"S102"})
        self.do(self.do(old, "solve"), "approve", self.admin)  # looked at again, so it is meant
        self.assertEqual({ev["space_id"] for ev in self.rows()}, {"S101"})

    def test_only_the_days_of_the_plan_are_moved(self) -> None:
        self.add("Physics,A101,Mon,09:00,10:00,10,4A", head=self.HEAD)
        plan = self.from_timetable(trouble=False)
        plan["classes"][0]["room"] = "S101"
        plan = self.do(self.plan(*plan["classes"], plan_id=plan["plan_id"], weeks=1), "solve")
        self.assertEqual(plan["result"]["classes"][0]["times"], 1)
        self.assertEqual(self.do(plan, "approve", self.admin)["moved"], 1)
        self.assertEqual([ev["space_id"] for ev in self.rows()][:2], ["S101", "A101"])

    def test_two_classes_do_not_go_back_into_one_room_at_once(self) -> None:
        self.add("Physics,A101,Mon,09:00,10:00,10,4A", "Maths,A101,Mon,10:00,11:00,10,4B", head=self.HEAD)
        plan = self.from_timetable(trouble=False)
        plan = self.by_hand(plan, *("S101" if c["code"] == "Physics" else "S102" for c in plan["classes"]))
        self.do(plan, "approve", self.admin)
        with deps.persistence.change(self.store, COLLEGE):
            for ev in self.rows():
                if ev["title"] == "Physics":
                    ev.update({k: (parse_iso(ev[k]) + timedelta(hours=1)).isoformat() for k in ("start_time", "end_time")})
        self.assertEqual(len(self.do(plan, "withdraw", self.admin)["stay"]), 1)
        self.assertFalse([t for t in self.ask("GET")["in_trouble"] if "at the same time" in t["why"]])

    def test_a_class_without_a_room_is_not_in_the_way_of_the_plan(self) -> None:
        for room in ("A102", "A103", "S101", "S102"):
            self.change(room, status="MAINTENANCE")
        then = self.days_from_now(7)
        for n, people in enumerate((60, 10)):
            with deps.persistence.change(self.store, COLLEGE):
                self.add_class("A101", then, then + 60, name=f"C{n}", attendee_count=people)
        self.change("A101", capacity=30)
        first = self.rows()[0]["start_time"]
        day = str(parse_iso(first).date())
        plan = self.ask("POST", "/from-timetable", body={"first_day": day, "last_day": str(parse_iso(day + "T00:00:00+00:00").date() + timedelta(days=1)), "only_trouble": False})
        plan = self.do(plan, "solve")
        self.assertEqual((self.rooms(plan), [c["code"] for c in plan["result"]["without_room"]]), ({"C1": "A101"}, ["C0"]))

    def test_a_class_over_midnight_belongs_to_the_day_it_begins(self) -> None:
        """Codex, 28 December: a class from 23:10 to 00:10 was silently left out."""
        zone = campus_timezone(self.store.organizations[COLLEGE])
        first = (utc_now().astimezone(zone) + timedelta(days=7)).replace(hour=23, minute=10, second=0, microsecond=0)
        ago = lambda t: (t - utc_now()).total_seconds() / 60  # noqa: E731
        with deps.persistence.change(self.store, COLLEGE):
            self.add_class("A101", ago(first), ago(first) + 60, name="Night", attendee_count=30)
            self.add_class("A102", ago(first) + 55, ago(first) + 115, name="Early", attendee_count=30)  # 00:05 on the next day
        for room in ("A102", "A103", "S101", "S102"):
            self.change(room, status="MAINTENANCE")
        plan = self.ask("POST", "/from-timetable", body={"first_day": str(first.date()), "last_day": str(first.date() + timedelta(days=1)), "only_trouble": False})
        night = next(c for c in plan["classes"] if c["code"] == "Night")
        self.assertEqual((night["date"], night["start"], night["end"]), (str(first.date()), "23:10", "00:10"))
        plan = self.do(plan, "solve")
        self.assertEqual((len(self.rooms(plan)), len(plan["result"]["without_room"])), (1, 1))  # they overlap by five minutes, and one room is left

    def test_a_class_that_is_cancelled_since_is_said(self) -> None:
        self.add("Physics,A101,Mon,09:00,10:00,10,4A", head=self.HEAD)
        plan = self.do(self.from_timetable(trouble=False), "solve")
        with deps.persistence.change(self.store, COLLEGE):
            for ev in self.rows():
                self.store.schedules[ev["event_id"]]["status"] = "CANCELLED"
        self.assertIn("Physics is on 0 days now", self.do(plan, "approve", self.admin, 409)["detail"])

    def test_a_computer_lab_is_for_classes_that_ask_for_it(self) -> None:
        self.change("A101", type="computer_lab")
        self.add("Programming,A101,Mon,09:00,10:00,10,4A", head=self.HEAD)
        plan = self.from_timetable(trouble=False)
        self.assertEqual(plan["classes"][0]["kind"], "computer_lab")
        self.assertEqual(self.rooms(self.do(plan, "solve")), {"Programming": "A101"})
        for room in ("A102", "A103", "S101", "S102"):
            self.change(room, status="MAINTENANCE")
        plan = self.solved(cls("ENGLISH", 10, start="12:00", end="13:00"), cls("CODING", 10, kind="computer_lab", start="14:00", end="15:00"))
        self.assertEqual(self.rooms(plan), {"CODING": "A101"})

    def test_sections_that_sit_together_stay_together(self) -> None:
        self.add("Physics,A101,Mon,09:00,10:00,50,4A", "Optics,A101,Mon,09:00,10:00,50,4B", head=self.HEAD)
        plan = self.do(self.from_timetable(trouble=False), "solve")
        self.assertEqual([(c["code"], c["students"], c["groups"]) for c in plan["classes"]], [("Optics + Physics", 100, ["4B", "4A"])])  # both groups, also if the old room had 60 seats
        self.assertGreaterEqual(self.store.spaces[self.rooms(plan)["Optics + Physics"]]["capacity"], 100)
        self.assertEqual(plan["result"]["classes"][0]["times"], 2)

    def test_when_a_class_is_comes_only_from_the_timetable(self) -> None:
        self.add("Physics,A101,Mon,09:00,10:00,50,4A", head=self.HEAD)
        plan = self.from_timetable(trouble=False)
        saved = self.plan({**plan["classes"][0], "start": "15:00", "end": "16:00", "days": [4], "students": 55}, plan_id=plan["plan_id"])["classes"][0]
        self.assertEqual((saved["start"], saved["days"] or saved["date"], saved["students"], len(saved["events"])), ("09:00", [0], 55, 2))


class TestFile(AllocationCase):
    def read(self, text: str, status: int = 200) -> dict:
        return self.ask("POST", "/read-file", body={"file_name": "classes.csv", "file_base64": base64.b64encode(text.encode()).decode()}, status=status)

    def test_a_list_from_a_spreadsheet(self) -> None:
        got = self.read(
            "Course code,Groups,Students,Day,Start time,End time,Equipment,Building\nCS1,4A,60,Mon/Wed,09:00,10:00,Projector; computers,Science Block\n"
            "CS2,4A,30-35,Tue,09:00,10:00,,\nCS3,4A,30,Someday,09:00,10:00,,\nCS4,4A,30,Tue,09:00,10:00,rocket,\n")
        self.assertEqual(got["left_out_in_all"], 3)
        only = got["classes"][0]
        self.assertEqual((only["days"], only["needs"], only["building_id"], only["students"]), ([0, 2], ["projector", "workstations"], "sci", 60))
        self.assertIn("headings", self.read("a,b\n1,2\n", 400)["detail"])


class TestRoomsHaveThings(AllocationCase):
    def test_what_is_in_a_room_can_be_changed(self) -> None:
        def edit(status: int = 200, **what):
            res = self.call("PATCH", f"/api/v1/spatial/{COLLEGE}/units/A101", self.admin, {"tenant_id": COLLEGE, **what})
            self.assertEqual(res.status_code, status, res.text)
            return res.json()

        room = edit(equipment=["workstations"], step_free=True, department="Physics", exam_grade=False)
        self.assertEqual((equipment_of(room), room["step_free"], room["department"], room["exam_grade"], room["capacity"]), ({"workstations"}, True, "Physics", False, 60))
        self.assertEqual(equipment_of(edit(name="Lab")), {"workstations"})
        edit(400, equipment=["rocket"])

    def test_the_page_offers_the_same_equipment(self) -> None:
        page = (Path(__file__).parent.parent / "frontend" / "buildings.js").read_text(encoding="utf-8")
        listed = re.search(r"const EQUIPMENT = \{(.*?)\};", page)
        self.assertEqual(dict(re.findall(r'(\w+): "([^"]+)"', listed[1])), EQUIPMENT)


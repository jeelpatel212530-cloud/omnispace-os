"""The operations agent: it finds what will go wrong, solves it only as far as it may, checks what it did, and can take it back."""

import unittest
from datetime import timedelta
from typing import Any, Dict, List
from unittest.mock import patch

from backend import deps
from backend.core import parse_iso
from backend.operations_agent import run_all
from tests.campus_case import COLLEGE, CampusCase
from tests.test_access_control import HOME

G = f"/api/v1/agent/{COLLEGE}"
DAY = 24 * 60


class AgentCase(CampusCase):
    def setUp(self) -> None:
        super().setUp()
        self.agent = deps.operations_agent
        self.told: List[tuple] = []
        tell = patch.object(self.agent, "tell", lambda *a, **k: self.told.append((a, k)))
        tell.start()
        self.addCleanup(tell.stop)
        self.addCleanup(self.store.agent_proposals.clear)
        self.addCleanup(self.store.agent_settings.clear)

    def mode(self, mode: str, *by_itself: str) -> None:
        res = self.call("PUT", f"{G}/settings", self.manager, {"mode": mode, "by_itself": list(by_itself)})
        self.assertEqual(res.status_code, 200, res.text)

    def run_now(self) -> Dict[str, Any]:
        res = self.call("POST", f"{G}/run", self.manager, {})
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def seen(self, part: str = "open") -> List[Dict[str, Any]]:
        return self.call("GET", G, self.manager).json()[part]

    def decide(self, p: Dict[str, Any], what: str, who: Dict[str, Any] | None = None) -> Any:
        return self.call("POST", f"{G}/proposals/{p['proposal_id']}/{what}", who or self.manager, {})

    def close(self, room: str) -> None:
        self.assertEqual(self.post("/api/v1/work-orders", self.manager, space_id=room, description="Ceiling").status_code, 200)

    def room_of(self, event: str) -> str:
        return self.store.schedules[event]["space_id"]


class TestWhatItFinds(AgentCase):
    def test_each_kind_of_problem(self) -> None:
        self.add_class("A101", DAY, DAY + 60, "Physics")
        self.add_class("A102", DAY, DAY + 60, "Chemistry")
        self.add_class("A102", DAY + 30, DAY + 90, "Biology")
        self.add_class("A103", DAY, DAY + 60, "History", attendee_count=55)
        self.add_class("S101", DAY, DAY + 60, "Fine")
        self.close("A101")
        with deps.persistence.change(self.store, COLLEGE):
            deps.asset_wo_engine.add_asset(COLLEGE, "CENTRAL_ADMIN", "S102", "Projector", "IT_AV" if "IT_AV" in deps.asset_wo_engine.CATEGORY_ROLE_MAP else next(iter(deps.asset_wo_engine.CATEGORY_ROLE_MAP)), 100)
            next(iter(self.store.assets.values()))
            for asset in self.store.assets.values():
                if asset["tenant_id"] == COLLEGE:
                    asset.update(health_status="WARNING", cumulative_runtime_hrs=90.0)
        self.assertEqual(self.run_now()["found"], 4)
        kinds = {p["kind"]: p for p in self.seen()}
        self.assertEqual(set(kinds), {"CLOSED_ROOM", "TWO_CLASSES", "TOO_SMALL", "SERVICE_DUE"})
        self.assertIn("Biology", kinds["TWO_CLASSES"]["title"])
        self.assertIn("55 people, but A103 has 30 seats", kinds["TOO_SMALL"]["title"])
        self.assertEqual(self.run_now()["new"], 0)  # the same ones are not proposed twice
        self.assertEqual(len([t for t in self.told if t[0][1] == "AGENT_REPORT"]), 1)

        done = self.decide(kinds["SERVICE_DUE"], "approve").json()
        self.assertEqual(done["status"], "DONE")
        self.assertNotIn("S102", self.store.closed_rooms(COLLEGE))  # a service does not close the room

    def test_rooms_are_chosen_together(self) -> None:
        """Small fits only A103 or S102, large only S102: taking them one by one, the first could take the wrong one."""
        for room in ("A102", "S101"):
            self.add_class(room, DAY - 60, DAY + 120, f"In {room}")
        self.add_class("A101", DAY, DAY + 60, "Small", attendee_count=20)
        self.add_class("A101", DAY + 60, DAY + 120, "After", attendee_count=20)
        self.add_room("BIG", "arts", 110)
        large = self.add_class("BIG", DAY, DAY + 60, "Large", attendee_count=100)
        self.close("A101")
        self.close("BIG")
        self.run_now()
        where = {p["step"]["event_id"]: p["step"]["to"] for p in self.seen()}
        self.assertEqual(where.pop(large), "S102")
        self.assertEqual(set(where.values()), {"A103"})

    def test_when_there_is_no_way_it_says_why(self) -> None:
        self.add_class("S102", DAY, DAY + 60, "Everybody", attendee_count=115)
        self.close("S102")
        self.run_now()
        [p] = self.seen()
        self.assertEqual((p["status"], p["step"]), ("NEEDS_YOU", None))
        self.assertIn("needs 115 seats", p["plan"])
        self.assertEqual(self.decide(p, "approve").status_code, 409)

    def test_a_lab_class_goes_only_to_the_same_kind_of_lab(self) -> None:
        self.add_room("LAB-1", "sci", 60, "wet_lab")
        self.add_class("LAB-1", DAY, DAY + 60, "Titration")
        self.close("LAB-1")
        self.run_now()
        self.assertEqual(self.seen()[0]["status"], "NEEDS_YOU")


class TestWhatItDoes(AgentCase):
    def one_problem(self, start: float = DAY, **more: Any) -> str:
        event = self.add_class("A101", start, start + 60, "Physics", **{"created_by": "teacher@example.com", **more})
        self.close("A101")
        return event

    def test_it_only_proposes_until_somebody_decides(self) -> None:
        event = self.one_problem()
        self.run_now()
        self.assertEqual(self.room_of(event), "A101")
        [p] = self.seen()
        self.assertEqual(self.decide(p, "approve", self.teacher).status_code, 403)
        done = self.decide(p, "approve").json()
        self.assertEqual((done["status"], self.room_of(event)), ("DONE", "A103"))
        self.assertEqual([t for t in self.told if t[0][1] == "CLASS_MOVED"][0][1]["only_to"], ["teacher@example.com"])
        self.assertEqual(self.run_now()["found"], 0)

        self.assertTrue(self.seen("past")[0]["may_undo"])
        self.assertEqual(self.decide(p, "undo").status_code, 200)
        self.assertEqual(self.room_of(event), "A101")
        self.run_now()
        self.assertEqual((self.room_of(event), self.seen()), ("A101", []))  # taken back once is left alone

    def test_declined_is_not_proposed_again(self) -> None:
        self.one_problem()
        self.run_now()
        self.decide(self.seen()[0], "decline")
        self.assertEqual(self.run_now()["new"], 0)
        self.assertEqual(self.seen(), [])

    def test_by_itself_only_what_it_may(self) -> None:
        event = self.one_problem()
        self.mode("ACT", "TOO_SMALL")
        self.assertEqual(self.run_now()["done"], 0)
        self.mode("ACT", "CLOSED_ROOM")
        self.assertEqual(self.run_now()["done"], 1)
        self.assertEqual(self.room_of(event), "A103")
        self.assertEqual(self.seen("past")[0]["by"], "")

    def test_an_exam_and_a_class_that_starts_soon_wait_for_a_person(self) -> None:
        self.mode("ACT", "CLOSED_ROOM")
        exam = self.one_problem(priority_weight=100)
        soon = self.add_class("A101", 30, 60, "Soon")
        self.assertEqual(self.run_now()["done"], 0)
        self.assertEqual({p["step"]["event_id"] for p in self.seen()}, {exam, soon})

    def test_not_more_than_ten_at_once(self) -> None:
        for n in range(12):
            self.add_class("A101", DAY + 100 * n, DAY + 100 * n + 60, f"C{n}")
        self.close("A101")
        self.mode("ACT", "CLOSED_ROOM")
        self.assertEqual(self.run_now()["done"], 10)
        self.assertEqual(self.run_now()["done"], 2)

    def test_off_and_the_regular_job(self) -> None:
        event = self.one_problem()
        self.mode("OFF")
        self.assertEqual(self.run_now()["found"], 0)
        run_all(self.agent, deps.persistence, [COLLEGE])
        self.assertEqual(self.seen(), [])
        self.mode("ACT", "CLOSED_ROOM")
        self.assertEqual(run_all(self.agent, deps.persistence, [COLLEGE])["done"], 1)
        self.assertEqual(self.room_of(event), "A103")

    def test_a_plan_that_is_out_of_date_is_not_carried_out(self) -> None:
        event = self.one_problem()
        self.run_now()
        [p] = self.seen()
        self.add_class(p["step"]["to"], DAY + 10, DAY + 20, "Quicker")
        self.assertEqual(self.decide(p, "approve").status_code, 409)
        self.assertEqual(self.room_of(event), "A101")
        self.run_now()
        self.assertNotEqual(self.seen()[0]["step"]["to"], p["step"]["to"])

    def test_a_step_that_does_not_help_is_taken_back(self) -> None:
        event = self.one_problem()
        self.run_now()
        [p] = self.seen()
        look, calls = self.agent.look, []

        def still_wrong(tenant_id: str) -> List[Dict[str, Any]]:
            calls.append(1)
            return look(tenant_id) if len(calls) == 1 else [{"key": "x", "title": "Still wrong.", "event": self.store.schedules[event]}]

        with patch.object(self.agent, "look", still_wrong):
            self.assertEqual(self.decide(p, "approve").json()["status"], "FAILED")
        self.assertEqual(self.room_of(event), "A101")
        self.assertNotIn("moved_at", self.store.schedules[event])

    def test_a_solved_problem_goes_away(self) -> None:
        event = self.one_problem()
        self.run_now()
        with deps.persistence.change(self.store, COLLEGE):
            self.store.schedules[event]["status"] = "CANCELLED"
        self.run_now()
        self.assertEqual(self.seen(), [])

    def test_who_may_see_it(self) -> None:
        for who in (self.student, self.teacher, self.login("CENTRAL_ADMIN", HOME)):
            for method, path, body in (("GET", G, None), ("POST", f"{G}/run", {}), ("PUT", f"{G}/settings", {"mode": "OFF"})):
                self.assertEqual(self.call(method, path, who, body).status_code, 403, path)
        self.assertEqual(self.call("PUT", f"{G}/settings", self.manager, {"mode": "ACT", "by_itself": []}).status_code, 400)

    def test_what_somebody_may_not_do_the_agent_does_not_do_for_them(self) -> None:
        self.add_class("A101", DAY, DAY + 60, "Physics")
        self.close("A101")
        self.run_now()
        [p] = self.seen()
        with patch.object(deps.governance_engine, "rights_of", lambda *_a: {"manage_timetable": False}):
            self.assertEqual(self.decide(p, "approve").status_code, 403)
            self.assertEqual(self.call("PUT", f"{G}/settings", self.manager, {"mode": "ACT", "by_itself": ["CLOSED_ROOM"]}).status_code, 403)
            self.assertEqual(self.call("PUT", f"{G}/settings", self.manager, {"mode": "ACT", "by_itself": ["SERVICE_DUE"]}).status_code, 200)
        self.assertEqual(self.decide(p, "approve").status_code, 200)
        with patch.object(deps.governance_engine, "rights_of", lambda *_a: {"manage_timetable": False}):
            self.assertEqual(self.decide(p, "undo").status_code, 403)

    def test_a_yes_counts_only_for_the_room_that_was_shown(self) -> None:
        self.add_class("A101", DAY, DAY + 60, "Physics")
        self.close("A101")
        self.run_now()
        [shown] = self.seen()
        self.add_class(shown["step"]["to"], DAY, DAY + 60, "Somebody else")
        self.assertEqual(self.run_now()["new"], 0)  # the same problem: nobody is told twice
        [now] = self.seen()
        self.assertNotEqual(now["step"]["to"], shown["step"]["to"])
        self.assertIn(self.decide(shown, "approve").status_code, (403, 404))
        self.assertEqual(self.decide(now, "approve").status_code, 200)

    def test_a_class_that_became_an_exam_is_left_to_people(self) -> None:
        event = self.add_class("A101", DAY, DAY + 60, "Physics")
        self.close("A101")
        self.run_now()
        with deps.persistence.change(self.store, COLLEGE):
            self.store.schedules[event]["priority_weight"] = 100
        self.mode("ACT", "CLOSED_ROOM")
        self.assertEqual(self.run_now()["done"], 0)
        self.assertEqual(self.room_of(event), "A101")

    def test_going_back_pushes_nobody_aside(self) -> None:
        first = self.add_class("A102", DAY, DAY + 60, "Chemistry")
        self.add_class("A102", DAY + 30, DAY + 90, "Biology")
        self.run_now()
        [p] = self.seen()
        self.assertEqual(self.decide(p, "approve").json()["status"], "DONE")
        with deps.persistence.change(self.store, COLLEGE):
            self.store.schedules[first]["status"] = "CANCELLED"
        self.add_class("A102", DAY + 30, DAY + 90, "Guest lecture")
        self.assertFalse(self.seen("past")[0]["may_undo"])
        self.assertEqual(self.decide(p, "undo").status_code, 409)

    def test_a_room_that_is_gone_cannot_be_gone_back_to(self) -> None:
        self.add_class("A101", DAY, DAY + 60, "Physics")
        self.close("A101")
        self.run_now()
        [p] = self.seen()
        self.decide(p, "approve")
        with deps.persistence.change(self.store, COLLEGE):
            self.store.agent_proposals[p["proposal_id"]]["step"]["from"] = "gone"
        self.assertIn("does not exist", self.decide(p, "undo").json()["detail"])

    def test_the_class_that_is_on_now_counts(self) -> None:
        on = self.add_class("A101", -30, 30, "Physics")
        soon = self.add_class("A101", 10, 60, "Biology")
        self.run_now()
        [p] = self.seen()
        self.assertEqual((p["kind"], p["step"]["event_id"]), ("TWO_CLASSES", soon))
        self.assertEqual(self.room_of(on), "A101")

    def test_the_time_of_a_class_never_changes(self) -> None:
        event = self.one_problem()
        before = self.store.schedules[event]["start_time"]
        self.mode("ACT", "CLOSED_ROOM")
        self.run_now()
        self.assertEqual(self.store.schedules[event]["start_time"], before)
        self.assertGreater(parse_iso(before) - parse_iso(self.store.schedules[event]["moved_at"]), timedelta(hours=2))


if __name__ == "__main__":
    unittest.main()

"""Heavy work on a computer of the institution: planning rooms and exams, and its language model. The computer asks for work; nobody can reach into the campus."""

import base64
import gzip
import re
import threading
import time
import unittest
from unittest.mock import patch

from backend import campus_program, deps, solving
from backend.campus_computers import CampusComputers, ComputerProblem, computers
from tests.campus_case import COLLEGE
from tests.test_allocation import AllocationCase, cls
from tests.test_device_keys import KeyCase

OFFERS = {"solve": "OR-Tools", "chat": "qwen3:14b", "embed": "bge-m3", "about": "16 processors, NVIDIA RTX 4090"}
OTHER = "horizon-univ"


class TestQueue(unittest.TestCase):
    def setUp(self) -> None:
        self.computers = CampusComputers()

    def test_work_goes_to_a_computer_of_the_same_institution_and_comes_back(self) -> None:
        self.assertFalse(self.computers.there("a", "solve"))
        self.assertIsNone(self.computers.take("b", "k2", "Other", OFFERS, ["solve"]))
        self.assertIsNone(self.computers.take("a", "k1", "Lab", OFFERS, ["solve"]))
        self.assertTrue(self.computers.there("a", "solve"))
        self.assertFalse(self.computers.there("a", "pictures"))
        answers: list = []
        asking = threading.Thread(target=lambda: answers.append(self.computers.do("a", "solve", {"n": 1}, 5)))
        asking.start()
        job = None
        for _ in range(100):
            self.assertIsNone(self.computers.take("b", "k2", "Other", OFFERS, ["solve"]))
            self.assertIsNone(self.computers.take("a", "k1", "Lab", OFFERS, ["chat"]))
            job = self.computers.take("a", "k1", "Lab", OFFERS, ["solve"])
            if job:
                break
            time.sleep(0.01)
        self.assertEqual((job["kind"], job["content"]), ("solve", {"n": 1}))
        self.assertFalse(self.computers.finish("b", "k2", job["job_id"], {"n": 99}, ""))
        self.assertTrue(self.computers.finish("a", "k1", job["job_id"], {"n": 2}, ""))
        asking.join(2)
        self.assertEqual(answers, [{"n": 2}])
        self.assertFalse(self.computers.finish("a", "k1", job["job_id"], {"n": 3}, ""))
        [one] = self.computers.status("a")
        self.assertEqual((one["name"], one["about"], one["done"], one["failed"], one["connected"]), ("Lab", OFFERS["about"], 1, 0, True))

    def test_nobody_waits_for_ever(self) -> None:
        self.computers.take("a", "k1", "Lab", OFFERS, ["solve"])
        with self.assertRaisesRegex(ComputerProblem, "did not answer in time"):
            self.computers.do("a", "solve", {}, 0.05)
        self.assertIsNone(self.computers.take("a", "k1", "Lab", OFFERS, ["solve"]), "work that nobody waits for is not done")
        with self.assertRaisesRegex(ComputerProblem, "No computer"):
            self.computers.do("a", "pictures", {}, 5)

    def test_a_computer_that_went_away_does_not_count(self) -> None:
        self.computers.take("a", "k1", "Lab", OFFERS, ["solve"])
        with patch("backend.campus_computers.monotonic", lambda: time.monotonic() + 1000):
            self.assertFalse(self.computers.there("a", "solve"))
            self.assertFalse(self.computers.status("a")[0]["connected"])

    def test_too_much_at_once_is_refused(self) -> None:
        self.computers.take("a", "k1", "Lab", OFFERS, ["solve"])
        with patch("backend.campus_computers.MOST_WAITING", 0), self.assertRaisesRegex(ComputerProblem, "too much to do"):
            self.computers.do("a", "solve", {}, 5)


class ComputerCase(KeyCase):
    def setUp(self) -> None:
        super().setUp()
        computers.clear()
        self.addCleanup(computers.clear)
        self.done: list = []

    def take(self, key: str, status: int = 200, **more) -> dict:
        res = self.call("POST", f"/api/v1/connectors/{COLLEGE}/jobs/take", {"X-Connector-Key": key}, {"offers": OFFERS, "wants": ["solve"], "wait": 0, **more})
        self.assertEqual(res.status_code, status, res.text)
        return res.json()

    def connect(self, kinds: tuple, offers: dict | None = None, model=None) -> None:
        """The real program for the computer, only that it reaches the server without a network."""
        settings = {"omnispace": "https://x", "institution": COLLEGE, "key": self.key(purpose="computing"), "model_url": "http://localhost:11434/v1", "chat": "qwen3:14b", "embed": "", "pictures": "", **(offers or {})}
        stop = threading.Event()

        def post(_settings, path, content):
            res = self.call("POST", f"/api/v1/connectors/{COLLEGE}/{path}", {"X-Connector-Key": settings["key"]}, {**content, **({"wait": 0} if path == "jobs/take" else {})})
            self.assertEqual(res.status_code, 200, res.text)
            if path == "jobs/take" and res.json()["job"]:
                self.done.append(res.json()["job"]["kind"])
            elif path == "jobs/take":
                time.sleep(0.02)
            return res.json()

        changes = [patch.object(campus_program, "_post", post), patch.object(campus_program, "_ask_model", model or (lambda *_: {}))]
        for change in changes:
            change.start()
            self.addCleanup(change.stop)
        working = threading.Thread(target=campus_program.serve, args=(settings, list(kinds), stop.is_set))
        working.start()
        self.addCleanup(working.join, 10)
        self.addCleanup(stop.set)
        for _ in range(200):
            if computers.there(COLLEGE, kinds[0]):
                return
            time.sleep(0.02)
        self.fail("the computer did not arrive")


class TestDoor(ComputerCase):
    def test_only_a_key_for_computing_gets_work(self) -> None:
        self.assertEqual(self.take(self.key(purpose="computing")), {"job": None})
        for purpose in ("counts", "attendance", "lists"):
            self.take(self.key(purpose=purpose), 403)
        self.take("", 401)
        self.take("snk_computing_0000.x", 401)
        key = self.key(purpose="computing")
        res = self.call("POST", f"/api/v1/connectors/{OTHER}/jobs/take", {"X-Connector-Key": key}, {"offers": OFFERS, "wants": ["solve"], "wait": 0})
        self.assertIn(res.status_code, (401, 403))
        self.assertEqual(self.send(key), set())

    def test_an_ended_key_gets_nothing_from_that_moment(self) -> None:
        key = self.key(purpose="computing")
        self.take(key)
        self.assertEqual(self.call("DELETE", f"/api/v1/connectors/{COLLEGE}/keys/{key.split('.')[0]}", self.admin).status_code, 200)
        self.take(key, 401)
        self.assertFalse(computers.there(COLLEGE, "solve"))

    def test_the_admin_sees_the_computers_and_nobody_else(self) -> None:
        self.take(self.key(purpose="computing", label="GPU server"))
        path = f"/api/v1/connectors/{COLLEGE}/computers"
        seen = self.call("GET", path, self.admin).json()["computers"]
        self.assertEqual([(c["name"], c["connected"], c["offers"]["chat"]) for c in seen], [("GPU server", True, "qwen3:14b")])
        for who in (self.teacher, self.student):
            self.assertEqual(self.call("GET", path, who).status_code, 403)
        self.assertIn(self.call("GET", path, self.login("CENTRAL_ADMIN", OTHER)).status_code, (403, 404))

    def test_the_program_is_one_file_that_runs_alone(self) -> None:
        source = campus_program.text()
        compile(source, "omnispace_campus.py", "exec")
        self.assertIn("def serve(", source)
        self.assertNotIn("from backend", source.split("# ---- the program ----")[1])


class TestPlanning(ComputerCase, AllocationCase):
    LIST = [cls("P1", 50), cls("P2", 30), cls("M1", 100)]

    def test_rooms_are_planned_on_the_computer_of_the_institution(self) -> None:
        self.connect(("solve",))
        with patch.object(solving, "SMALL", 0), patch.object(solving, "_here", side_effect=AssertionError("the server did it itself")):
            plan = self.solved(*self.LIST)
        self.check(plan)
        self.assertEqual(plan["result"]["without_room"], [])
        self.assertIn("solve", self.done)

    def test_what_is_small_stays_here(self) -> None:
        self.connect(("solve",))
        self.check(self.solved(*self.LIST))
        self.assertEqual(self.done, [])

    def test_too_large_for_this_server_and_no_computer(self) -> None:
        plan = self.plan(*self.LIST)
        with patch.object(solving, "SMALL", 0), patch.dict("os.environ", {"SOLVE_HERE_UP_TO": "1"}):
            res = self.do(plan, "solve", status=409)
        self.assertIn("a computer of your institution", res["detail"])

    def test_a_wrong_answer_is_not_taken(self) -> None:
        with patch.object(solving, "SMALL", 0), patch.object(computers, "there", lambda *_: True):
            for answer in ({}, {"status": "OPTIMAL", "objective": 1, "solution": "x"}, {"status": 4, "objective": 1.0, "solution": campus_program.packed([1, 2])}, {"status": 4, "objective": float("nan"), "solution": ""}):
                with patch.object(computers, "do", lambda *_a, answer=answer: answer):
                    self.check(self.solved(*self.LIST))  # done here instead

    def test_an_answer_that_breaks_a_rule_is_worked_out_again_here(self) -> None:
        """Codex, 28 December: two classes in one room at the same time ended in "Internal server error"."""
        big = [cls("P1", 100), cls("P2", 100)]  # only S102 has so many seats

        def both(_tenant, _kind, job, _seconds):
            lines = gzip.decompress(base64.b64decode(job["model"])).decode()
            names = re.findall(r'variables \{\s*name: "([^"]*)"', lines)
            return {"status": 4, "objective": 0.0, "solution": campus_program.packed([int(not n.startswith("missing")) for n in names])}

        with patch.object(solving, "SMALL", 0), patch.object(computers, "there", lambda *_: True), patch.object(computers, "do", both):
            plan = self.solved(*big)
        self.check(plan)
        self.assertEqual(len(plan["result"]["without_room"]), 1)

    def test_impossible_is_believed_only_after_trying_it_here(self) -> None:
        impossible = {"status": 3, "objective": 0.0, "solution": campus_program.packed([1])}
        with patch.object(solving, "SMALL", 0), patch.object(computers, "there", lambda *_: True), patch.object(computers, "do", lambda *_: impossible):
            self.assertEqual(self.solved(*self.LIST)["result"]["without_room"], [])

    def test_every_rule_of_a_model_is_checked(self) -> None:
        from ortools.sat.python import cp_model
        m = cp_model.CpModel()
        a, b, n = m.new_bool_var("a"), m.new_bool_var("b"), m.new_int_var(0, 9, "n")
        m.add_at_most_one([a, b])
        m.add_max_equality(n, [a, b])
        m.add(n + a <= 1).only_enforce_if(~b)
        m.minimize(2 * n + 3)
        for values, objective, good in (([0, 1, 1], 5, True), ([0, 0, 0], 3, True), ([1, 1, 1], 5, False), ([0, 1, 0], 3, False), ([1, 0, 1], 5, False), ([0, 1, 1], 4, False), ([0, 2, 2], 7, False)):
            self.assertEqual(solving.keeps_every_rule(m.proto, values, objective), good, values)
        m.add_all_different([a, n])  # a kind of rule that nobody uses here yet: not checked is not kept
        self.assertFalse(solving.keeps_every_rule(m.proto, [0, 1, 1], 5))


class TestModel(ComputerCase):
    def setUp(self) -> None:
        super().setUp()
        self.asked: list = []

    def model(self, url: str, body: dict, _seconds: float) -> dict:
        self.asked.append((url, body))
        if url.endswith("/embeddings"):
            return {"data": [{"index": n, "embedding": [1.0, float("fee" in t.lower())]} for n, t in enumerate(body["input"])]}
        return {"choices": [{"message": {"content": '{"rooms": [{"kind": "study_room", "count": 3}]}'}}], "usage": {"prompt_tokens": 5, "completion_tokens": 6}}

    def choose(self) -> None:
        with deps.persistence.change(self.store, COLLEGE):
            deps.ai_models.check_choice(self.store.organizations[COLLEGE], "LOCAL_LLM")
            self.store.organizations[COLLEGE]["ai_copilot_mode"] = "LOCAL_LLM"

    def test_a_description_is_read_by_the_model_in_the_campus(self) -> None:
        with self.assertRaisesRegex(ValueError, "no language model"):
            self.choose()
        self.connect(("chat",), model=self.model)
        self.choose()
        res = self.call("POST", f"/api/v1/building-plans/{COLLEGE}", self.admin, {"text": "one floor, 2 classrooms and 3 dance studios"})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(sum(p["kind"] == "study_room" for p in res.json()["layout"]["parts"]), 3)
        [(url, body)] = self.asked
        self.assertEqual((url, body["model"]), ("http://localhost:11434/v1/chat/completions", "qwen3:14b"))
        used = deps.ai_models.used(COLLEGE)["rows"]
        self.assertEqual([(r["service"], r["model"], r["calls"], r["cost_usd"]) for r in used], [("Own server", "qwen3:14b", 1, 0)])

    def test_the_computer_decides_whether_its_model_thinks_first(self) -> None:
        with patch.object(campus_program, "_ask_model") as ask:
            for thinking in ({}, {"thinking": False}):
                campus_program.do({"model_url": "http://m/v1", "chat": "a", "embed": "b", **thinking}, {"kind": "chat", "content": {}, "seconds": 5})
            campus_program.do({"model_url": "http://m/v1", "chat": "a", "embed": "b", "thinking": False}, {"kind": "embed", "content": {}, "seconds": 5})
        self.assertEqual([call.args[1].get("reasoning_effort") for call in ask.call_args_list], [None, "none", None])

    def test_without_the_computer_no_other_service_stands_in(self) -> None:
        self.connect(("chat",), model=self.model)
        self.choose()
        with patch.object(deps.ai_models, "ask_outside", side_effect=AssertionError("went outside")), patch("backend.ai_models.campus_model", lambda _tenant: None):  # it was switched off
            self.assertEqual(deps.ai_models.order(self.store.organizations[COLLEGE]), [])
            res = self.call("POST", f"/api/v1/building-plans/{COLLEGE}", self.admin, {"text": "one floor, 2 classrooms and 3 dance studios"})
        self.assertEqual(res.status_code, 200)
        self.assertIn("not understood", " ".join(n["text"] for n in res.json()["notes"]))

    def test_a_picture_of_a_plan_is_read_in_the_campus(self) -> None:
        plan = '{"building": {"name": "Ink Block", "floors_count": 1}, "rooms": [{"code": "I1", "name": "Ink 1", "type": "classroom", "floor_number": 1, "capacity": 30}]}'
        self.connect(("pictures",), {"chat": "", "pictures": "qwen2.5vl:7b"}, lambda url, body, _s: self.asked.append((url, body)) or {"choices": [{"message": {"content": plan}}]})
        found = deps.spatial_ai_engine._run_spatial_inference("a plan", "none", blueprint_b64="iVBORw0KGgo=", tenant_id=COLLEGE)
        self.assertEqual((found["provider_used"], found["model_used"], found["layout"]["building"]["name"]), ("CAMPUS_COMPUTER", "qwen2.5vl:7b", "Ink Block"))
        self.assertIn("data:image/png;base64,iVBOR", str(self.asked[0][1]["messages"]))

    def test_documents_are_found_by_their_meaning_with_the_model_in_the_campus(self) -> None:
        self.connect(("embed",), {"embed": "bge-m3"}, self.model)
        added = deps.knowledge.add(COLLEGE, "CENTRAL_ADMIN", "a@x", "fees.txt", b"The fee for the hostel is due in July.")
        self.assertEqual(added["note"], "")
        self.assertEqual(self.store.knowledge_documents[added["doc_id"]]["embedded_by"], "bge-m3")
        self.assertTrue(deps.knowledge.list(COLLEGE, "CENTRAL_ADMIN", "a@x")["reads_meaning"])
        found = deps.knowledge.search(COLLEGE, "CENTRAL_ADMIN", "fee")
        self.assertIn("hostel", found[0].text)
        self.assertGreaterEqual(self.done.count("embed"), 2)
        self.assertEqual(set(self.done), {"embed"})


if __name__ == "__main__":
    unittest.main()

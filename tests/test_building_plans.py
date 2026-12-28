"""Plans of buildings: what a description says is in the plan, what is drawn keeps the rules of geometry, and only a plan without mistakes gets into the campus."""

import base64
import random
import struct
import unittest
from unittest.mock import patch

from backend import deps, plan_geometry
from backend.plan_geometry import KINDS, generate, overlap, problems
from backend.plan_words import check_spec, complete, read_words
from tests.campus_case import COLLEGE, CampusCase

BRIEF = "Create a four-floor academic building with eight classrooms on each floor, two laboratories, staircases, elevators, accessible entrances, and a total student capacity of 1,500."


def planned(text: str) -> tuple:
    spec, unread = read_words(text)
    wishes, notes = complete(check_spec(spec))
    return generate(wishes), notes, unread


def of(layout: dict, kind: str, floor: int = 0) -> list:
    return [p for p in layout["parts"] if p["kind"] == kind and floor in (0, p["floor"])]


def wrong(layout: dict) -> list:
    return [p["text"] for p in problems(layout) if p["wrong"]]


class TestReading(unittest.TestCase):
    def test_the_example_of_the_brief(self) -> None:
        layout, notes, unread = planned(BRIEF)
        self.assertEqual((layout["floors"], unread, wrong(layout)), (4, [], []))
        self.assertEqual([len(of(layout, "classroom", f)) for f in range(1, 5)], [8] * 4)
        self.assertEqual(len(of(layout, "wet_lab")), 2)
        self.assertGreaterEqual(plan_geometry.capacity(layout), 1500)
        self.assertLess(plan_geometry.capacity(layout), 1600)
        self.assertEqual((len(of(layout, "stairs", 3)), len(of(layout, "lift", 3))), (2, 2))
        self.assertIn("in the whole building, not on each floor", " ".join(n["text"] for n in notes))

    def test_words_in_many_forms(self) -> None:
        def rooms(text: str) -> list:
            return [(r["kind"], r["count"], r["on"], r["seats"]) for r in read_words(text)[0]["rooms"]]

        self.assertEqual(rooms("4 classrooms for 60 students and 2 computer labs on each floor"), [("classroom", 4, "each", 60), ("computer_lab", 2, "each", 0)])
        self.assertEqual(rooms("On the ground floor a canteen and an office. Floors 2 to 4: 3 seminar rooms"), [("canteen", 1, [1], 0), ("office", 1, [1], 0), ("seminar_room", 3, [2, 3, 4], 0)])
        self.assertEqual(rooms("ten 60-seat classrooms per floor; one library on floor 2"), [("classroom", 10, "each", 60), ("library", 1, [2], 0)])
        self.assertEqual(read_words("G+2 block called Newton Block: 3 offices")[0]["floors"], 3)
        self.assertEqual(read_words("G+2 block called Newton Block: 3 offices")[0]["name"], "Newton Block")
        spec = read_words("two storey wing, seminar room of 8 x 6 m next to the library, a library, no lift, plot of 60 by 30 m")[0]
        self.assertEqual((spec["floors"], spec["lifts"], spec["site"], spec["rooms"][0]["w"], spec["rooms"][0]["near"], len(spec["rooms"])), (2, 0, [60, 30], 8, "library", 2))

    def test_what_is_not_understood_is_said(self) -> None:
        self.assertEqual(read_words("2 floors, 4 classrooms and 3 dance studios")[1], ["3 dance studios"])

    def test_contradictions_are_named(self) -> None:
        def conflicts(text: str) -> str:
            return " ".join(n["text"] for n in planned(text)[1] if n["kind"] == "conflict")

        self.assertIn("hold 120 students, but 500", conflicts("one floor, 3 classrooms for 40 students, 500 students in total"))
        self.assertIn("about 250 in each", conflicts("one floor, 4 classrooms, total capacity of 1000"))
        self.assertIn("without a lift", conflicts("two floors, 4 classrooms, wheelchair accessible, no lift"))
        self.assertIn("rooms on floor 5", conflicts("3 floors, 2 labs on floor 5"))
        self.assertEqual(conflicts(BRIEF), "")
        with self.assertRaisesRegex(ValueError, "Say which rooms"):
            planned("a nice building")
        self.assertIn("6 classrooms on each floor", " ".join(n["text"] for n in planned("Create a new academic building with five floors.")[1]))

    def test_nothing_strange_gets_through(self) -> None:
        room = {"kind": "classroom", "count": 1}
        for bad in (None, [], {"rooms": "x"}, {"rooms": [{"kind": "__class__"}]}, {"rooms": [room], "floors": 10**9}, {"rooms": [{**room, "seats": float("nan")}]}, {"rooms": [{**room, "count": "3"}]}, {"rooms": [room], "site": [1]}):
            with self.assertRaises(ValueError, msg=str(bad)):
                check_spec(bad)
        with self.assertRaisesRegex(ValueError, "400 at most"):
            complete(check_spec({"floors": 20, "rooms": [{**room, "count": 100, "on": "each"}]}))


class TestGeometry(unittest.TestCase):
    def test_every_plan_made_at_random_keeps_the_rules(self) -> None:
        dice = random.Random(7)  # noqa: S311
        for n in range(300):
            floors = dice.randint(1, 8)
            rooms = [{"kind": dice.choice(list(KINDS)), "count": dice.randint(1, 6), "on": dice.choice(["each", None, [dice.randint(1, floors)]]), "seats": dice.choice([0, 0, 25, 90]), "near": dice.choice(["", "", "stairs", "library", "classroom"])} for _ in range(dice.randint(1, 6))]
            wishes, _ = complete(check_spec({"floors": floors, "rooms": rooms, "stairs": dice.randint(1, 4), "lifts": dice.randint(0, 5), "entrances": dice.randint(1, 5), "accessible": False}))
            layout = generate(wishes)
            with self.subTest(n=n):
                self.assertEqual(wrong(layout), [])
                asked = sum(r["count"] * (floors if r["on"] == "each" else len(r["on"]) if r["on"] else 1) for r in wishes["rooms"])
                self.assertEqual(sum(p["kind"] in KINDS for p in layout["parts"]), asked)
                for f in range(1, floors + 1):  # once more, without the checks of the module
                    here = [p for p in layout["parts"] if p["floor"] == f]
                    grid: dict = {}
                    for p in here:
                        for x in range(int(p["x"] * 10), round((p["x"] + p["w"]) * 10), 7):
                            for y in range(int(p["y"] * 10), round((p["y"] + p["d"]) * 10), 7):
                                self.assertIn(grid.setdefault((x, y), p["id"]), (p["id"],))

    def test_rooms_stand_next_to_what_they_should(self) -> None:
        layout, _, _ = planned("one floor, 5 classrooms, a library, a study room next to the library, an office near the entrance")
        library, study, office = (of(layout, k)[0] for k in ("library", "study_room", "office"))
        self.assertIsNotNone(plan_geometry._shared(library, study))
        self.assertEqual(office["x"], min(p["x"] for p in layout["parts"] if p["kind"] in KINDS and p["y"] == office["y"] or p is office))

    def test_every_check_finds_its_mistake(self) -> None:
        layout, _, _ = planned("two floors, 4 classrooms on each floor, 2 entrances, 1 lift, wheelchair accessible")
        first = of(layout, "classroom", 1)[0]
        stairs, lift, way = of(layout, "stairs")[0], of(layout, "lift")[0], of(layout, "corridor", 1)[0]

        def after(*does: dict) -> str:
            return " ".join(wrong(plan_geometry.change(layout, list(does))))

        self.assertIn("overlap", after({"do": "place", "id": first["id"], "x": first["x"] + 2}))
        self.assertIn("no door", after({"do": "place", "id": first["id"], "x": 200}))
        self.assertIn("too small for 50", after({"do": "place", "id": first["id"], "w": 5}))
        self.assertIn("Every room needs its own code", after({"do": "set", "id": first["id"], "code": "102"}))
        self.assertIn("there is no lift", after({"do": "remove", "id": lift["id"]}))
        self.assertIn("No stairs lead to floor 1", after(*({"do": "remove", "id": p["id"]} for p in of(layout, "stairs", 1))))
        self.assertIn("has no corridor", after({"do": "remove", "id": way["id"]}))
        moved = plan_geometry.change(layout, [{"do": "place", "id": stairs["id"], "y": 1.0}])
        self.assertEqual({p["y"] for p in moved["parts"] if p.get("shaft") == stairs["shaft"]}, {1.0})
        self.assertEqual(layout["parts"][0], of(layout, "corridor", 1)[0])  # the old plan is as it was
        moved["parts"] = [{**p, "y": 5.0} if p["id"] == stairs["id"] else p for p in moved["parts"]]
        self.assertIn("same place on every floor", " ".join(wrong(moved)))
        blocked = plan_geometry.change(layout, [{"do": "add", "kind": "office", "floor": 1, "x": way["x"] + way["w"], "y": way["y"], "w": 3, "d": 4, "seats": 1}])
        self.assertIn("in front of an entrance", " ".join(wrong(blocked)))

    def test_a_wall_between_two_rooms_moves_for_both(self) -> None:
        layout, _, _ = planned("one floor, 6 classrooms for 20 students")
        a = of(layout, "classroom")[0]
        b = next(p for p in of(layout, "classroom") if p["y"] == a["y"] and abs(p["x"] - a["x"] - a["w"]) < 0.05)
        new = {p["id"]: p for p in plan_geometry.change(layout, [{"do": "place", "id": a["id"], "w": a["w"] + 1, "neighbours": True}])["parts"]}
        self.assertAlmostEqual(new[a["id"]]["w"] + new[b["id"]]["w"], a["w"] + b["w"])
        self.assertFalse(overlap(new[a["id"]], new[b["id"]]))

    def test_doors_follow_and_stay(self) -> None:
        layout, _, _ = planned("one floor, 4 classrooms")
        room = of(layout, "classroom")[0]
        new = plan_geometry.change(layout, [{"do": "door", "id": room["id"], "side": "S", "at": 3.0}])
        self.assertEqual(new["parts"][layout["parts"].index(room)]["doors"], [{"side": "S", "at": 3.0, "w": 1.0}])
        with self.assertRaisesRegex(ValueError, "no corridor"):
            plan_geometry.change(layout, [{"do": "door", "id": room["id"], "side": "N", "at": 1.0}])

    def test_another_floor_is_like_the_one_below(self) -> None:
        layout, _, _ = planned("two floors, 4 classrooms on each floor")
        four = plan_geometry.change(layout, [{"do": "floors", "count": 4}])
        self.assertEqual((wrong(four), sorted(p["code"] for p in of(four, "classroom", 4))), ([], ["401", "402", "403", "404"]))
        self.assertEqual(wrong(plan_geometry.change(four, [{"do": "floors", "count": 2}])), [])


class PlanCase(CampusCase):
    def setUp(self) -> None:
        super().setUp()
        for kept in (self.store.building_plans, self.store.building_plan_versions):
            self.addCleanup(kept.clear)

    def ask(self, method: str, path: str = "", body: dict | None = None, status: int = 200, who: dict | None = None) -> dict:
        res = self.call(method, f"/api/v1/building-plans/{COLLEGE}{path}", who or self.admin, body)
        self.assertEqual(res.status_code, status, res.text)
        return res.json()

    def do(self, plan: dict, *does: dict, status: int = 200) -> dict:
        return self.ask("POST", f"/{plan['plan_id']}/change", {"version": plan["version"], "does": list(does)}, status)


class TestPlans(PlanCase):
    def test_undo_redo_and_a_change_after_undo(self) -> None:
        plan = self.ask("POST", body={"text": "one floor block called East Wing with 4 classrooms"})
        room = of(plan["layout"], "classroom")[0]
        two = self.do(plan, {"do": "set", "id": room["id"], "name": "Physics", "seats": 30})
        three = self.do(two, {"do": "remove", "id": of(two["layout"], "classroom")[1]["id"]})
        self.assertEqual((three["rooms"], three["can_undo"], three["can_redo"]), (3, True, False))
        back = self.ask("POST", f"/{plan['plan_id']}/go", {"version": 3, "to": 2})
        self.assertEqual((back["rooms"], back["can_redo"], back["layout"]), (4, True, two["layout"]))
        self.assertEqual(self.ask("POST", f"/{plan['plan_id']}/go", {"version": 2, "to": 3})["layout"], three["layout"])
        self.ask("POST", f"/{plan['plan_id']}/go", {"version": 3, "to": 1})
        new = self.do({**plan, "version": 1}, {"do": "floors", "count": 2})
        self.assertEqual([v["number"] for v in new["versions"]], [1, 4])  # 2 and 3 are never used again: a page that still shows them has to load the plan first
        self.do({**plan, "version": 3}, {"do": "floors", "count": 3}, status=409)
        self.do({**plan, "version": 1}, {"do": "floors", "count": 2}, status=409)

    def test_another_change_after_undo_is_not_the_published_version(self) -> None:
        plan = self.ask("POST", body={"text": "one floor block called East Wing with 4 classrooms"})
        rooms = of(plan["layout"], "classroom")
        two = self.do(plan, {"do": "set", "id": rooms[0]["id"], "seats": 30})
        self.ask("POST", f"/{plan['plan_id']}/publish", {"version": two["version"]})
        back = self.ask("POST", f"/{plan['plan_id']}/go", {"version": two["version"], "to": plan["version"]})
        self.assertEqual(back["status"], "DRAFT")
        self.assertEqual(self.ask("POST", f"/{plan['plan_id']}/go", {"version": back["version"], "to": two["version"]})["status"], "PUBLISHED")
        self.ask("POST", f"/{plan['plan_id']}/go", {"version": two["version"], "to": plan["version"]})
        other = self.do(plan, {"do": "remove", "id": rooms[1]["id"]})
        self.assertEqual((other["status"], other["rooms"]), ("DRAFT", 3))
        self.assertEqual(self.ask("POST", f"/{plan['plan_id']}/publish", {"version": other["version"]})["building_id"], self.ask("GET", f"/{plan['plan_id']}")["building_id"])

    def test_only_the_newest_versions_are_kept(self) -> None:
        plan = self.ask("POST", body={"text": "one floor block called East Wing with 4 classrooms"})
        room = of(plan["layout"], "classroom")[0]["id"]
        with patch("backend.building_plans.MOST_VERSIONS", 3):
            for seats in (21, 22, 23, 24):
                plan = self.do(plan, {"do": "set", "id": room, "seats": seats})
        self.assertEqual([v["number"] for v in plan["versions"]], [3, 4, 5])

    def test_into_the_campus_and_once_more(self) -> None:
        plan = self.ask("POST", body={"text": "two floor block called East Wing with 4 classrooms and one office on each floor, 1 lift"})
        before = set(self.store.spaces)
        done = self.ask("POST", f"/{plan['plan_id']}/publish", {"version": 1})
        self.addCleanup(self.store.buildings.pop, done["building_id"], None)
        rooms = [s for s in self.store.spaces.values() if s["space_id"] not in before]
        for s in rooms:
            self.addCleanup(self.store.spaces.pop, s["space_id"], None)
        self.assertEqual((done["created"], len(rooms), len([f for f in self.store.floors.values() if f["building_id"] == done["building_id"]])), (10, 10, 2))
        lesson = next(s for s in rooms if s["type"] == "classroom")
        self.assertEqual((lesson["capacity"], lesson["custom_dimensions"]["h"]), (50, 3.6))
        now = self.ask("GET", f"/{plan['plan_id']}")
        self.assertEqual(now["status"], "PUBLISHED")
        room = of(now["layout"], "classroom")[0]
        changed = self.do(now, {"do": "set", "id": room["id"], "seats": 40}, {"do": "remove", "id": of(now["layout"], "office")[0]["id"]})
        self.assertEqual(changed["status"], "DRAFT")
        again = self.ask("POST", f"/{plan['plan_id']}/publish", {"version": 2})
        self.assertEqual((again["created"], again["updated"], len(again["not_in_plan"])), (0, 9, 1))
        self.assertEqual(self.store.spaces[self.store.building_plans[plan["plan_id"]]["spaces"][room["id"]]]["capacity"], 40)
        # The same building again, taken from the campus: the rooms keep their codes.
        other = self.ask("POST", body={"building_id": done["building_id"]})
        self.assertEqual({p["code"] for p in other["layout"]["parts"] if p["kind"] in KINDS}, {s["code"] for s in rooms})
        same = self.ask("POST", f"/{other['plan_id']}/publish", {"version": 1})
        self.assertEqual((same["created"], same["updated"]), (0, 10))

    def test_a_copied_floor_has_rooms_of_its_own(self) -> None:
        plan = self.ask("POST", body={"text": "two floor block called East Wing with 2 classrooms on each floor"})
        done = self.ask("POST", f"/{plan['plan_id']}/publish", {"version": 1})
        other = self.ask("POST", body={"building_id": done["building_id"]})
        rooms = sum(p["kind"] in KINDS for p in other["layout"]["parts"])
        taller = self.do(other, {"do": "floors", "count": 3})
        again = self.ask("POST", f"/{other['plan_id']}/publish", {"version": taller["version"]})
        self.assertEqual((again["updated"], again["created"]), (rooms, sum(p["kind"] in KINDS and p["floor"] == 3 for p in taller["layout"]["parts"])))
        self.assertGreater(again["created"], 0)

    def test_a_building_with_a_floor_without_rooms_keeps_its_rooms_where_they_are(self) -> None:
        plan = self.ask("POST", body={"text": "three floor block called East Wing with 2 classrooms on each floor"})
        done = self.ask("POST", f"/{plan['plan_id']}/publish", {"version": 1})
        mine = {f["floor_id"]: f for f in self.store.floors.values() if f["building_id"] == done["building_id"]}
        with deps.persistence.change(self.store, COLLEGE):
            middle = next(k for k, f in mine.items() if f["level"] == 2)
            for key in [k for k, s in self.store.spaces.items() if s["floor_id"] == middle]:
                del self.store.spaces[key]
            del self.store.floors[middle]
        def where() -> dict:
            return {s["code"]: self.store.floors[s["floor_id"]]["level"] for s in self.store.spaces.values() if s["building_id"] == done["building_id"]}
        before = where()
        self.assertEqual(set(before.values()), {1, 3})
        other = self.ask("POST", body={"building_id": done["building_id"]})
        self.assertEqual({p["code"]: p["floor"] for p in other["layout"]["parts"] if p["kind"] in KINDS}, before)
        self.ask("POST", f"/{other['plan_id']}/publish", {"version": 1})
        self.assertEqual(where(), before)

    def test_the_way_to_the_stairs_begins_at_the_door(self) -> None:
        layout = self.ask("POST", body={"text": "two floor block called East Wing with 2 classrooms on each floor"})["layout"]
        stairs = {**of(layout, "stairs", 2)[0], "x": 0.0, "y": 0.0, "w": 2.0, "d": 2.0}
        room = {**of(layout, "classroom", 2)[0], "x": 20.0, "w": 6.0, "d": 10.0}
        for side, at, y, far in (("S", 3.0, 0.0, True), ("N", 3.0, 0.0, False), ("E", 5.0, 0.0, False), ("E", 5.0, 3.0, True), ("W", 5.0, 3.0, False)):
            one = {**layout, "parts": [stairs, {**room, "y": y, "doors": [{"side": side, "at": at, "w": 0.0}]}]}
            self.assertEqual(any("to the next stairs" in p["text"] for p in plan_geometry.problems(one)), far, (side, y))

    def test_the_size_of_the_site_stays_in_the_file(self) -> None:
        plan = self.ask("POST", body={"text": "two floor block called East Wing with one classroom on each floor on a site of 10 x 10 m"})
        self.assertTrue(any("does not fit on the site" in p["text"] for p in plan["problems"]))
        res = self.call("GET", f"/api/v1/building-plans/{COLLEGE}/{plan['plan_id']}/plan"+ ".json", self.admin)
        self.assertEqual(res.status_code, 200, res.text)
        back = self.ask("POST", body={"file": res.json()})
        self.assertEqual((back["layout"]["site"], back["problems"]), (plan["layout"]["site"], plan["problems"]))

    def test_a_plan_with_a_mistake_stays_outside(self) -> None:
        plan = self.ask("POST", body={"text": "one floor block called West Wing with 4 classrooms"})
        room = of(plan["layout"], "classroom")[0]
        bad = self.do(plan, {"do": "place", "id": room["id"], "x": room["x"] + 1})
        count = len(self.store.spaces)
        self.assertIn("overlap", self.ask("POST", f"/{plan['plan_id']}/publish", {"version": bad["version"]}, 409)["detail"])
        self.assertEqual(len(self.store.spaces), count)

    def test_files(self) -> None:
        plan = self.ask("POST", body={"text": "two floor block called <b>&East with 4 classrooms on each floor"})
        path = f"/api/v1/building-plans/{COLLEGE}/{plan['plan_id']}/plan"
        saved = self.call("GET", f"{path}.json", self.admin).json()
        copy = self.ask("POST", body={"file": saved})
        self.assertEqual(copy["layout"]["parts"], plan["layout"]["parts"])
        svg, dxf = (self.call("GET", f"{path}.{k}", self.admin).text for k in ("svg", "dxf"))
        self.assertIn("not an architect", svg)
        self.assertNotIn("<b>", svg)
        self.assertEqual(dxf.count("\nTEXT\n"), 2 + len(plan["layout"]["parts"]))
        self.assertTrue(dxf.endswith("EOF\n"))
        for bad in ({}, {"format": "omnispace-plan-1", "layout": {"floors": 1, "parts": [{"kind": "classroom", "floor": 1, "x": "NaN", "y": 0, "w": 5, "d": 5}]}}, {"format": "omnispace-plan-1", "layout": {"floors": 1, "parts": [{"kind": "x"}]}}):
            self.ask("POST", body={"file": bad}, status=400)

    def test_a_3d_model_for_other_programs(self) -> None:
        plan = self.ask("POST", body={"text": "two floor block called East Wing with 2 classrooms on each floor"})
        res = self.call("GET", f"/api/v1/building-plans/{COLLEGE}/{plan['plan_id']}/plan.gltf", self.admin)
        self.assertEqual((res.status_code, res.headers["content-type"]), (200, "model/gltf+json"))
        model = res.json()
        data = base64.b64decode(model["buffers"][0]["uri"].partition(",")[2])
        self.assertEqual((model["asset"]["version"], len(data)), ("2.0", model["buffers"][0]["byteLength"]))
        self.assertIn("not an architect", model["asset"]["copyright"])
        self.assertEqual(len(model["nodes"]), len(plan["layout"]["parts"]) + 1)
        room = of(plan["layout"], "classroom", 2)[0]
        node = next(n for n in model["nodes"] if n["name"] == f"{room['code']} {room['name']}")
        at = model["accessors"][model["meshes"][node["mesh"]]["primitives"][0]["attributes"]["POSITION"]]
        view = model["bufferViews"][at["bufferView"]]
        numbers = struct.unpack_from(f"<{at['count'] * 3}f", data, view.get("byteOffset", 0))
        xs, ys, zs = numbers[0::3], numbers[1::3], numbers[2::3]
        self.assertAlmostEqual(max(xs) - min(xs), room["w"], delta=0.21)
        self.assertAlmostEqual(max(zs) - min(zs), room["d"], delta=0.21)
        self.assertAlmostEqual(min(ys), 3.6, places=3)  # the second floor begins one storey up
        for face in range(6):  # every side looks outwards, or it would be invisible in some programs
            a, b, c = (numbers[(face * 4 + k) * 3:(face * 4 + k) * 3 + 3] for k in range(3))
            u, v, middle = [q - p for p, q in zip(a, b, strict=True)], [q - p for p, q in zip(a, c, strict=True)], [(min(k) + max(k)) / 2 for k in (xs, ys, zs)]
            out = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
            self.assertGreater(sum(o * (p - m) for o, p, m in zip(out, a, middle, strict=True)), 0, face)
        self.assertEqual((at["min"], at["max"]), ([min(xs), min(ys), min(zs)], [max(xs), max(ys), max(zs)]))

    def test_only_who_may_change_buildings(self) -> None:
        plan = self.ask("POST", body={"text": "one floor, 2 classrooms"})
        for who in (self.manager, self.teacher, self.student):
            self.ask("GET", who=who, status=403)
            self.ask("GET", f"/{plan['plan_id']}", who=who, status=403)
            self.ask("POST", body={"text": "one floor, 2 classrooms"}, who=who, status=403)
            self.ask("POST", f"/{plan['plan_id']}/publish", {"version": 1}, 403, who)

    def test_the_model_is_only_asked_for_what_the_rules_do_not_understand(self) -> None:
        said = {"rooms": [{"kind": "study_room", "count": 3, "seats": 20}, {"kind": "classroom", "count": 99}], "floors": 9}
        with patch.object(deps.building_plans, "ask_model", return_value=(check_spec(said), "a-model")) as asked:
            self.ask("POST", body={"text": BRIEF})
            asked.assert_not_called()
            plan = self.ask("POST", body={"text": "2 floors, 4 classrooms and 3 dance studios"})
        self.assertEqual((plan["floors"], len(of(plan["layout"], "classroom")), len(of(plan["layout"], "study_room")), plan["read_by"]), (2, 4, 3, "a-model"))
        without = self.ask("POST", body={"text": "2 floors, 4 classrooms and 3 dance studios"})
        self.assertIn("\"3 dance studios\" was not understood", without["notes"][0]["text"])


if __name__ == "__main__":
    unittest.main()

"""The way inside a building: from an entrance or a room to another room, along corridors, stairs and lifts, for everybody of the institution."""

import random
import unittest

from backend import way_inside
from backend.plan_geometry import KINDS, WALKS
from backend.way_inside import NoWay, entrances, route
from tests.campus_case import COLLEGE, CampusCase
from tests.test_building_plans import planned


def part(name: str, kind: str, x: float, y: float, w: float, d: float, floor: int = 1, doors: tuple = (), shaft: str = "") -> dict:
    return {"id": f"{name}-{floor}", "floor": floor, "kind": kind, "name": name, "code": name if kind in KINDS else "", "seats": 30, "x": x, "y": y, "w": w, "d": d,
            "doors": [{"side": side, "at": at, "w": 1.0, **({"out": True} if out else {})} for side, at, out in doors], **({"shaft": shaft} if shaft else {})}


def two_floors(lift: bool = True) -> dict:
    """A corridor of 30 m from left to right with the entrance on the left; stairs in the middle below, a lift at the far end above."""
    parts = []
    for f in (1, 2):
        parts += [part("Corridor", "corridor", 0, 8, 30, 2, f, (("W", 0.5, True),) if f == 1 else ()),
                  part(f"{f}01", "classroom", 0, 0, 10, 8, f, (("S", 4.5, False),)), part(f"{f}02", "classroom", 10, 0, 10, 8, f, (("S", 7.5, False),)),
                  part(f"{f}03", "classroom", 20, 10, 10, 8, f, (("N", 7.5, False),)), part("Stairs 1", "stairs", 12, 10, 3, 6, f, (("N", 1.0, False),), "stairs1")]
        if lift:
            parts.append(part("Lift 1", "lift", 27, 5.6, 2.4, 2.4, f, (("S", 0.7, False),), "lift1"))
    return {"floors": 2, "storey": 3.6, "parts": parts}


class TestRoute(unittest.TestCase):
    def test_straight_ahead_and_on_the_left(self) -> None:
        way = route(two_floors(), "", "101-1")
        self.assertEqual(way["steps"], ["Go in at the entrance and go straight ahead for about 5 m.", "101 is on your left."])
        self.assertEqual(way["lines"], [{"floor": 1, "points": [[0, 9], [5, 9], [5, 8]]}])
        self.assertEqual(way["metres"], 6)
        self.assertEqual(route(two_floors(), "", "103-1")["steps"][-1], "103 is on your right.")

    def test_up_the_stairs_and_out_in_the_right_direction(self) -> None:
        way = route(two_floors(), "", "203-2", floor_names={1: "Ground floor", 2: "First floor"})
        self.assertEqual(way["steps"], [
            "Go in at the entrance and go straight ahead for about 14 m.", "Take Stairs 1 on your right up to First floor.",
            "Leave Stairs 1, turn right and go straight ahead for about 14 m.", "203 is on your right."])
        self.assertEqual([line["floor"] for line in way["lines"]], [1, 2])

    def test_without_steps_it_goes_by_the_lift_even_if_that_is_longer(self) -> None:
        way = route(two_floors(), "", "201-2", step_free=True)
        self.assertIn("Take Lift 1 on your left up to Floor 2.", way["steps"])
        self.assertIn("Stairs 1", " ".join(route(two_floors(), "", "201-2")["steps"]))
        with self.assertRaisesRegex(NoWay, "without steps"):
            route(two_floors(lift=False), "", "201-2", step_free=True)

    def test_from_a_room_and_out_of_the_building(self) -> None:
        self.assertEqual(route(two_floors(), "102-1", "101-1")["steps"], ["Leave 102, turn right and go straight ahead for about 13 m.", "101 is on your right."])
        self.assertEqual(route(two_floors(), "101-1", "way-out")["steps"], ["Leave 101, turn right and go straight ahead for about 5 m.", "You are at the entrance."])
        self.assertEqual(route(two_floors(), "101-1", "101-1")["steps"], ["You are there."])

    def test_a_room_without_a_door_cannot_be_reached(self) -> None:
        layout = two_floors()
        layout["parts"][1]["doors"] = []
        with self.assertRaises(NoWay):
            route(layout, "", "101-1")

    def test_every_room_of_plans_made_at_random_is_reached_on_foot(self) -> None:
        dice = random.Random(4)
        for _ in range(25):
            text = f"{dice.randint(1, 5)} floors, {dice.randint(2, 9)} classrooms on each floor, {dice.randint(1, 3)} offices, 1 auditorium, {dice.randint(1, 4)} entrances, {dice.randint(1, 2)} lifts"
            layout = planned(text)[0]
            rooms = [p for p in layout["parts"] if p["kind"] in KINDS]
            self.assertTrue(entrances(layout))
            for goal in dice.sample(rooms, min(8, len(rooms))):
                start = dice.choice(["", dice.choice(rooms)["id"]])
                for free in (False, True):
                    way = route(layout, start, goal["id"], step_free=free)
                    self.assertTrue(way["steps"][-1].startswith(goal["code"]) or start == goal["id"], (text, way))
                    self.assertFalse(free and "Stairs" in " ".join(way["steps"]))
                    for line in way["lines"]:  # nobody walks through a wall or a room
                        walks = [p for p in layout["parts"] if p["floor"] == line["floor"] and p["kind"] in WALKS]
                        for (x, y), (a, b) in zip(line["points"], line["points"][1:], strict=False):
                            for t in (0, 0.25, 0.5, 0.75, 1):
                                u, v = x + (a - x) * t, y + (b - y) * t
                                self.assertTrue(any(p["x"] - 0.06 <= u <= p["x"] + p["w"] + 0.06 and p["y"] - 0.06 <= v <= p["y"] + p["d"] + 0.06 for p in walks), (text, goal["code"], u, v))


class TestForEverybody(CampusCase):
    def setUp(self) -> None:
        super().setUp()
        plans = f"/api/v1/building-plans/{COLLEGE}"
        plan = self.call("POST", plans, self.admin, {"text": "two floor block called East Wing with 4 classrooms on each floor, 1 lift"}).json()
        self.plan_id = plan["plan_id"]
        done = self.call("POST", f"{plans}/{self.plan_id}/publish", self.admin, {"version": 1})
        self.assertEqual(done.status_code, 200, done.text)
        self.building = done.json()["building_id"]
        self.rooms = {s["code"]: s for s in self.store.spaces.values() if s["building_id"] == self.building}

    def model(self, who: dict, status: int = 200, building: str = "") -> dict:
        res = self.call("GET", f"/api/v1/buildings/{building or self.building}/model", who, tenant_id=COLLEGE)
        self.assertEqual(res.status_code, status, res.text)
        return res.json()

    def way(self, who: dict, to: str, status: int = 200, **more) -> dict:
        res = self.call("GET", "/api/v1/way", who, tenant_id=COLLEGE, to=to, **more)
        self.assertEqual(res.status_code, status, res.text)
        return res.json()

    def test_everybody_of_the_institution_sees_the_published_building(self) -> None:
        for who in (self.admin, self.manager, self.teacher, self.student):
            model = self.model(who)["model"]
            self.assertEqual({p.get("space_id") for p in model["parts"] if p["kind"] in KINDS}, {s["space_id"] for s in self.rooms.values()})
            self.assertTrue(any(p["kind"] == "stairs" for p in model["parts"]))
            self.assertEqual([f["name"] for f in model["floors"]], ["Floor 1", "Floor 2"])
        self.assertIn(self.call("GET", f"/api/v1/buildings/{self.building}/model", {}, tenant_id=COLLEGE).status_code, (401, 403))
        self.assertIsNone(self.model(self.student, building="arts")["model"])
        self.model(self.student, 404, "no-such-building")

    def test_a_draft_is_not_shown_and_the_model_outlives_its_plan(self) -> None:
        plans = f"/api/v1/building-plans/{COLLEGE}/{self.plan_id}"
        before = self.model(self.student)
        room = next(p for p in before["model"]["parts"] if p["kind"] in KINDS)
        res = self.call("POST", f"{plans}/change", self.admin, {"version": 1, "does": [{"do": "remove", "id": room["id"]}]})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(self.model(self.student), before)
        self.assertEqual(self.call("DELETE", plans, self.admin).status_code, 200)
        self.assertEqual(self.model(self.student), before)

    def test_a_room_that_is_renamed_or_deleted_later(self) -> None:
        a, b = list(self.rooms.values())[:2]
        with self.persistence_change():
            self.store.spaces[a["space_id"]]["code"] = "NEW1"
            del self.store.spaces[b["space_id"]]
        parts = {p.get("space_id"): p for p in self.model(self.student)["model"]["parts"]}
        self.assertEqual(parts[a["space_id"]]["code"], "NEW1")
        self.assertNotIn(b["space_id"], parts)

    def persistence_change(self):
        import backend.main as main_mod
        return main_mod.persistence.change(self.store, COLLEGE)

    def test_the_way_to_a_room_from_a_door_and_from_another_building(self) -> None:
        up = next(s for s in self.rooms.values() if self.store.floors[s["floor_id"]]["level"] == 2)
        down = next(s for s in self.rooms.values() if self.store.floors[s["floor_id"]]["level"] == 1)
        way = self.way(self.student, up["space_id"])
        self.assertEqual([part["building_id"] for part in way["parts"]], [self.building])
        self.assertTrue(way["parts"][0]["steps"][-1].startswith(up["code"]))
        same = self.way(self.student, up["space_id"], start=down["space_id"], step_free="true")
        self.assertTrue(same["parts"][0]["steps"][0].startswith(f"Leave {down['code']}"))
        self.assertIn("Lift 1", " ".join(same["parts"][0]["steps"]))
        # From a building without a plan: only what is known, then the way inside this one.
        far = self.way(self.student, up["space_id"], start="A101")
        self.assertEqual([part["building_id"] for part in far["parts"]], ["arts", self.building])
        self.assertIn("Leave Arts Block", far["parts"][0]["steps"][0])
        self.assertEqual((far["outside"]["to"], far["outside"]["map_link"], way["outside"]), ("East Wing", None, None))
        back = self.way(self.student, "A101", start=up["space_id"])
        self.assertIn("You are at entrance 1.", " ".join(back["parts"][0]["steps"]))
        self.assertIn("A101 is in Arts Block, Floor 1.", back["parts"][-1]["steps"][-1])

    def test_with_two_map_positions_the_map_link_begins_where_somebody_is(self) -> None:
        with self.persistence_change():
            self.store.buildings["arts"].update(latitude=23.05, longitude=72.52)
            self.store.buildings[self.building].update(latitude=23.06, longitude=72.52)
        way = self.way(self.student, next(iter(self.rooms.values()))["space_id"], start="A101")
        self.assertIn("origin=23.05,72.52&destination=23.06,72.52", way["outside"]["map_link"])
        self.assertAlmostEqual(way["outside"]["metres"], 1112, delta=5)
        self.assertEqual(way["outside"]["minutes"], 18)

    def test_the_assistant_describes_the_way_on_the_plan(self) -> None:
        room = next(s for s in self.rooms.values() if self.store.floors[s["floor_id"]]["level"] == 2)
        said = self.post("/api/v1/copilot/chat", self.student, prompt=f"How do I get to {room['code']}?").json()["response"]
        self.assertIn("Go in at", said)
        self.assertIn("up to", said)

    def test_the_page_may_ask_the_phone_where_it_is_and_nobody_else_may(self) -> None:
        self.assertIn("geolocation=(self)", self.call("GET", "/health/live").headers["permissions-policy"])

    def test_nobody_else(self) -> None:
        other = self.login("STANDARD_USER", "horizon-univ")
        room = next(iter(self.rooms.values()))["space_id"]
        self.assertIn(self.call("GET", f"/api/v1/buildings/{self.building}/model", other, tenant_id=COLLEGE).status_code, (403, 404))
        self.assertIn(self.call("GET", "/api/v1/way", other, tenant_id=COLLEGE, to=room).status_code, (403, 404))
        self.assertIn(self.call("GET", "/api/v1/way", other, tenant_id="horizon-univ", to=room).status_code, (403, 404))


class TestDistance(unittest.TestCase):
    def test_metres_between_two_positions(self) -> None:
        self.assertAlmostEqual(way_inside.metres_between((23.05, 72.52), (23.06, 72.52)), 1112, delta=3)


if __name__ == "__main__":
    unittest.main()

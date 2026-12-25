"""Rooms read from a description or a plan: only what it says, in the building it names."""

from __future__ import annotations

import base64

from tests.campus_case import COLLEGE
from tests.test_buildings_and_rooms import BuildingCase

BLANK_PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="


class PlanCase(BuildingCase):
    def prompt(self, text: str, publish: bool = True):
        return self.post(f"/api/v1/spatial/{COLLEGE}/generate-from-prompt", self.admin, prompt=text, auto_publish=publish)

    def blueprint(self, content: str = "", name: str = "plan.svg", notes: str = "", publish: bool = True):
        data = content if name.endswith(".png") else base64.b64encode(content.encode()).decode()
        return self.post(f"/api/v1/spatial/{COLLEGE}/extract-blueprint", self.admin, filename=name, blueprint_notes=notes,
                         blueprint_base64=data, auto_publish=publish)

    def draft(self, res) -> dict:
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()["draft_layout"]

    def new_rooms(self) -> dict:
        """What was added, by building."""
        out: dict = {}
        for s in self.state()["spaces"]:
            if s["space_id"].startswith("sp-"):
                out.setdefault(s["building_name"], []).append(s["code"])
        return out


class TestNothingRead(PlanCase):
    def test_an_unreadable_plan_is_refused(self) -> None:
        for res in (self.blueprint(BLANK_PNG, "plan.png"), self.blueprint(name="campus.png"), self.blueprint("<svg><rect/></svg>"),
                    self.prompt("Hello there, how are you?")):
            self.refused(res, 400, "nothing could be read")
        self.assertEqual((self.new_rooms(), len(self.state()["buildings"])), ({}, 2))

    def test_rooms_without_a_building_are_refused(self) -> None:
        self.refused(self.prompt("Add 2 labs"), 400, "which building")
        self.refused(self.blueprint('{"rooms": [{"code": "X-1", "capacity": 20}]}', "sports-plan.json"), 400, "which building")

    def test_the_name_of_the_file_adds_nothing(self) -> None:
        draft = self.draft(self.blueprint("<svg><text>Building: Law Block</text><text>LB-1 Reading Room (20)</text></svg>", "sports-garden.svg"))
        self.assertEqual((draft["building"]["name"], draft["campus_areas"]), ("Law Block", []))


class TestTheNamedBuilding(PlanCase):
    def test_an_existing_building_gets_the_rooms_and_nothing_else(self) -> None:
        self.assertEqual(self.prompt("Add 2 labs to Arts Block").status_code, 200)
        self.assertEqual([(b, len(r)) for b, r in self.new_rooms().items()], [("Arts Block", 2)])
        data = self.state()
        self.assertEqual((len(data["buildings"]), len(data["floors"])), (2, 2))
        self.assertEqual([d for d in self.store.disciplines.values() if d["tenant_id"] == COLLEGE], [])

    def test_the_floor_can_be_named(self) -> None:
        self.prompt("Add 2 labs to Arts Block on floor 3")
        rooms = [s for s in self.state()["spaces"] if s["space_id"].startswith("sp-")]
        self.assertEqual({s["floor_name"] for s in rooms}, {"Floor 3"})

    def test_new_names(self) -> None:
        for text, name in (("Add 2 labs to Academic Block B", "Academic Block B"), ("Build Arts Block Annex with 2 classrooms", "Arts Block Annex"),
                           ("Create a 3-floor Law Block with 4 classrooms", "Law Block"), ("Law Block 3 floors, 2 classrooms", "Law Block"),
                           ("Make a building called Old Fort with 2 classrooms", "Old Fort")):
            self.assertEqual(self.draft(self.prompt(text, publish=False))["building"]["name"], name, text)

    def test_the_title_of_a_drawing_is_the_building(self) -> None:
        svg = "<svg><title>Arts Block</title><text>LAB-7: Print Lab (24)</text></svg>"
        self.assertEqual(self.blueprint(svg).status_code, 200)
        self.assertEqual(self.new_rooms(), {"Arts Block": ["LAB-7"]})

    def test_codes_with_and_without_a_dash(self) -> None:
        svg = "<svg><text>Law Block</text><text>L201: Moot Court (45)</text><text>LIB-1 Reading Room (20)</text></svg>"
        rooms = self.draft(self.blueprint(svg))["rooms"]
        self.assertEqual([(r["code"], r["capacity"], r["floor_number"]) for r in rooms], [("L201", 45, 2), ("LIB-1", 20, 1)])

    def test_a_building_without_rooms_and_an_area_without_a_building(self) -> None:
        self.assertEqual(self.draft(self.prompt("Create Law Block with 3 floors"))["rooms"], [])
        self.assertEqual(self.prompt("Add a botanical garden").status_code, 200)
        self.assertEqual([b["name"] for b in self.state()["buildings"]], ["Arts Block", "Science Block", "Law Block"])
        self.assertEqual(len([a for a in self.store.campus_areas.values() if a["tenant_id"] == COLLEGE]), 1)

    def test_seats_nobody_gave_are_pointed_out(self) -> None:
        draft = self.draft(self.prompt("Add 1 classroom and 1 lecture hall (150 seats) to Arts Block", publish=False))
        hall, classroom = (next(r for r in draft["rooms"] if r["type"] == kind) for kind in ("lecture_hall", "classroom"))
        self.assertEqual((hall["capacity"], hall["capacity_assumed"], classroom["capacity_assumed"]), (150, False, True))
        self.assertIn(classroom["code"], " ".join(draft["notes"]))
        self.assertNotIn(hall["code"], " ".join(draft["notes"]))


class TestCodes(PlanCase):
    def test_made_up_codes_avoid_the_ones_in_use(self) -> None:
        self.prompt("Add 2 labs to Arts Block")
        self.prompt("Add 2 labs to Science Block")
        codes = [s["code"] for s in self.state()["spaces"]]
        self.assertEqual((len(codes), len(set(codes))), (9, 9))

    def test_the_same_request_twice_adds_nothing(self) -> None:
        for _ in range(2):
            self.prompt("Add 2 labs to Arts Block")
            self.prompt("Add 2 labs to Science Block")
        self.assertEqual({b: len(r) for b, r in self.new_rooms().items()}, {"Arts Block": 2, "Science Block": 2})

    def test_a_code_from_the_plan_that_is_taken_is_refused_and_nothing_changes(self) -> None:
        def plan(*rooms: dict) -> dict:
            return {"building": {"name": "Law Block"}, "rooms": list(rooms)}

        for layout, status, word in (
            (plan({"code": "L-1", "capacity": 20}, {"code": "S101", "capacity": 20}), 409, "S101"),
            (plan({"code": "L-1", "capacity": 20}, {"code": "l-1", "capacity": 20}), 400, "L-1"),
            (plan({"code": "L-1", "capacity": 0}), 400, "L-1"),
            (plan({"code": "L-1", "capacity": 20, "floor_number": 500}), 400, "floor"),
            ({"rooms": [{"code": "L-1", "capacity": 20}]}, 400, "which building"),
        ):
            self.refused(self.post(f"/api/v1/spatial/{COLLEGE}/publish", self.admin, layout=layout), status, word)
        self.assertEqual((self.new_rooms(), len(self.state()["buildings"])), ({}, 2))

    def test_rooms_with_the_same_name_stay_separate(self) -> None:
        layout = {"building": {"name": "Law Block"}, "rooms": [{"code": f"L-{n}", "name": "Classroom", "capacity": 20} for n in range(3)]}
        for _ in range(2):
            self.post(f"/api/v1/spatial/{COLLEGE}/publish", self.admin, layout=layout)
        self.assertEqual(self.new_rooms(), {"Law Block": ["L-0", "L-1", "L-2"]})

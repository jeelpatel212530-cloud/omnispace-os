"""Buildings and rooms: nothing invented, everything can be corrected, and one way to say where a room is."""

from __future__ import annotations

import json
from unittest.mock import patch

import backend.main as main_mod
from backend.connectors import QRPlaqueRenderer
from tests.campus_case import COLLEGE, CampusCase


class BuildingCase(CampusCase):
    def add(self, name: str = "Library", who: dict | None = None, **extra):
        return self.post(f"/api/v1/campus/{COLLEGE}/buildings", who or self.admin, name=name, **extra)

    def added(self, name: str = "Library", **extra) -> str:
        res = self.add(name, **extra)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()["building"]["building_id"]

    def unit(self, code: str, building: str = "arts", **extra):
        return self.post(f"/api/v1/spatial/{COLLEGE}/units", self.admin, **{"building_id": building, "code": code, "name": code, **extra})

    def edit(self, kind: str, item: str, who: dict | None = None, **changes):
        path = f"/api/v1/campus/{COLLEGE}/buildings/{item}" if kind == "building" else f"/api/v1/spatial/{COLLEGE}/units/{item}"
        return self.call("PATCH", path, who or self.admin, {"tenant_id": COLLEGE, **changes})

    def delete(self, kind: str, item: str, who: dict | None = None):
        path = f"/api/v1/campus/{COLLEGE}/buildings/{item}" if kind == "building" else f"/api/v1/spatial/{COLLEGE}/units/{item}"
        return self.call("DELETE", path, who or self.admin, tenant_id=COLLEGE)

    def building(self, building_id: str) -> dict:
        return next(b for b in self.state()["buildings"] if b["building_id"] == building_id)

    def directions(self, room: str) -> dict:
        res = self.call("GET", f"/api/v1/spaces/{room}/navigation", self.student, tenant_id=COLLEGE)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()


class TestNewInstitution(CampusCase):
    def test_it_starts_empty(self) -> None:
        owner = self.login("MASTER_OWNER", email="owner@example.com")
        made = self.call("POST", "/api/v1/orgs/provision", owner, {
            "name": "Hill College", "deployment_tier": "SAAS", "preferred_cloud": "AWS", "admin_email": "head@hill.example"}).json()
        tid = made["organization"]["tenant_id"]
        for table in (self.store.buildings, self.store.floors, self.store.zones, self.store.spaces):
            self.assertEqual([r for r in table.values() if r["tenant_id"] == tid], [])
        self.assertFalse({"starter_building_id", "starter_space_id"} & set(made))
        self.assertEqual((made["storage_connection"]["status"], made["storage_connection"]["bucket_or_container"]), ("UNVERIFIED", ""))
        head = self.login("CENTRAL_ADMIN", tid, "head@hill.example")
        self.assertEqual(self.call("GET", "/api/v1/state", head, tenant_id=tid).json()["spaces"], [])
        workspace = json.dumps(main_mod.org_workspace_engine._load_ws(tid))
        for invented in ("Handbook", "Audit"):
            self.assertNotIn(invented, workspace)
        scene = self.call("GET", f"/api/v1/spatial/{tid}/scene-3d", head)
        self.assertEqual((scene.status_code, scene.json()["buildings_3d"]), (200, []))


class TestBuildings(BuildingCase):
    def test_what_nobody_entered_is_unknown(self) -> None:
        building = self.building(self.added())
        for unknown in ("latitude", "longitude", "address", "entrance_landmark", "accessibility_notes"):
            self.assertIsNone(building[unknown], unknown)
        nav = self.call("GET", f"/api/v1/buildings/{building['building_id']}/wayfinding", self.student, tenant_id=COLLEGE).json()
        self.assertIsNone(nav["navigation_links"])
        self.assertIsNone(self.directions("A101")["navigation_links"])

    def test_details_invented_by_the_older_version_are_unknown_too(self) -> None:
        self.store.buildings["arts"].update(
            latitude=23.0365, longitude=72.5462, entrance_landmark="Arts Block Main Entrance", address="Arts Block, Campus",
            accessibility_notes="Step-free entrance & main elevator", corridor_layout="Central Corridor")
        self.assertEqual({self.building("arts")[k] for k in ("latitude", "longitude", "entrance_landmark", "address", "accessibility_notes")}, {None})
        self.assertEqual(self.building("arts")["name"], "Arts Block")

    def test_editing(self) -> None:
        res = self.edit("building", "arts", name="Humanities", address="Gate 2", latitude=28.61, longitude=77.2, accessibility_notes="Ramp at the back", department="History")
        self.assertEqual(res.status_code, 200, res.text)
        building = self.building("arts")
        self.assertEqual((building["name"], building["address"], building["latitude"], building["accessibility_notes"], building["department"]), ("Humanities", "Gate 2", 28.61, "Ramp at the back", "History"))
        self.assertIn("28.61,77.2", self.directions("A101")["navigation_links"]["google_maps_walking"])
        self.assertIsNone(self.edit("building", "arts", address=None).json()["address"])
        self.assertEqual(self.building("arts")["latitude"], 28.61)

    def test_refusals(self) -> None:
        self.refused(self.add("arts block"), 409, "Arts Block")
        self.refused(self.edit("building", "sci", name="Arts Block"), 409, "Arts Block")
        self.assertEqual(self.edit("building", "sci", name="Science block").status_code, 200)
        self.refused(self.edit("building", "sci", name=" "), 400, "name")
        self.refused(self.edit("building", "sci", latitude=200, longitude=10), 400, "latitude")
        self.refused(self.edit("building", "sci", latitude=20), 400, "both")
        self.refused(self.add("Tower", floors_count=0), 400, "floors")
        for who in (self.teacher, self.student):
            self.assertEqual(self.edit("building", "arts", who, name="X").status_code, 403)
            self.assertEqual(self.delete("building", "arts", who).status_code, 403)

    def test_deleting(self) -> None:
        self.refused(self.delete("building", "arts"), 409, "3 rooms")
        library = self.added(floors_count=3)
        self.assertEqual(self.delete("building", library).status_code, 200)
        self.assertEqual([f for f in self.store.floors.values() if f["building_id"] == library], [])
        self.assertEqual(self.delete("building", library).status_code, 404)
        self.added()


class TestRooms(BuildingCase):
    def test_the_ground_floor_is_a_floor_of_its_own(self) -> None:
        made = self.unit("G01", floor_number=0)
        self.assertEqual(made.status_code, 200)
        self.assertEqual(self.edit("room", "A102", floor_number=0).status_code, 200)
        self.assertEqual([self.room(code)["floor_name"] for code in ("G01", "A102", "A101")], ["Ground floor", "Ground floor", "Floor 1"])
        self.assertEqual(self.directions(made.json()["space_id"])["step_by_step"].partition(".")[0], "G01 is in Arts Block, Ground floor")
        scene = self.call("GET", f"/api/v1/spatial/{COLLEGE}/scene-3d", self.admin).json()
        arts = next(b for b in scene["buildings_3d"] if b["building_id"] == "arts")
        self.assertEqual((scene["available_floors"], [f["floor_number"] for f in arts["floors_architecture"]]), ([0, 1], [0, 1]))  # and it is the lowest
        self.assertLess(arts["floors_architecture"][0]["slab_box"]["y"], arts["floors_architecture"][1]["slab_box"]["y"])
        answer = self.post("/api/v1/copilot/chat", self.teacher, prompt="which rooms are free on the ground floor?").json()["response"]
        self.assertEqual(("G01" in answer, "A101" in answer), (True, False), answer)
        answer = self.post("/api/v1/copilot/chat", self.teacher, prompt="which rooms are free on the first floor?").json()["response"]
        self.assertEqual(("G01" in answer, "A101" in answer), (False, True), answer)

    def test_editing(self) -> None:
        self.add_class("A101", 60, 120)
        res = self.edit("room", "A101", code="H-1", name="Hall", capacity=90, space_type="seminar_hall", building_id="sci", floor_number=2)
        self.assertEqual(res.status_code, 200, res.text)
        room = self.room("H-1")
        self.assertEqual((room["space_id"], room["name"], room["capacity"], room["type"], room["building_name"], room["floor_name"]),
                         ("A101", "Hall", 90, "seminar_hall", "Science Block", "Floor 2"))
        self.assertIsNotNone(room["next"])

    def test_a_printed_door_code_still_works_after_renaming(self) -> None:
        link, _ = main_mod.qr_plaque_renderer.build_checkin_url(COLLEGE, "A101", "http://x")
        self.edit("room", "A101", code="H-1")
        res = self.post("/api/v1/connectors/qr-scan", self.student, qr_payload=link)
        self.assertEqual((res.status_code, res.json().get("room")), (200, "H-1"))

    def test_behind_the_entrance_of_a_host_the_codes_open_the_encrypted_address(self) -> None:
        """Render and Caddy take https and pass it on as http; only a header says so."""
        def got(path: str, **header: str) -> str:
            res = self.client.get(f"/api/v1/connectors/{path}?tenant_id={COLLEGE}", headers={**self.admin, "host": "rooms.example.edu", **header})
            self.assertEqual(res.status_code, 200, res.text)
            return res.text

        seen: list[str] = []
        real = QRPlaqueRenderer.build_checkin_url
        with patch.object(QRPlaqueRenderer, "build_checkin_url", autospec=True, side_effect=lambda *a: seen.append(real(*a)[0]) or real(*a)):
            for proto in ("https", "https,http"):
                got("qr-plaque/A101.svg", **{"x-forwarded-proto": proto})
                self.client.get(f"/api/v1/connectors/qr-plaque/A101.png?tenant_id={COLLEGE}", headers={**self.admin, "host": "rooms.example.edu", "x-forwarded-proto": proto})
                got("qr-plaques/sheet.html", **{"x-forwarded-proto": proto})
            self.assertTrue(len(seen) > 5 and all(link.startswith("https://rooms.example.edu/?qr_room=") for link in seen), seen[:3])
            seen.clear()
            got("qr-plaque/A101.svg")
            self.assertTrue(seen[0].startswith("http://rooms.example.edu/"))  # inside a campus without a certificate
        script = got("wifi-snmp/collector-script", **{"x-forwarded-proto": "https"})
        self.assertIn('OMNISPACE_ENDPOINT = "https://rooms.example.edu/api', script)  # it sends a key

    def test_codes_are_unique_and_capacity_is_real(self) -> None:
        self.refused(self.unit("a101", "sci"), 409, "A101", "Arts Block")
        self.refused(self.edit("room", "A102", code="A101"), 409, "A101")
        self.assertEqual(self.edit("room", "A102", code="a102").status_code, 200)
        for seats in (0, -5, 5001):
            self.refused(self.unit("NEW-1", capacity=seats), 400, "5000")
            self.refused(self.edit("room", "A101", capacity=seats), 400, "5000")
        self.refused(self.unit("  "), 400, "code")
        for floor in (-1, 61):
            self.refused(self.edit("room", "A101", floor_number=floor), 400, "floor")
        self.refused(self.post("/api/v1/grid-builder/spaces", self.manager, code="A101", name="Again"), 409, "A101")
        self.assertEqual(self.edit("room", "A101", self.teacher, name="X").status_code, 403)

    def test_deleting(self) -> None:
        event = self.add_class("A101", 60, 120)
        self.refused(self.delete("room", "A101"), 409, "class")
        self.store.schedules[event]["status"] = "CANCELLED"
        ticket = self.post("/api/v1/work-orders", self.manager, space_id="A101", description="Leak").json()["ticket_id"]
        self.refused(self.delete("room", "A101"), 409, "repair")
        self.call("POST", f"/api/v1/work-orders/{ticket}/resolve", self.manager, tenant_id=COLLEGE)
        self.add_class("A101", -120, -60)
        self.assertEqual(self.delete("room", "A101").status_code, 200)
        self.assertNotIn("A101", [s["code"] for s in self.state()["spaces"]])
        self.assertNotIn("A101", self.store.space_live_state)
        self.assertEqual(self.call("POST", "/api/v1/assets/runtime-tick", self.manager, tenant_id=COLLEGE).status_code, 200)
        self.assertEqual(self.call("GET", "/api/v1/connectors/calendar/export.ics", self.admin, tenant_id=COLLEGE).status_code, 200)

    def test_a_room_moved_out_of_a_closed_wing_is_open(self) -> None:
        self.post("/api/v1/hierarchy/zones/arts-wing/status", self.manager, status="MAINTENANCE_CLOSED")
        self.edit("room", "A101", building_id="sci")
        self.assertEqual((self.room("A101")["live_state"], self.room("A102")["live_state"]), ("AVAILABLE", "MAINTENANCE_ACTIVE"))
        self.edit("room", "S101", building_id="arts")
        self.assertEqual(self.room("S101")["live_state"], "MAINTENANCE_ACTIVE")

    def test_the_grid_builder_needs_a_building(self) -> None:
        for table in (self.store.spaces, self.store.buildings):
            for key in [k for k, v in table.items() if v["tenant_id"] == COLLEGE]:
                del table[key]
        self.refused(self.post("/api/v1/grid-builder/spaces", self.manager, code="N-1", name="N"), 400, "building")


class TestWhereARoomIs(BuildingCase):
    def test_without_positions_only_building_and_floor(self) -> None:
        self.unit("A201", floor_number=2)
        self.unit("A202", floor_number=2)
        nav = self.directions(next(s["space_id"] for s in self.state()["spaces"] if s["code"] == "A202"))
        self.assertEqual((nav["corridor_side"], nav["door_order"]), (None, None))
        self.assertEqual(nav["step_by_step"], "A202 is in Arts Block, Floor 2.")

    def test_with_a_drawn_plan_side_and_order_are_per_floor_and_the_same_everywhere(self) -> None:
        def room(code: str, x: int, y: int, floor: int = 1) -> dict:
            return {"code": code, "name": code, "capacity": 30, "floor_number": floor, "rect": {"x": x, "y": y, "w": 100, "h": 100}}

        plan = {"building": {"name": "New Wing", "floors_count": 2}, "rooms": [
            room("N-1", 20, 20), room("N-2", 200, 20), room("N-3", 20, 300), room("N-4", 20, 20, 2), room("N-5", 200, 300, 2)]}
        res = self.post(f"/api/v1/spatial/{COLLEGE}/publish", self.admin, layout=plan)
        self.assertEqual(res.status_code, 200, res.text)
        building_id = res.json()["building"]["building_id"]
        listed = self.call("GET", f"/api/v1/buildings/{building_id}/wayfinding", self.student, tenant_id=COLLEGE).json()["corridor_rooms"]
        self.assertEqual([(r["code"], r["corridor_side"], r["door_order"]) for r in listed],
                         [("N-1", "LEFT", 1), ("N-2", "LEFT", 2), ("N-3", "RIGHT", 1), ("N-4", "LEFT", 1), ("N-5", "RIGHT", 1)])
        for r in listed:
            nav = self.directions(r["space_id"])
            self.assertEqual((nav["corridor_side"], nav["door_order"], nav["step_by_step"]), (r["corridor_side"], r["door_order"], r["step_by_step"]))
            self.assertNotRegex(nav["step_by_step"], r"\d+ ?m\b")
        self.assertEqual(listed[1]["step_by_step"], "N-2 is in New Wing, Floor 1. It is door 2 on the left of the corridor.")
        self.unit("N-9", building_id)
        first = self.directions(listed[0]["space_id"])
        self.assertIsNone(first["door_order"])

    def test_a_known_entrance_is_named(self) -> None:
        self.edit("building", "arts", entrance_landmark="Clock tower")
        self.assertEqual(self.directions("A101")["step_by_step"], "A101 is in Arts Block, Floor 1. Entrance: Clock tower.")


def overlap(a: dict, b: dict) -> bool:
    """Whether two boxes, given by their middle and size, share floor space."""
    return (abs(a["x"] - b["x"]) < (a["w"] + b["w"]) / 2 - 0.01) and (abs(a["z"] - b["z"]) < (a["d"] + b["d"]) / 2 - 0.01)


class TestModel(BuildingCase):
    def scene(self) -> list:
        res = self.call("GET", f"/api/v1/spatial/{COLLEGE}/scene-3d", self.student)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()["buildings_3d"]

    def test_rooms_added_one_by_one_never_overlap(self) -> None:
        for n in range(24):
            self.assertEqual(self.unit(f"R{n}", floor_number=1 + n % 2, wing="SOUTH" if n % 3 else "NORTH").status_code, 200)
        for building in self.scene():
            for floor in building["floors_architecture"]:
                rooms, slab = floor["rooms"], floor["slab_box"]
                for i, room in enumerate(rooms):
                    box = room["box"]
                    self.assertGreaterEqual(box["w"], 1.5, room["code"])
                    self.assertLessEqual(abs(box["x"] - slab["x"]) + box["w"] / 2, slab["w"] / 2 + 0.01, room["code"])
                    self.assertFalse(overlap(box, floor["corridor_box"]), room["code"])
                    for other in rooms[i + 1:]:
                        self.assertFalse(overlap(box, other["box"]), f"{room['code']} and {other['code']}")
        self.assertEqual(sum(len(b["rooms"]) for b in self.scene()), 24 + 5)

    def test_buildings_stand_apart(self) -> None:
        for n in range(20):
            self.unit(f"R{n}")
        for n in range(5):
            self.added(f"Tower {n}")
        places = [{**b["origin"], **b["footprint"]} for b in self.scene()]
        for i, place in enumerate(places):
            for other in places[i + 1:]:
                self.assertFalse(overlap(place, other))

    def test_only_what_exists_is_shown(self) -> None:
        self.added("Library", floors_count=2)
        for building in self.scene():
            self.assertEqual((building["structural_risers"], building["washrooms_count"]), ([], 0))
            for floor in building["floors_architecture"]:
                self.assertEqual((floor["washrooms"], floor["vertical_core"], floor["utilities_and_storages"]), ([], [], []))
        library = next(b for b in self.scene() if b["name"] == "Library")
        self.assertEqual((library["rooms"], library["floor_count"]), ([], 2))

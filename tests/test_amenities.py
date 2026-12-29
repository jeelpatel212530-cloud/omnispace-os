"""Other places of a campus: a playground, parking, a sports complex, hostels, a cafe, a pool ... They are found, opened, booked and repaired like buildings."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from zoneinfo import ZoneInfo

from backend.amenities import KINDS, hours_in_words, is_open, opens_next
from backend.deps import supervisor
from tests.campus_case import COLLEGE, CampusCase

MONDAY = datetime(2026, 11, 30, tzinfo=timezone(timedelta(hours=5, minutes=30)))


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return MONDAY + timedelta(days=day, hours=hour, minutes=minute)


class PlaceCase(CampusCase):
    def add(self, name: str, kind: str, who: dict | None = None, **more):
        return self.post(f"/api/v1/campus/{COLLEGE}/buildings", who or self.admin, name=name, kind=kind, **more)

    def added(self, name: str, kind: str, **more) -> dict:
        res = self.add(name, kind, **more)
        self.assertEqual(res.status_code, 200, res.text)
        return next(b for b in self.state()["buildings"] if b["building_id"] == res.json()["building"]["building_id"])

    def change(self, place: dict, who: dict | None = None, **changes):
        return self.call("PATCH", f"/api/v1/campus/{COLLEGE}/buildings/{place['building_id']}", who or self.admin, {"tenant_id": COLLEGE, **changes})

    def rooms_of(self, place: dict) -> list:
        return [s for s in self.state()["spaces"] if s["building_id"] == place["building_id"]]

    def ask(self, words: str, who: dict | None = None) -> str:
        res = self.post("/api/v1/copilot/chat", who or self.student, prompt=words)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()["response"]


class TestKinds(PlaceCase):
    def test_every_place_that_was_asked_for_can_be_added(self) -> None:
        asked = ("playground", "parking", "sports_complex", "hostel", "cafe", "swimming_pool", "canteen")
        for kind in (*asked, *(set(KINDS) - set(asked) - {"building", "other"})):
            with self.subTest(kind=kind):
                place = self.added(f"North {KINDS[kind].title}", kind)
                self.assertEqual((place["kind"], place["kind_name"]), (kind, None))

    def test_a_place_that_is_not_in_the_list_gets_its_own_word(self) -> None:
        self.refused(self.add("Hill", "other"), 400, "what kind of place")
        self.assertEqual(self.added("Hill", "other", kind_name="Observatory")["kind_name"], "Observatory")
        self.refused(self.add("Hill 2", "volcano"), 400, "kind of place")

    def test_a_building_stays_a_building(self) -> None:
        self.assertEqual({b["kind"] for b in self.state()["buildings"]}, {"building"})
        res = self.post(f"/api/v1/campus/{COLLEGE}/buildings", self.admin, name="Law Block")
        self.assertEqual((res.json()["building"]["kind"], len(res.json()["floors"])), ("building", 2))

    def test_a_place_outside_has_the_ground_and_no_floors(self) -> None:
        floors = {f["building_id"]: [] for f in self.store.floors.values()}
        ground, hostel = self.added("Play Meadow", "playground"), self.added("Ganga Hostel", "hostel", floors_count=3)
        for f in self.store.floors.values():
            floors.setdefault(f["building_id"], []).append(f["level"])
        self.assertEqual((floors[ground["building_id"]], floors[hostel["building_id"]]), ([0], [1, 2, 3]))

    def test_only_who_may_change_the_campus_adds_places(self) -> None:
        for who in (self.teacher, self.student, self.manager):
            self.assertEqual(self.add("Pool", "swimming_pool", who).status_code, 403)
        place = self.added("Pool", "swimming_pool")
        for who in (self.teacher, self.student, self.manager):
            self.assertEqual(self.change(place, who, holds=3).status_code, 403)


    def test_the_form_gets_the_list(self) -> None:
        kinds = self.call("GET", f"/api/v1/campus/{COLLEGE}/place-kinds", self.admin).json()
        self.assertEqual({k["kind"] for k in kinds}, set(KINDS) - {"building"})
        self.assertEqual(next(k for k in kinds if k["kind"] == "parking")["holds"], "parking places")
        self.assertTrue(self.added("Pool", "swimming_pool")["place"]["outdoor"])


class TestDetails(PlaceCase):
    def test_how_many_it_holds_and_when_it_is_open(self) -> None:
        cafe = self.added("Corner Cafe", "cafe", holds=60, opens="08:30", closes="20:00", open_days=[0, 1, 2, 3, 4])
        self.assertEqual((cafe["holds"], cafe["opens"], cafe["closes"], cafe["open_days"]), (60, "08:30", "20:00", [0, 1, 2, 3, 4]))
        self.assertEqual(self.change(cafe, opens=None, closes=None, open_days=None).json()["opens"], None)

    def test_what_cannot_be_is_refused(self) -> None:
        for wrong, words in (({"holds": 0}, "between 1 and"), ({"opens": "08:30"}, "both"), ({"opens": "25:00", "closes": "26:00"}, "like 08:30"),
                             ({"opens": "08:00", "closes": "20:00", "open_days": [7]}, "days"), ({"opens": "08:00", "closes": "20:00", "open_days": []}, "days"),
                             ({"open_days": [1]}, "times"), ({"units": 61}, "between 0 and")):
            with self.subTest(wrong=wrong):
                self.refused(self.add("Cafe", "cafe", **wrong), 400, words)
        self.assertEqual(self.added("Cafe", "cafe")["holds"], None)

    def test_open_now(self) -> None:
        day = {"opens": "08:30", "closes": "20:00", "open_days": [0, 1, 2, 3, 4]}
        self.assertEqual([is_open(day, at(*t)) for t in ((0, 8, 29), (0, 8, 30), (0, 19, 59), (0, 20), (5, 12))], [False, True, True, False, False])
        night = {"opens": "18:00", "closes": "02:00", "open_days": [4]}  # Friday evening until Saturday 2 am
        self.assertEqual([is_open(night, at(*t)) for t in ((4, 1), (4, 23), (5, 1), (5, 2), (5, 23))], [False, True, True, False, False])
        self.assertTrue(is_open({"opens": "00:00", "closes": "00:00", "open_days": None}, at(3, 3)))
        self.assertIsNone(is_open({"opens": None, "closes": None, "open_days": None}, at(3, 3)))

    def test_on_the_nights_when_the_clocks_change(self) -> None:
        """Codex, second round. In Berlin, 02:30 does not exist on 29 March 2026 and comes twice on 25 October."""
        berlin, night = ZoneInfo("Europe/Berlin"), {"opens": "02:30", "closes": "05:00"}
        spring = opens_next(night, datetime(2026, 3, 29, 1, 0, tzinfo=berlin))
        self.assertEqual(f"{spring:%d %H:%M}", "29 03:30")  # as the clocks on the wall show it then
        self.assertEqual((is_open(night, datetime(2026, 3, 29, 3, 15, tzinfo=berlin)), is_open(night, datetime(2026, 3, 29, 3, 45, tzinfo=berlin))), (False, True))
        first, second = (datetime(2026, 10, 25, 2, 45, tzinfo=berlin, fold=n) for n in (0, 1))
        self.assertEqual((is_open(night, first), is_open(night, second), is_open(night, datetime(2026, 10, 25, 2, 15, tzinfo=berlin, fold=1))), (True, True, True))
        late = {"opens": "18:00", "closes": "02:30"}  # over the night: until the first 02:30
        self.assertEqual((is_open(late, first), is_open(late, second)), (False, False))

    def test_hours_in_words(self) -> None:
        for days, words in ((None, "every day"), ([0, 1, 2, 3, 4], "Monday to Friday"), ([5, 6], "Saturday and Sunday"), ([0, 2, 4], "Monday, Wednesday and Friday")):
            self.assertEqual(hours_in_words({"opens": "08:30", "closes": "20:00", "open_days": days}), f"{words}, 08:30 to 20:00")
        self.assertEqual(hours_in_words({"opens": "00:00", "closes": "00:00", "open_days": None}), "every day, day and night")
        self.assertEqual(hours_in_words({"opens": None, "closes": None, "open_days": None}), "")

    def test_maps_lead_to_it_and_everybody_sees_it(self) -> None:
        pool = self.added("Lake Pool", "swimming_pool", latitude=23.05, longitude=72.55, opens="06:00", closes="21:00")
        res = self.call("GET", f"/api/v1/buildings/{pool['building_id']}/wayfinding", self.student, tenant_id=COLLEGE).json()
        self.assertIn("23.05,72.55", res["navigation_links"]["google_maps_walking"])
        self.assertEqual((res["place"]["title"], res["place"]["hours"]), ("Swimming pool", "every day, 06:00 to 21:00"))
        self.assertIn(res["place"]["open_now"], (True, False))


class TestWhatIsInIt(PlaceCase):
    def test_courts_are_added_with_the_place_and_can_be_booked(self) -> None:
        sports = self.added("Tagore Sports Complex", "sports_complex", units=3)
        rooms = self.rooms_of(sports)
        self.assertEqual([(r["name"], r["type"]) for r in rooms], [(f"Court {n}", "sports_court") for n in (1, 2, 3)])
        self.assertEqual(len({r["code"] for r in rooms}), 3)
        day = self.days_from_now(2)
        res = self.post("/api/v1/scheduler/book", self.teacher, title="Badminton", course_code="", min_capacity=4, preferred_space_id=rooms[0]["space_id"],
                        start_time=self.at(day).isoformat(), end_time=self.at(day + 60).isoformat())
        self.assertEqual(res.status_code, 200, res.text)
        again = self.post("/api/v1/scheduler/book", self.teacher, title="Tennis", course_code="", min_capacity=4, preferred_space_id=rooms[0]["space_id"],
                          start_time=self.at(day).isoformat(), end_time=self.at(day + 60).isoformat())
        self.refused(again, 400, "is taken by Badminton")

    def test_no_class_is_ever_put_on_a_court_or_into_a_hostel_room(self) -> None:
        self.added("Sports", "sports_complex", units=2, holds=500)
        self.added("Ganga Hostel", "hostel", units=5)
        free = self.call("GET", "/api/v1/scheduler/free-rooms", self.teacher, tenant_id=COLLEGE).json()
        names = {r["code"] for r in (free["rooms"] if isinstance(free, dict) else free)}
        self.assertEqual(names, {"A101", "A102", "A103", "S101", "S102"})

    def test_a_hostel_room_is_home_and_is_not_booked(self) -> None:
        hostel = self.added("Ganga Hostel", "hostel", units=2)
        room = self.rooms_of(hostel)[0]
        self.assertTrue(room["bms_exclusion_zone"])  # air and power are never switched off there
        day = self.days_from_now(2)
        res = self.post("/api/v1/scheduler/book", self.teacher, title="Party", course_code="", min_capacity=1, preferred_space_id=room["space_id"],
                        start_time=self.at(day).isoformat(), end_time=self.at(day + 60).isoformat())
        self.refused(res, 400, "somebody lives there")

    def test_a_court_has_the_repairs_of_a_room(self) -> None:
        court = self.rooms_of(self.added("Sports", "sports_complex", units=1))[0]
        res = self.post("/api/v1/work-orders", self.manager, space_id=court["space_id"], description="The net is torn", priority="LOW")
        self.assertEqual(res.status_code, 200, res.text)

    def test_the_first_place_of_an_institution_that_has_no_rooms(self) -> None:
        for code in [s["code"] for s in self.store.spaces.values() if s["tenant_id"] == COLLEGE]:
            self.assertEqual(self.call("DELETE", f"/api/v1/spatial/{COLLEGE}/units/{code}", self.admin, tenant_id=COLLEGE).status_code, 200)
        self.assertEqual([r["code"] for r in self.rooms_of(self.added("Sports Complex", "sports_complex", units=2))], ["SC-1", "SC-2"])
        self.assertEqual(self.post(f"/api/v1/campus/{COLLEGE}/buildings", self.admin, name="Law Block").status_code, 200)

    def test_places_with_the_same_first_letters_get_different_codes(self) -> None:
        codes = [r["code"] for n in ("Sports Complex", "South Court", "Sea Club") for r in self.rooms_of(self.added(n, "sports_complex", units=2))]
        self.assertEqual(len(set(codes)), 6)


class TestThePlaceInThePicture(PlaceCase):
    def test_a_place_outside_is_ground_and_not_a_house(self) -> None:
        self.added("Play Meadow", "playground", holds=200)
        self.added("Ganga Hostel", "hostel")
        scene = self.call("GET", f"/api/v1/spatial/{COLLEGE}/scene-3d", self.student).json()
        self.assertEqual([b["name"] for b in scene["buildings_3d"]], ["Arts Block", "Science Block", "Ganga Hostel"])
        self.assertEqual([(a["name"], a["area_type"], a["capacity"]) for a in scene["campus_areas_3d"]], [("Play Meadow", "playground", 200)])

    def test_two_places_do_not_stand_on_each_other(self) -> None:
        for n in range(9):
            self.added(f"Field {n}", "playground")
        boxes = [a["coords_3d"] for a in self.call("GET", f"/api/v1/spatial/{COLLEGE}/scene-3d", self.student).json()["campus_areas_3d"]]
        for i, a in enumerate(boxes):
            for b in boxes[i + 1:]:
                self.assertTrue(abs(a["x"] - b["x"]) >= (a["w"] + b["w"]) / 2 or abs(a["z"] - b["z"]) >= (a["d"] + b["d"]) / 2)


class TestAnAreaOfBefore(PlaceCase):
    def test_it_becomes_a_place_and_is_there_once(self) -> None:
        area = self.post(f"/api/v1/campus/{COLLEGE}/areas", self.admin, name="Rose Garden", area_type="garden", capacity=80).json()
        self.assertEqual(self.add("Rose Garden", "garden", holds=80, from_area=area["area_id"]).status_code, 200)
        scene = self.call("GET", f"/api/v1/spatial/{COLLEGE}/scene-3d", self.student).json()
        self.assertEqual([a["name"] for a in scene["campus_areas_3d"]], ["Rose Garden"])
        self.assertEqual(self.add("Other", "garden", from_area=area["area_id"]).status_code, 404)


class TestAsking(PlaceCase):
    def setUp(self) -> None:
        super().setUp()
        self.added("Lake Pool", "swimming_pool", opens="06:00", closes="21:00", entrance_landmark="Behind the library", latitude=23.05, longitude=72.55)
        self.added("Corner Cafe", "cafe", opens="08:00", closes="18:00", open_days=[0, 1, 2, 3, 4])
        self.added("Tagore Sports", "sports_complex", units=2)
        self.added("Visitor Parking", "parking", holds=120)

    def ask_at(self, words: str, moment: datetime) -> str:
        with patch("backend.assistant.utc_now", return_value=moment.astimezone(timezone.utc)):
            return self.ask(words)

    def test_where_it_is(self) -> None:
        answer = self.ask("Where is the swimming pool?")
        self.assertIn("Lake Pool", answer)
        self.assertIn("Behind the library", answer)

    def test_is_it_open(self) -> None:
        self.assertIn("Yes", self.ask_at("Is the cafe open now?", at(1, 12)))
        self.assertIn("No", self.ask_at("Is the cafe open now?", at(5, 12)))
        self.assertIn("08:00 to 18:00", self.ask_at("When does the cafe open?", at(5, 12)))
        self.assertIn("nobody has entered", self.ask("Is the sports complex open?").lower())

    def test_what_there_is(self) -> None:
        answer = self.ask("Which amenities do we have?")
        for name in ("Lake Pool", "Corner Cafe", "Tagore Sports", "Visitor Parking"):
            self.assertIn(name, answer)
        self.assertIn("Corner Cafe", self.ask("Where can I eat?"))
        self.assertIn("120", self.ask("How many parking places are there?"))

    def test_what_is_not_there_is_said(self) -> None:
        self.assertIn("no hostel", self.ask("Where is the hostel?").lower())
        self.added("Quiet Room", "prayer_room")  # Gemini, 29 December: "Where is the temple?" named a prayer room as if it were one
        self.assertIn("no temple", self.ask("Where is the temple?").lower())
        self.assertIn("Quiet Room is a prayer room", self.ask("Where is the temple?"))
        self.assertNotIn("no prayer room", self.ask("Where is the prayer room?").lower())
        self.added("Shiv Temple", "prayer_room")
        self.assertNotIn("no temple", self.ask("Where is the temple?").lower())
        self.assertIn("Shiv Temple", self.ask("Where is the temple?"))

    def test_a_free_court(self) -> None:
        answer = self.ask("Which courts are free now?", self.teacher)
        self.assertIn("TS-1", answer)
        self.assertNotIn("A101", answer)
        self.assertNotIn("TS-1", self.ask("Which rooms are free now?", self.teacher))

    def test_the_whole_name_and_what_somebody_wants_to_do_count_before_one_word(self) -> None:
        """Codex, second round: 'Where can I park?' led to Park View Hostel, the Pool Block to the pool, and a library to the Library Cafe."""
        self.added("Park View Hostel", "hostel", entrance_landmark="Opposite the park")
        self.added("Library Cafe", "cafe")
        self.added("Pool Block", "building", entrance_landmark="By the west gate")
        for words, right, wrong in (
            ("Where can I park?", "Visitor Parking", "Park View"), ("Where can I park my bike?", "Visitor Parking", "Park View"),
            ("Where is Pool Block?", "Pool Block", "Lake Pool"), ("How do I get to the Pool Block?", "west gate", "Lake Pool"),
            ("Where is the library?", "no library", "Library Cafe is"), ("Directions to the library", "", "Library Cafe:"), ("When does the library open?", "no library", "Cafe"),
            ("Where is Library Cafe?", "Library Cafe", "Corner Cafe"), ("Where is Park View?", "Park View Hostel", "Parking"),
            ("Where is Park View Hostel?", "Opposite the park", "Parking"), ("Where is the hostel?", "Park View Hostel", "Parking"),
            ("Where is the pool?", "Lake Pool", "Pool Block"), ("Where is the park?", "no garden", "Hostel is"),
        ):
            with self.subTest(words=words):
                answer = self.ask(words)
                self.assertIn(right, answer)
                self.assertNotIn(wrong, answer)

    def test_a_name_narrows_what_was_asked_for(self) -> None:
        self.added("Tagore Hostel", "hostel")
        self.added("Kaveri Hostel", "hostel")
        answer = self.ask("Where is the Tagore hostel?")
        self.assertIn("Tagore Hostel", answer)
        for other in ("Kaveri", "Tagore Sports"):
            self.assertNotIn(other, answer)

    def test_on_a_day_that_comes_again_and_again(self) -> None:
        """Codex, second round: 'on Sundays' was answered with the times of today."""
        monday_noon = at(0, 12)
        for words, begins, says in (
            ("Is the cafe open on Sunday?", "No", "closed on Sunday"), ("Is the cafe open on Sundays?", "No", "closed on Sundays"),
            ("Is the cafe open every Sunday?", "No", "closed on Sundays"), ("Is the cafe open on Mondays?", "Yes", "open on Mondays"),
            ("Is the cafe open on weekends?", "No", "closed on Saturdays and Sundays"), ("Is the cafe open at the weekend?", "No", "closed on Saturdays and Sundays"),
            ("Is the cafe open on weekdays?", "Yes", "open on weekdays"), ("Is the cafe open on Mondays at 7 pm?", "No", "closed on Mondays at 19:00"),
            ("Is the cafe open on Fridays and Saturdays?", "Not on all of them", "open on Fridays, closed on Saturdays"),
        ):
            with self.subTest(words=words):
                answer = self.ask_at(words, monday_noon)
                self.assertTrue(answer.startswith(begins), answer)
                self.assertIn(says, answer)
                self.assertNotIn("now", answer)

    def test_can_i_do_it_now(self) -> None:
        self.assertIn("Yes, Lake Pool is open now", self.ask_at("Can I swim now?", at(1, 12)))
        self.assertIn("No, Lake Pool is closed now", self.ask_at("Can I swim now?", at(1, 23)))
        self.assertIn("No, Lake Pool is closed on Monday", self.ask_at("Can we swim on Monday at 5 am?", at(5, 12)))
        self.assertIn("Visitor Parking", self.ask("Can I park here?"))

    def test_the_largest_of_a_kind(self) -> None:
        """Codex, second round: the list of the largest classrooms left the largest out."""
        self.add_room("BIG", "sci", 200)
        self.add_room("AUD", "sci", 400, "auditorium")
        for words in ("Which is the largest classroom?", "What is the largest classroom we have?", "Which classroom has the most seats?"):
            with self.subTest(words=words):
                answer = self.ask(words)
                self.assertIn("BIG", answer)
                self.assertNotIn("AUD", answer)
                self.assertNotIn("TS-1", answer)
        self.assertIn("AUD", self.ask("Which is the largest room?"))

    def test_closed_for_repairs(self) -> None:
        pool = next(b for b in self.store.buildings.values() if b["name"] == "Lake Pool")
        floors = [f["floor_id"] for f in self.store.floors.values() if f["building_id"] == pool["building_id"]]
        zone = next(z for z in self.store.zones.values() if z["floor_id"] in floors)
        zone["status"] = "MAINTENANCE_ACTIVE"
        self.assertIn("closed for repairs", self.ask_at("Is the pool open?", at(1, 12)))


class TestElsewhere(PlaceCase):
    """Places in what was there before: visitors' parking, lists of rooms, and plans of buildings."""

    def test_a_parking_place_is_offered_to_visitors(self) -> None:
        lot = self.added("North Parking", "parking", holds=40)
        lots = self.call("GET", f"/api/v1/gatepasses/{COLLEGE}", self.manager).json()["telemetry"]["parking_bays"]
        self.assertEqual((lots[lot["building_id"]]["label"], lots[lot["building_id"]]["total_slots"]), ("North Parking", 40))
        self.assertEqual(self.change(lot, holds=50, name="Gate Parking").status_code, 200)
        self.assertEqual(self.call("DELETE", f"/api/v1/campus/{COLLEGE}/buildings/{self.added('Old Lot', 'parking', holds=5)['building_id']}", self.admin, tenant_id=COLLEGE).status_code, 200)
        lots = self.call("GET", f"/api/v1/gatepasses/{COLLEGE}", self.manager).json()["telemetry"]["parking_bays"]
        self.assertEqual({x["label"] for x in lots.values()} - {"Visitor Parking Lot A"}, {"Gate Parking"})
        self.assertEqual(lots[lot["building_id"]]["total_slots"], 50)

    def lots(self) -> dict:
        return self.call("GET", f"/api/v1/gatepasses/{COLLEGE}", self.manager).json()["telemetry"]["parking_bays"]

    def visitor(self, lot: str):
        return self.post(f"/api/v1/gatepasses/{COLLEGE}", self.manager, visitor_label="Guest 7", parking_bay_id=lot, auto_approve=True)

    def scan(self, visit: dict, action: str):
        return self.post(f"/api/v1/gatepasses/{COLLEGE}/scan", self.manager, qr_token=visit["pass_id"], action=action)

    def test_a_visitor_parks_there_from_the_pass_to_the_way_out(self) -> None:
        """Codex, second round: the form offered the place, and the pass for it was refused."""
        lot = self.added("North Parking", "parking", holds=1)["building_id"]
        first, second = (self.visitor(lot) for _ in range(2))
        self.assertEqual((first.status_code, second.status_code), (200, 200), first.text)
        self.assertEqual(first.json()["parking_bay_id"], lot)
        self.assertEqual(self.scan(first.json(), "CHECK_IN").status_code, 200)
        self.assertEqual(self.lots()[lot]["occupied_slots"], 1)
        self.refused(self.scan(second.json(), "CHECK_IN"), 400, "full")
        self.refused(self.visitor(lot), 400, "full")
        self.assertEqual(self.scan(first.json(), "CHECK_OUT").status_code, 200)
        self.assertEqual(self.lots()[lot]["occupied_slots"], 0)
        self.assertEqual(self.visitor("visitor_lot_a").json()["parking_bay_id"], "VISITOR_LOT_A")
        self.refused(self.visitor("nowhere"), 400, "no parking lot")

    def test_a_counter_at_the_barrier_can_say_how_full_it_is(self) -> None:
        lot = self.added("North Parking", "parking", holds=10)["building_id"]
        sent = self.call("POST", f"/api/v1/gatepasses/{COLLEGE}/telemetry", self.manager, {"parking_bay_id": lot, "occupied_bays": 4, "total_bays": 10})
        self.assertEqual(sent.status_code, 200, sent.text)
        self.assertEqual({k: v["occupied_slots"] for k, v in self.lots().items()}, {"VISITOR_LOT_A": 0, lot: 4})

    def test_nobody_is_held_at_the_gate_when_the_parking_place_is_taken_away(self) -> None:
        lot = self.added("North Parking", "parking", holds=5)["building_id"]
        inside, coming, parked_too = (self.visitor(lot).json() for _ in range(3))
        for visit in (inside, parked_too):
            self.scan(visit, "CHECK_IN")
        gate = lambda: self.call("GET", f"/api/v1/gatepasses/{COLLEGE}", self.manager).json()["telemetry"]["gates"]["MAIN_GATE"]["active_visitor_count"]  # noqa: E731
        gone = self.call("DELETE", f"/api/v1/campus/{COLLEGE}/buildings/{lot}", self.admin, tenant_id=COLLEGE)
        self.assertEqual(gone.status_code, 200, gone.text)
        self.assertEqual(self.scan(inside, "CHECK_OUT").status_code, 200)
        self.assertEqual(self.post(f"/api/v1/gatepasses/{COLLEGE}/{parked_too['pass_id']}/revoke", self.manager).status_code, 200)
        self.assertEqual(gate(), 0)
        arrived = self.scan(coming, "CHECK_IN")
        self.assertEqual(arrived.status_code, 200, arrived.text)
        self.assertIn("parking place", arrived.json()["note"])
        self.assertEqual(gate(), 1)

    def test_a_place_with_something_in_it_does_not_become_another_kind(self) -> None:
        """Codex, second round: a playground became a hostel and kept its two fields."""
        ground = self.added("Play Meadow", "playground", units=2)
        self.refused(self.change(ground, kind="hostel"), 409, "2 rooms")
        self.assertEqual(self.change(ground, kind="playground", name="Meadow").status_code, 200)
        self.assertEqual(self.change(self.added("Old Shed", "shop"), kind="cafe").status_code, 200)

    def test_seats_are_not_beds_and_not_people_on_a_field(self) -> None:
        """Codex, second round: courts and beds were counted as seats for teaching."""
        self.added("Ganga Hostel", "hostel", units=1)
        self.added("Tagore Sports", "sports_complex", units=1)
        self.assertEqual({s["type"]: s["capacity_in"] for s in self.state()["spaces"]}, {"classroom": "seats", "hostel_room": "beds", "sports_court": "people"})
        counted = supervisor._count(COLLEGE)
        self.assertEqual((counted["rooms"], counted["seats"]), (7, 330))

    def test_a_list_of_rooms_keeps_what_the_name_says(self) -> None:
        from backend.source_reader import room_type

        for words, kind in (("Reading Hall", "study_room"), ("Reading Hall 3", "study_room"), ("Lecture Hall (Physics)", "lecture_hall"), ("Physics Lecture Hall", "lecture_hall"), ("Chemistry classroom", "classroom"),
                            ("Seminar room, Biology", "seminar_room"), ("Physics", "wet_lab"), ("Chemistry Lab", "wet_lab"), ("Bio Lab", "wet_lab"), ("Computer lecture hall", "lecture_hall"), ("Dining Hall", "canteen"),
                            ("Workshop hall", "wet_lab"), ("Practice Ground", "playing_field"), ("Athletics track", "playing_field"), ("Library", "study_room"), ("Examination Hall", "lecture_hall")):
            self.assertEqual(room_type(words), kind, words)

    def test_a_list_of_rooms_knows_courts_and_hostel_rooms(self) -> None:
        from backend.source_reader import room_type

        for words, kind in (("Badminton Court 2", "sports_court"), ("Boys Hostel Room", "hostel_room"), ("Gymnasium", "gym"), ("Moot Court", "seminar_room"), ("Football ground", "playing_field"), ("Physics lab", "wet_lab")):
            self.assertEqual(room_type(words), kind, words)

    def test_a_hostel_can_be_planned_and_becomes_a_hostel(self) -> None:
        plan = self.post(f"/api/v1/building-plans/{COLLEGE}", self.admin, text="A three-floor hostel called Ganga Hostel with 12 hostel rooms on each floor, and a gym on the ground floor").json()
        kinds = [p["kind"] for p in plan["layout"]["parts"]]
        self.assertEqual((kinds.count("hostel_room"), kinds.count("gym")), (36, 1))
        done = self.post(f"/api/v1/building-plans/{COLLEGE}/{plan['plan_id']}/publish", self.admin, version=plan["version"])
        self.assertEqual(done.status_code, 200, done.text)
        hostel = next(b for b in self.state()["buildings"] if b["building_id"] == done.json()["building_id"])
        self.assertEqual((hostel["kind"], self.rooms_of(hostel)[0]["bms_exclusion_zone"]), ("hostel", True))

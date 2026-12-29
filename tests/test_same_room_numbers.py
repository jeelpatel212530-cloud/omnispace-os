"""Several buildings have a room 101. A list of one building never touches the rooms of another, and a class finds the right room."""

import base64
import unittest

from backend import deps
from backend.room_names import RoomNames, building_called, in_front
from tests.test_calendar_import import CalendarCase
from tests.test_sources import COLLEGE, SourcesCase


class TestNames(unittest.TestCase):
    def test_what_stands_in_front(self) -> None:
        for names, front in (
            (("Block C", "Block D"), ("C", "D")), (("Academic Block A", "Academic Block B"), ("A", "B")), (("Science Block", "Arts Block"), ("SCIENCE", "ARTS")),
            (("Block 1", "Block 2"), ("BLOCK 1", "BLOCK 2")), (("Block C", "Building C"), ("BLOCK C", "BUILDING C")),
            (("Science Block", "Science Block 2"), ("SCIENCE BLOCK", "SCIENCE 2")), (("School of Law", "Main Building"), ("SCHOOL", "MAIN")), (("The Tower",), ("THE TOWER",)),
        ):
            self.assertEqual(tuple(in_front(names).values()), front)

    def test_one_building_in_many_spellings(self) -> None:
        buildings = [{"name": n} for n in ("Block C", "Science Block", "Academic Block A")]
        for text, found, loosely in (
            ("C Block", "Block C", "Block C"), ("BLOCK-C", "Block C", "Block C"), ("c", "Block C", "Block C"), ("Building C", None, "Block C"),
            ("science", "Science Block", "Science Block"), ("Academic A", "Academic Block A", "Academic Block A"), ("Morning", None, None), ("Block", None, None), ("", None, None),
        ):
            self.assertEqual([(building_called(text, buildings, how) or {}).get("name") for how in (False, True)], [found, loosely], text)


class RoomsCase(SourcesCase):
    COLUMNS = {"code": "Room No", "building": "Block", "floor": "Floor", "capacity": "Seats"}

    def bring(self, *rows: str, path: str = "connect", head: str = "Room No,Block,Floor,Seats", **plan) -> dict:
        text = "\n".join((head, *rows)).encode()
        given = {"kind": "FILE", "file_name": "rooms.csv", "file_base64": base64.b64encode(text).decode()}
        columns = {k: v for k, v in self.COLUMNS.items() if v in head}
        done = self.send(path, name="", given=given, plan={"what": "ROOMS", "table": "rooms", "columns": columns, **plan})
        return done.get("result") or done

    def rooms(self) -> dict:
        """The code of each numbered room and where it is, without those the college began with."""
        return {s["code"]: self.store.buildings[s["building_id"]]["name"] for s in self.store.spaces.values()
                if s["tenant_id"] == COLLEGE and s["code"] not in ("A101", "A102", "A103", "S101", "S102")}


class TestRoomLists(RoomsCase):
    def test_one_list_of_the_whole_campus(self) -> None:
        rows = ("101,Block C,1,60", "102,Block C,1,60", "101,Block D,1,40", "Hall 1,Block D,1,200")
        done = self.bring(*rows)
        self.assertEqual((done["rooms_to_add"], [a["detail"] for a in done["anomalies_flagged"]]), (
            4, ["1 room number is in more than one building, so the building stands in front: C-101, D-101."]))
        self.assertEqual(self.rooms(), {"C-101": "Block C", "102": "Block C", "D-101": "Block D", "HALL 1": "Block D"})
        again = self.bring(*rows)
        self.assertEqual((again["rooms_to_add"], again["rooms_to_change"], again["already_there"]), (0, 0, 4))

    def test_one_list_for_each_building(self) -> None:
        self.bring("101,Block C,1,60", "102,Block C,1,60")
        before = self.bring("101,Block D,1,40", "102,Block D,1,40", "103,Block D,1,40", path="preview")
        self.assertEqual((before["rooms_to_add"], before["rooms_to_change"], before["elsewhere"]), (3, 0, {"count": 2, "as": "OTHER"}))
        self.assertIn("101 in Block C will be called C-101", " ".join(a["detail"] for a in before["anomalies_flagged"]))
        self.assertEqual(self.rooms(), {"101": "Block C", "102": "Block C"})  # nothing has happened yet
        self.bring("101,Block D,1,40", "102,Block D,1,40", "103,Block D,1,40")
        self.assertEqual(self.rooms(), {"C-101": "Block C", "C-102": "Block C", "D-101": "Block D", "D-102": "Block D", "103": "Block D"})
        self.bring("101,Block C,2,75")  # a newer list of Block C still finds its own room
        room = next(s for s in self.store.spaces.values() if s["code"] == "C-101")
        self.assertEqual((room["capacity"], len(self.rooms())), (75, 5))
        self.bring("101,Science Block,1,30")  # and a third building
        self.assertEqual(self.rooms()["SCIENCE-101"], "Science Block")

    def test_a_corrected_building_still_moves_the_room_if_that_is_meant(self) -> None:
        self.bring("LH-204,Block C,1,60", "101,Block C,1,60")
        moved = self.bring("LH-204,Block D,1,60", path="preview")  # nobody has the same LH-204 in two buildings
        self.assertEqual((moved["rooms_to_change"], moved["elsewhere"]), (1, {"count": 1, "as": "MOVED"}))
        self.bring("LH-204,Block D,1,60", same_number="OTHER")
        self.assertEqual(self.rooms(), {"101": "Block C", "C-LH-204": "Block C", "D-LH-204": "Block D"})
        self.bring("101,Block D,1,60", same_number="MOVED")
        self.assertEqual(self.rooms()["101"], "Block D")

    def test_without_a_building_nothing_is_guessed(self) -> None:
        self.bring("101,Block C,1,60", "101,Block D,1,40")
        done = self.bring("101,99", "102,50", head="Room No,Seats")
        self.assertEqual([a["detail"] for a in done["anomalies_flagged"]], [
            "101 is in more than one building (C-101 in Block C, D-101 in Block D), and the list does not say which one is meant.", "It does not say in which building 102 is."])
        self.assertEqual(self.bring("C-101,99", head="Room No,Seats")["rooms_to_change"], 1)

    def test_a_short_name_that_is_not_enough(self) -> None:
        self.bring("101,Block C,1,60", "101,Building C,1,40")
        self.assertEqual(set(self.rooms()), {"BLOCK C-101", "BUILDING C-101"})


class TestNextToRoomsWithALetter(RoomsCase):
    """Found by Gemini: A101 in Academic Block A is no other 101. Its letter is on the door."""

    def setUp(self) -> None:
        super().setUp()
        self.add_building("a", "Academic Block A")
        for code in ("A101", "A102"):
            self.store.spaces[code]["building_id"] = "a"
            self.store.spaces[code]["floor_id"] = "a-1"

    def test_a_list_keeps_its_numbers_until_two_buildings_have_them(self) -> None:
        done = self.bring("101,Block C,1,60", "102,Block C,1,60")
        self.assertEqual((self.rooms(), done["anomalies_flagged"]), ({"101": "Block C", "102": "Block C"}, []))
        before = self.bring("101,Block D,1,40", path="preview")
        self.assertEqual((before["rooms_to_add"], before["elsewhere"]), (1, {"count": 1, "as": "OTHER"}))
        self.assertIn("101 in Block C will be called C-101", str(before["anomalies_flagged"]))
        self.bring("101,Block D,1,40")
        self.assertEqual(self.rooms(), {"C-101": "Block C", "102": "Block C", "D-101": "Block D"})
        self.assertEqual(self.store.spaces["A101"]["code"], "A101")

    def test_which_room_is_meant(self) -> None:
        self.bring("101,Block C,1,60")
        self.assertEqual([r["code"] for r in RoomNames(self.store, COLLEGE).find("101")], ["101"])
        self.bring("101,Block D,1,40")
        names = RoomNames(self.store, COLLEGE)
        for written, building, codes in (("101", "", ["C-101", "D-101"]), ("101", "Academic Block A", ["A101"]), ("A-101", "", ["A101"]), ("102", "", ["A102"])):
            self.assertEqual([r["code"] for r in names.find(written, building)], codes, (written, building))


class TestAListWithoutTheBuilding(RoomsCase):
    """Many people keep one sheet or one file for each building. Then the building stands on the tab, in the name of the file, or nowhere."""

    ROWS = (["Room No", "Floor", "Seats"], [101, 1, 60], [102, 1, 40])

    def look(self, *sheets: tuple, name: str = "rooms.xlsx") -> tuple[dict, list]:
        import io

        import openpyxl

        book, out = openpyxl.Workbook(), io.BytesIO()
        del book["Sheet"]
        for title, rows in sheets:
            page = book.create_sheet(title)
            for row in rows:
                page.append(row)
        book.save(out)
        given = {"kind": "FILE", "file_name": name, "file_base64": base64.b64encode(out.getvalue()).decode()}
        return given, self.send("look", what="ROOMS", given=given)["tables"]

    def take(self, given: dict, table: dict, **plan) -> dict:
        return self.send("connect", name="", given=given, plan={"what": "ROOMS", "table": table["name"], "columns": table["suggested"], **plan})["result"]

    def test_one_sheet_for_each_building(self) -> None:
        given, tables = self.look(("Block E", self.ROWS), ("Block F", self.ROWS), ("Notes", [["made by hand"]]))
        self.assertEqual((tables[0]["name"], tables[0]["sheets"]), ("*", ["Block E", "Block F"]))
        done = self.take(given, tables[0])
        self.assertEqual((done["rooms_to_add"], done["new_buildings"]), (4, ["Block E", "Block F"]))
        self.assertEqual(self.rooms(), {"E-101": "Block E", "E-102": "Block E", "F-101": "Block F", "F-102": "Block F"})
        self.assertEqual(self.take(given, tables[0])["already_there"], 4)

    def test_one_sheet_for_each_floor(self) -> None:
        given, tables = self.look(("Ground Floor", [["Room No", "Seats"], [1, 60]]), ("First Floor", [["Room No", "Seats"], [101, 60]]))
        self.assertEqual((tables[0]["name"], tables[0]["building"]), ("*", ""))
        self.assertIn("It does not say in which building", self.take(given, tables[0])["anomalies_flagged"][0]["detail"])
        self.take(given, tables[0], building="Block E")
        floors = {s["code"]: self.store.floors[s["floor_id"]]["name"] for s in self.store.spaces.values() if s["code"] in ("1", "101")}
        self.assertEqual(floors, {"1": "Ground floor", "101": "Floor 1"})

    def test_the_admin_says_it_or_the_file_is_called_like_it(self) -> None:
        for title, name, suggested in (("Sheet1", "rooms.xlsx", ""), ("Block E", "rooms.xlsx", "Block E"), ("science", "rooms.xlsx", "Science Block"), ("Sheet1", "Block_F.xlsx", "Block F")):
            given, tables = self.look((title, self.ROWS), name=name)
            self.assertEqual(tables[0]["building"], suggested, (title, name))
        self.assertEqual(self.take(given, tables[0], building="Block F")["rooms_to_add"], 2)
        self.assertEqual(self.rooms(), {"101": "Block F", "102": "Block F"})

    def test_what_the_line_says_counts_more(self) -> None:
        self.bring("101,Block C,1,60", "102,,1,60", building="Block D")
        self.assertEqual(self.rooms(), {"101": "Block C", "102": "Block D"})


class TestClasses(RoomsCase):
    HEAD = "Subject,Room,Building,Day,From,To"

    def setUp(self) -> None:
        super().setUp()
        self.bring("101,Block C,1,60", "101,Block D,1,40", "205,Block D,2,40")

    def classes(self, *rows: str, head: str = HEAD) -> tuple[dict, dict]:
        given = {"kind": "FILE", "file_name": "t.csv", "file_base64": base64.b64encode("\n".join((head, *rows)).encode()).decode()}
        seen = self.send("look", what="TIMETABLE", given=given)["tables"][0]
        done = self.send("connect", name="", given=given, plan=self.plan(columns=seen["suggested"]))["result"]
        held = {ev["course_or_dept_code"]: self.store.spaces[ev["space_id"]]["code"] for ev in self.store.schedules.values() if ev["tenant_id"] == COLLEGE and ev["status"] == "ACTIVE"}
        return held, done

    def test_with_a_column_for_the_building(self) -> None:
        held, _ = self.classes("Maths,101,Block C,Mon,9:00,10:00", "Physics,101,block d,Mon,9:00,10:00", "Law,101,D,Tue,9:00,10:00", "Art,205,Block D,Mon,9:00,10:00", "Yoga,A101,,Mon,9:00,10:00")
        self.assertEqual(held, {"Maths": "C-101", "Physics": "D-101", "Law": "D-101", "Art": "205", "Yoga": "A101"})

    def test_many_ways_to_write_it(self) -> None:
        names = RoomNames(self.store, COLLEGE)
        for written, codes in (
            ("Block-C / 101", ["C-101"]), ("C/101", ["C-101"]), ("101-C", ["C-101"]), ("C Block Room No 101", ["C-101"]), ("Room No. 101, Block D", ["D-101"]),
            ("205 D", ["205"]), ("D-205", ["205"]), ("C-205", []), ("Classroom 205", ["205"]), ("Rm 205", ["205"]), ("101", ["C-101", "D-101"]), ("Block D", []), ("", []),
        ):
            self.assertEqual([r["code"] for r in names.find(written)], codes, written)

    def test_with_the_building_in_the_room(self) -> None:
        held, _ = self.classes("Maths,C-101,Mon,9:00,10:00", "Physics,Block D 101,Mon,9:00,10:00", "Law,101 (Block C),Tue,9:00,10:00", "Art,D 101,Tue,9:00,10:00", head="Subject,Room,Day,From,To")
        self.assertEqual(held, {"Maths": "C-101", "Physics": "D-101", "Law": "C-101", "Art": "D-101"})

    def test_without_a_building_it_is_said_and_not_guessed(self) -> None:
        held, done = self.classes("Maths,101,Mon,9:00,10:00", head="Subject,Room,Day,From,To")
        self.assertEqual(held, {})
        self.assertEqual(done["anomalies_flagged"][0]["detail"], "101 is in more than one building: C-101 in Block C, D-101 in Block D. Write the building in front, or add a column for it.")

    def test_a_column_that_only_sounds_like_a_building(self) -> None:
        held, _ = self.classes("Maths,A101,Morning,Mon,9:00,10:00", head="Subject,Room,Time block,Day,From,To")
        self.assertEqual(held, {"Maths": "A101"})

    def test_a_drawn_week(self) -> None:
        grid = "Time,Monday,Tuesday\n9:00-10:00,Maths Block C 101,Physics D-101\n10:00-11:00,Law 101 (Block D),Art 101\n"
        given = {"kind": "FILE", "file_name": "t.csv", "file_base64": base64.b64encode(grid.encode()).decode()}
        seen = self.send("look", what="TIMETABLE", given=given)["tables"][0]
        self.assertTrue(seen["grid"])
        done = self.send("connect", name="", given=given, plan=self.plan(table=seen["name"], columns=seen["suggested"]))["result"]
        held = {ev["course_or_dept_code"]: self.store.spaces[ev["space_id"]]["code"] for ev in self.store.schedules.values() if ev["tenant_id"] == COLLEGE}
        self.assertEqual(held, {"Maths": "C-101", "Physics": "D-101", "Law": "D-101"})
        self.assertEqual([a["detail"].partition(":")[0] for a in done["anomalies_flagged"] if a["left_out"]], ["101 is in more than one building"])

    def test_a_code_with_letters_says_by_itself_which_room_it_is(self) -> None:
        held, done = self.classes("Maths,A101,Block C,Mon,9:00,10:00", "Art,205,Block C,Mon,9:00,10:00")
        self.assertEqual(held, {"Maths": "A101"})
        self.assertEqual([(a["detail"], a["left_out"]) for a in done["anomalies_flagged"]], [
            ("A101 is in Arts Block here, not in Block C.", False), ("There is no room 205 in Block C.", True)])

    def test_a_sensor_in_the_ceiling(self) -> None:
        self.store.organizations[COLLEGE]["wifi_polling_enabled"] = True
        readings = [{"ap_id": f"ap{n}", "client_count": 9, **where} for n, where in enumerate((
            {"room_code": "101"}, {"room_code": "Block C 101"}, {"room_code": "101", "building": "Block D"}))]
        seen = deps.wifi_snmp_collector.ingest_ap_readings(COLLEGE, {"readings": readings}, pre_authorized=True)
        self.assertEqual(sorted(r["room_code"] for r in seen["updated"]), ["C-101", "D-101"])
        self.assertEqual(seen["unmapped_aps"], ["ap0"])

    def test_a_machine_at_the_door(self) -> None:
        self.store.attendance_settings[COLLEGE] = {"students": True}
        self.addCleanup(self.store.attendance_settings.clear)
        seen = [{"person": "21CS1", "at": self.at(-1), "room": room} for room in ("101", "D-101", "999")]
        why = [n["why"] for n in deps.attendance.machine_saw(COLLEGE, seen)["not_used"]]
        self.assertIn("101 is in more than one building: C-101 in Block C, D-101 in Block D.", why)
        self.assertIn("There is no room 999.", why)

    def test_the_assistant_asks_or_shows_both(self) -> None:
        def say(text: str) -> dict:
            return self.post("/api/v1/copilot/chat", self.teacher, prompt=text).json()

        answer = say("is 101 free now?")["response"]
        self.assertTrue("C-101" in answer and "D-101" in answer, answer)
        answer = say("is 101 in Block D free now?")["response"]
        self.assertTrue("D-101" in answer and "C-101" not in answer, answer)
        which = "There is a 101 in more than one building. Please say it again with one of them: C-101 or D-101."
        self.assertIn("C-101 or D-101", say("book 101 tomorrow 3 to 4 pm for Physics")["response"])
        for text in ("release 101", "where is 101?", "projector is broken in 101"):
            self.assertEqual(say(text)["response"], which, text)
        self.assertIn("D-101", say("book 101 in block D tomorrow 3 to 4 pm for Physics")["response"])
        self.assertIn("D-101", say("where is room 101 in block d")["response"])
        self.bring("101,Block E,1,60", "101,Block F,1,40")
        self.assertEqual(say("how many seats does 101 have")["response"], which.replace("D-101", "D-101 or E-101 or F-101"))


class TestNumbersInASentence(RoomsCase):
    def test_a_number_of_people_is_not_a_room(self) -> None:
        self.bring("40,Block C,1,60", "12,Block C,1,60")

        def say(text: str) -> str:
            return self.post("/api/v1/copilot/chat", self.teacher, prompt=text).json()["response"]

        self.assertIn("rooms with at least 40 seats", say("find a room for 40 students tomorrow at 10 am"))
        self.assertIn("rooms with at least 12 seats", say("which rooms are free for 12 people tomorrow 3 to 4 pm"))
        self.assertTrue(say("is 40 free tomorrow at 10 am").startswith("Yes, 40 is free"))
        self.assertTrue(say("is 40 free for 12 people tomorrow at 10 am").startswith("Yes, 40 is free"))
        self.assertIn("60", say("how many people can room 40 seat?"))


class TestALaterBuilding(RoomsCase):
    def test_classes_stay_in_their_room_when_another_building_gets_the_same_number(self) -> None:
        self.bring("101,Block C,1,60")
        self.rows = [["Maths", "101", "Mon", "9:00", "10:00", ""], ["Art", "101", "Tue", "9:00", "10:00", ""]]
        self.connect()
        self.bring("101,Block D,1,40")
        self.assertEqual(self.rooms(), {"C-101": "Block C", "D-101": "Block D"})
        self.rows.append(["Law", "101", "Wed", "9:00", "10:00", ""])  # nobody can know where this is
        done = self.send(f"{self.source()['source_id']}/read")["result"]
        self.assertEqual((done["classes_to_cancel"], done["classes_to_add"], self.source()["state"]), (0, 0, "OK"))
        self.assertEqual([a["detail"].partition(":")[0] for a in done["anomalies_flagged"] if a["left_out"]], ["101 is in more than one building"])
        self.assertEqual({(course, self.store.spaces[room]["code"]) for course, room in self.coming()}, {("Maths", "C-101"), ("Art", "C-101")})

    def test_a_building_written_in_another_way_is_no_new_building(self) -> None:
        self.bring("101,Block C,1,60")
        for written in ("C Block", "BLOCK-C", "c"):
            done = self.bring(f"101,{written},1,60")
            self.assertEqual((done["already_there"], done["buildings_to_add"]), (1, 0), written)

    def test_the_whole_list_corrects_where_a_room_is(self) -> None:
        self.bring("101,Block C,1,60", "102,Block C,1,60", "201,Block D,2,60")
        done = self.bring("101,Block C,1,60", "102,Block D,1,60", "201,Block D,2,60")
        self.assertEqual((done["elsewhere"], done["rooms_to_change"], done["rooms_to_add"]), ({"count": 1, "as": "MOVED"}, 1, 0))
        self.assertEqual(done["anomalies_flagged"][0]["detail"], "The building changes for 102 from Block C to Block D.")

    def test_a_room_with_the_building_in_front_that_moves(self) -> None:
        self.bring("101,Block C,1,60", "101,Block D,1,60", "101,Block E,1,60", "102,Block F,1,60")
        self.bring("C-101,Block F,1,60")
        self.assertEqual(self.rooms(), {"F-101": "Block F", "D-101": "Block D", "E-101": "Block E", "102": "Block F"})


class TestByHandAndFromAPlan(RoomsCase):
    def test_by_hand(self) -> None:
        self.bring("101,Block C,1,60", "102,Block D,1,60")
        d = next(b["building_id"] for b in self.store.buildings.values() if b["name"] == "Block D")
        body = {"building_id": d, "floor_number": 1, "code": "101", "name": "", "capacity": 40}
        refused = self.post(f"/api/v1/spatial/{COLLEGE}/units", self.admin, **body)
        self.assertEqual(refused.status_code, 409, refused.text)
        self.assertIn("In Block D it can be called D-101.", refused.text)
        self.assertEqual(self.post(f"/api/v1/spatial/{COLLEGE}/units", self.admin, **{**body, "code": "D-101"}).status_code, 200)
        self.assertEqual(self.bring("101,Block D,1,40")["already_there"], 1)  # a list with the bare number finds it

    def plan_of(self, building: str, *codes: str) -> dict:
        rooms = [{"code": c, "name": f"Room {c}", "floor_number": 1, "capacity": 40, "type": "classroom"} for c in codes]
        res = self.post(f"/api/v1/spatial/{COLLEGE}/publish", self.admin, layout={"building": {"name": building, "floors_count": 1}, "rooms": rooms})
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def test_the_plans_of_two_buildings(self) -> None:
        self.assertEqual(self.plan_of("Block C", "101", "102")["remarks"], [])
        done = self.plan_of("Block D", "101", "103")
        self.assertEqual(done["remarks"], ["1 room number is in more than one building, so the building stands in front: D-101.", "101 in Block C is now called C-101."])
        self.assertEqual(self.rooms(), {"C-101": "Block C", "102": "Block C", "D-101": "Block D", "103": "Block D"})
        again = self.plan_of("Block D", "101", "103")
        self.assertEqual((again["spaces_created"], again["spaces_updated"], again["remarks"], len(self.rooms())), (0, 2, [], 4))


class TestCalendar(CalendarCase):
    def test_the_place_of_a_calendar_entry(self) -> None:
        for code, building in (("C-101", "arts"), ("D-101", "sci")):
            self.add_room(code, building, 60)
            self.store.spaces[code]["number"] = "101"
        at = f"DTSTART;TZID=Asia/Kolkata:{self.day(0)}T090000"
        done = self.imported(self.event(at, "DURATION:PT1H", room="Science Block - 101"), self.event(at, "DURATION:PT1H", uid="u2", room="C 101"), self.event(at, "DURATION:PT1H", uid="u3", room="101"))
        self.assertEqual(sorted(ev["space_id"] for ev in self.rows()), ["C-101", "D-101"])
        self.assertIn("more than one", done["unmapped_events"][0]["reason"])

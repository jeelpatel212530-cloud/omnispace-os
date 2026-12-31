"""An institution connects its own data: look, preview, connect, and read again by itself."""

import base64
import json
import os
from datetime import timedelta, timezone
from unittest.mock import patch
from zoneinfo import ZoneInfo

import backend.main as main_mod
from backend import deps, source_reader
from backend.core import campus_timezone, utc_now
from tests.campus_case import COLLEGE, CampusCase

S = f"/api/v1/sources/{COLLEGE}"
COLUMNS = ["Subject", "Room", "Day", "From", "To", "Faculty name"]


def lines(*rows) -> bytes:
    return "\n".join(",".join(map(str, r)) for r in (COLUMNS, *rows)).encode()


class SourcesCase(CampusCase):
    def setUp(self) -> None:
        super().setUp()
        self.addCleanup(self.store.data_sources.clear)
        self.first, self.last = (self.at(1440 * n).astimezone(campus_timezone()).date().isoformat() for n in (1, 14))
        self.rows = [["DBMS", "A101", "Mon", "9:00", "10:00", "Dr. Rao"], ["OS", "A102", "Tue/Thu", "14:00", "15:00", "Dr. Shah"]]
        self.web = patch("backend.outbound.urlopen", side_effect=lambda *a, **k: self.answer())
        self.asked = self.web.start()
        self.addCleanup(self.web.stop)

    def answer(self):
        import io
        from types import SimpleNamespace

        body = io.BytesIO(lines(*self.rows))
        return SimpleNamespace(__enter__=None, read=body.read, headers={"Content-Type": "text/csv"}, close=lambda: None)

    def send(self, path: str, who: dict | None = None, status: int = 200, **body) -> dict:
        res = self.post(f"{S}/{path}".rstrip("/"), who or self.admin, **body)
        self.assertEqual(res.status_code, status, res.text)
        return res.json()

    def plan(self, **change) -> dict:
        return {"what": "TIMETABLE", "table": "t", "columns": {"course_code": "Subject", "room_code": "Room", "day": "Day", "start_time": "From", "end_time": "To"},
                "first_day": self.first, "last_day": self.last, **change}

    def connect(self, **change) -> dict:
        return self.send("connect", name="Our timetable", given={"kind": "WEB", "url": "https://data.example.org/t.csv"}, plan=self.plan(), every_hours=24, **change)

    def coming(self) -> list:
        return sorted({(ev["course_or_dept_code"], ev["space_id"]) for ev in self.store.schedules.values() if ev["tenant_id"] == COLLEGE and ev["status"] == "ACTIVE"})

    def source(self) -> dict:
        return self.call("GET", S, self.admin).json()["sources"][0]


class TestAFile(SourcesCase):
    def given(self) -> dict:
        return {"kind": "FILE", "file_name": "t.csv", "file_base64": base64.b64encode(lines(*self.rows)).decode()}

    def test_look_preview_import(self) -> None:
        seen = self.send("look", what="TIMETABLE", given=self.given())["tables"][0]
        self.assertEqual(seen["suggested"], self.plan()["columns"])
        self.assertEqual([c["name"] for c in seen["columns"] if c["personal"]], ["Faculty name"])
        self.assertNotIn("Dr. Rao", json.dumps(seen))
        before = self.send("preview", given=self.given(), plan=self.plan())
        self.assertEqual((before["classes_to_add"], before["applied"], self.coming()), (6, False, []))
        done = self.send("connect", name="", given=self.given(), plan=self.plan())
        self.assertEqual((done["result"]["classes_to_add"], done["source"]), (6, None))  # a file is read once
        self.assertEqual(self.coming(), [("DBMS", "A101"), ("OS", "A102")])
        self.assertNotIn("Rao", json.dumps(self.store.schedules))

    def test_today_is_the_day_at_the_institution(self) -> None:
        self.store.organizations[COLLEGE]["timezone"] = "America/New_York"
        self.addCleanup(self.store.organizations[COLLEGE].pop, "timezone", None)
        evening = (utc_now() + timedelta(days=1)).astimezone(ZoneInfo("America/New_York")).replace(hour=20, minute=0)  # in London the next day has begun
        self.rows = [[name, "A101", (evening + timedelta(days=n)).date().isoformat(), "21:00", "22:00", ""] for n, name in enumerate(("DBMS", "OS"))]
        plan = self.plan(first_day=None, last_day=None)
        plan["columns"]["date"] = plan["columns"].pop("day")
        with patch("backend.sources.utc_now", lambda: evening.astimezone(timezone.utc)):
            self.assertEqual(self.send("preview", given=self.given(), plan=plan)["classes_to_add"], 2)

    def test_a_server_that_cannot_read_excel_says_so(self) -> None:
        given = {"kind": "FILE", "file_name": "t.xlsx", "file_base64": base64.b64encode(b"PK00").decode()}
        with patch.dict("sys.modules", {"openpyxl": None}), patch("backend.source_reader.read_excel", source_reader.read_excel_here):  # the other program has modules of its own
            said = self.send("look", status=400, what="TIMETABLE", given=given)["detail"]
        self.assertIn("cannot read Excel files", said)
        self.assertIn("CSV", said)

    def test_a_personal_column_is_refused(self) -> None:
        plan = self.plan()
        plan["columns"]["course_code"] = "Faculty name"
        self.assertIn("personal", self.send("preview", status=400, given=self.given(), plan=plan)["detail"])

    def test_rooms(self) -> None:
        text = b"Room No,Block,Floor,Seats,Type\nB201,New Block,2,40,Lecture Hall\nA101,Arts Block,1,75,\nB202,New Block,2,many,\n,New Block,1,20,\n"
        text += b"B001,New Block,Ground,40,\nB002,New Block,First floor,40,\nB003,New Block,Basement,40,\n"
        given = {"kind": "FILE", "file_name": "rooms.csv", "file_base64": base64.b64encode(text).decode()}
        plan = {"what": "ROOMS", "table": "rooms", "columns": {"code": "Room No", "building": "Block", "floor": "Floor", "capacity": "Seats", "type": "Type"}}
        before = self.send("preview", given=given, plan=plan)
        self.assertEqual((before["rooms_to_add"], before["rooms_to_change"], before["buildings_to_add"], len(before["anomalies_flagged"])), (4, 1, 1, 3))
        self.assertNotIn("B201", {s["code"] for s in self.store.spaces.values()})
        self.send("connect", name="", given=given, plan=plan)
        rooms = {s["code"]: s for s in self.store.spaces.values() if s["tenant_id"] == COLLEGE}
        self.assertEqual((rooms["B201"]["capacity"], rooms["B201"]["type"], rooms["A101"]["capacity"], rooms["A101"]["type"]), (40, "lecture_hall", 75, "classroom"))
        self.assertEqual(self.store.buildings[rooms["B201"]["building_id"]]["name"], "New Block")
        self.assertEqual([self.store.floors[rooms[code]["floor_id"]]["name"] for code in ("B001", "B002", "B201")], ["Ground floor", "Floor 1", "Floor 2"])
        self.assertEqual(self.send("preview", given=given, plan=plan)["rooms_to_change"], 0)  # the same list again changes nothing
        self.assertIn("A102", rooms)  # rooms that are not in the file stay


    def test_a_lab_is_the_kind_that_its_name_says(self) -> None:
        """Gemini's test with a college in Excel, 31 December: the list says only "lab" for every lab, and Computer Lab 1 became one with chemicals."""
        rows = [("L1", "Computer Lab 1", "lab"), ("L2", "Chemistry Lab", "lab"), ("L3", "Optics Lab", "lab"), ("L4", "IT Lab", "Laboratory"), ("L5", "Computational Chemistry Lab", "lab"), ("L6", "Computer Room", "classroom")]
        text = ("Room No,Block,Seats,Name,Type\n" + "".join(f"{code},New Block,30,{name},{kind}\n" for code, name, kind in rows)).encode()
        given = {"kind": "FILE", "file_name": "rooms.csv", "file_base64": base64.b64encode(text).decode()}
        plan = {"what": "ROOMS", "table": "rooms", "columns": {"code": "Room No", "building": "Block", "capacity": "Seats", "name": "Name", "type": "Type"}}
        before = self.send("preview", given=given, plan=plan)
        told = [a["detail"] for a in before["anomalies_flagged"]]
        self.assertEqual(len(told), 1, told)
        self.assertIn("L3", told[0])  # neither the type nor the name says which kind of lab, so a person can put it right
        self.assertFalse(before["anomalies_flagged"][0]["left_out"])
        self.send("connect", name="", given=given, plan=plan)
        rooms = {s["code"]: s for s in self.store.spaces.values() if s["tenant_id"] == COLLEGE}
        self.assertEqual({code: rooms[code]["type"] for code, *_ in rows}, {"L1": "computer_lab", "L2": "wet_lab", "L3": "wet_lab", "L4": "computer_lab", "L5": "wet_lab", "L6": "classroom"})
        self.assertEqual([code for code, *_ in rows if rooms[code]["bms_exclusion_zone"]], ["L2", "L3", "L5"])
        # What somebody has chosen by hand stays when the same list is read again, and a protected lab never loses its protection by a list
        rooms["L2"]["type"], rooms["L1"]["type"] = "computer_lab", "wet_lab"
        again = self.send("preview", given=given, plan=plan)
        self.assertEqual(again["rooms_to_change"], 0)
        self.assertEqual([a["detail"][:20] for a in again["anomalies_flagged"]], ["L1 is protected here"])

    def test_a_known_room_written_in_another_way_is_not_added_again(self) -> None:
        text = b"Room No,Block,Seats\nA-101,Arts Block,75\nA-105,Arts Block,40\n"
        given = {"kind": "FILE", "file_name": "rooms.csv", "file_base64": base64.b64encode(text).decode()}
        done = self.send("connect", name="", given=given, plan={"what": "ROOMS", "table": "rooms", "columns": {"code": "Room No", "building": "Block", "capacity": "Seats"}})["result"]
        self.assertEqual((done["rooms_to_add"], done["rooms_to_change"], done["anomalies_flagged"][0]["detail"]), (1, 1, "'A-101' was taken for room A101, which is already here."))
        self.assertEqual({s["code"]: s["capacity"] for s in self.store.spaces.values() if s["code"].startswith("A") and s["tenant_id"] == COLLEGE}, {"A101": 75, "A102": 60, "A103": 30, "A-105": 40})


class TestManySheets(SourcesCase):
    PLAN = {"table": "*", "columns": {"course_code": "class", "day": "day", "start_time": "from", "end_time": "to"}}

    def book(self, **sheets) -> dict:
        import io

        import openpyxl

        book = openpyxl.Workbook()
        book.remove(book.active)
        for name, rows in sheets.items():
            page = book.create_sheet(name.replace("_", " "))
            for row in rows:
                page.append(row)
        out = io.BytesIO()
        book.save(out)
        return {"kind": "FILE", "file_name": "cse.xlsx", "file_base64": base64.b64encode(out.getvalue()).decode()}

    def groups(self) -> set:
        return {(ev["course_or_dept_code"], ev["space_id"], ev["cohort_id"]) for ev in self.store.schedules.values() if ev["tenant_id"] == COLLEGE and ev["status"] == "ACTIVE"}

    def test_all_sections_at_once(self) -> None:
        given = self.book(
            CSE_4A=[["Day", "9:00-10:00", "2:00-3:00"], ["Mon", "Maths A101", "Physics S101"]],
            CSE_4B=[["Day", "9:00-10:00", "2:00-3:00"], ["Mon", "Maths A102", "Physics S101"], ["Tue", "Maths Q999", ""]])
        seen = self.send("look", what="TIMETABLE", given=given)
        self.assertEqual((seen["tables"][0]["name"], seen["tables"][0]["sheets"], len(seen["tables"])), ("*", ["CSE 4A", "CSE 4B"], 3))
        self.assertEqual(seen["tables"][0]["suggested"], self.PLAN["columns"])
        before = self.send("preview", given=given, plan=self.plan(**self.PLAN))
        self.assertEqual((before["classes_to_add"], before["classes_to_cancel"], len(before["notes"])), (6, 0, 1))
        self.assertIn("CSE 4B: It does not say in which room Maths Q999 is.", before["anomalies_flagged"][-1]["detail"])
        self.send("connect", name="", given=given, plan=self.plan(**self.PLAN))
        self.assertEqual(self.groups(), {("Maths", "A101", "CSE 4A"), ("Maths", "A102", "CSE 4B"), ("Physics", "S101", "CSE 4A, CSE 4B")})

    def test_one_sheet_after_the_other(self) -> None:
        given = self.book(
            CSE_4A=[["Day", "9:00-10:00", "2:00-3:00"], ["Mon", "Maths A101", "Physics S101"]],
            CSE_4B=[["Day", "9:00-10:00", "2:00-3:00"], ["Mon", "Maths A102", "Physics S101"]])
        for name in ("CSE 4A", "CSE 4B"):
            done = self.send("connect", name="", given=given, plan=self.plan(**{**self.PLAN, "table": name}))["result"]
            self.assertEqual(done["classes_to_cancel"], 0)
        self.assertEqual(self.groups(), {("Maths", "A101", "CSE 4A"), ("Maths", "A102", "CSE 4B"), ("Physics", "S101", "CSE 4A, CSE 4B")})

    def test_two_connected_lists_share_a_lecture(self) -> None:
        columns = {**self.plan()["columns"], "group": "Section"}
        ids = {}
        for section in ("CSE 4A", "CSE 4B"):
            made = self.send("connect", name=section, given={"kind": "CAMPUS_PROGRAM"}, plan=self.plan(columns=columns))
            ids[section] = made["source"]["source_id"]

        def sent(section: str, *courses: str) -> None:
            rows = [{"line": n, "course_code": c, "room_code": "S101", "day": day, "start_time": "09:00", "end_time": "10:00", "group": section}
                    for n, (c, day) in enumerate(zip(courses, ("Mon", "Tue", "Wed", "Thu"), strict=False))]
            deps.data_sources.received(COLLEGE, ids[section], rows)

        for _ in range(2):  # reading again changes nothing
            sent("CSE 4A", "Physics", "Maths", "Chemistry", "Biology")
            sent("CSE 4B", "Physics", "Maths")
            self.assertEqual(self.groups(), {("Physics", "S101", "CSE 4A, CSE 4B"), ("Maths", "S101", "CSE 4A, CSE 4B"), ("Chemistry", "S101", "CSE 4A"), ("Biology", "S101", "CSE 4A")})
        sent("CSE 4B", "Physics", "")  # 4B no longer goes to Maths, 4A still does
        self.send(f"{ids['CSE 4B']}/read", anyway=True) if self.store.data_sources[ids["CSE 4B"]]["waiting"] else None
        self.assertIn(("Maths", "S101", "CSE 4A"), self.groups())
        deps.data_sources.received(COLLEGE, ids["CSE 4A"], [
            {"line": n, "course_code": c, "room_code": "S101", "day": d, "start_time": "09:00", "end_time": "10:00", "group": "CSE 4A"} for n, (c, d) in enumerate((("Maths", "Tue"), ("Chemistry", "Wed"), ("Biology", "Thu")))])
        self.assertIn(("Physics", "S101", "CSE 4B"), self.groups())  # 4A no longer goes there, the lecture is not cancelled


class TestConnected(SourcesCase):
    def test_it_is_read_again_and_follows_the_source(self) -> None:
        self.connect()
        self.rows = [["DBMS", "A103", "Mon", "9:00", "10:00", ""], ["OS", "A102", "Tue/Thu", "14:00", "15:00", ""], ["AI", "S101", "Fri", "9:00", "10:00", ""]]
        deps._run_sources_job()
        self.assertEqual(self.coming(), [("DBMS", "A101"), ("OS", "A102")])  # not due yet
        self.store.data_sources[self.source()["source_id"]]["next_read_at"] = self.at(-1).isoformat()
        deps._run_sources_job()
        self.assertEqual(self.coming(), [("AI", "S101"), ("DBMS", "A103"), ("OS", "A102")])
        self.rows = self.rows[1:]  # a course that is gone from the source is gone here too
        self.send(f"{self.source()['source_id']}/read")
        self.assertEqual(self.coming(), [("AI", "S101"), ("OS", "A102")])

    def test_a_source_that_is_suddenly_empty_changes_nothing_until_the_admin_says_so(self) -> None:
        self.connect()
        self.rows = self.rows[:1]
        self.store.data_sources[self.source()["source_id"]]["next_read_at"] = self.at(-1).isoformat()
        deps._run_sources_job()
        now = self.source()
        self.assertEqual((now["state"], self.coming()), ("WAITING_FOR_YOU", [("DBMS", "A101"), ("OS", "A102")]))
        self.assertIn("4 of its 6", now["problem"])
        self.assertIn("DATA_SOURCE_NEEDS_YOU", [e["event_type"] for e in self.store.event_feed if e["tenant_id"] == COLLEGE])
        self.send(f"{now['source_id']}/read", anyway=True)
        self.assertEqual((self.source()["state"], self.coming()), ("OK", [("DBMS", "A101")]))

    def test_a_source_that_fails_keeps_what_was_there_and_says_why(self) -> None:
        self.connect()
        self.asked.side_effect = OSError("down")
        source_id = self.source()["source_id"]
        for _ in range(3):
            self.store.data_sources[source_id]["next_read_at"] = self.at(-1).isoformat()
            deps._run_sources_job()
        now = self.source()
        self.assertEqual((now["state"], len(self.coming())), ("FAILED", 2))
        self.assertIn("does not answer", now["problem"])
        self.assertGreater(now["next_read_at"], utc_now().isoformat())
        self.asked.side_effect = lambda *a, **k: self.answer()
        self.send(f"{source_id}/read")
        self.assertEqual(self.source()["state"], "OK")

    def test_what_people_cancelled_here_stays_cancelled(self) -> None:
        self.connect()
        event = next(ev for ev in self.store.schedules.values() if ev["tenant_id"] == COLLEGE and ev["course_or_dept_code"] == "DBMS")
        self.assertEqual(self.call("DELETE", f"/api/v1/scheduler/events/{event['event_id']}", self.admin, tenant_id=COLLEGE).status_code, 200)
        count = len(self.store.schedules)
        self.send(f"{self.source()['source_id']}/read")
        self.assertEqual((self.store.schedules[event["event_id"]]["status"], len(self.store.schedules)), ("CANCELLED", count))

    def test_stopping_it_leaves_the_classes(self) -> None:
        self.connect()
        self.assertEqual(self.call("DELETE", f"{S}/{self.source()['source_id']}", self.admin).status_code, 200)
        self.assertEqual((self.call("GET", S, self.admin).json()["sources"], len(self.coming())), ([], 2))

    def test_google_sheets_links(self) -> None:
        self.send("look", what="TIMETABLE", given={"kind": "WEB", "url": "https://docs.google.com/spreadsheets/d/abc-123_X/edit?gid=5#gid=5"})
        self.assertEqual(self.asked.call_args[0][0].full_url, "https://docs.google.com/spreadsheets/d/abc-123_X/export?format=xlsx")
        self.asked.side_effect = lambda *a, **k: type("Page", (), {"read": lambda s, n=0: b"<html>sign in", "headers": {"Content-Type": "text/html"}, "close": lambda s: None})()
        res = self.send("look", status=400, what="TIMETABLE", given={"kind": "WEB", "url": "https://docs.google.com/spreadsheets/d/abc/edit"})
        self.assertIn("Anyone with the link", res["detail"])


class TestADatabase(SourcesCase):
    PLACE = {"kind": "MYSQL", "host": "db.example.org", "database": "erp", "user": "reader", "password": "pw-12345"}

    def setUp(self) -> None:
        super().setUp()
        table = source_reader.Table("erp.tt", ["subject", "room_id", "day", "start_time", "end_time"], [["DBMS", 7, "Mon", "09:00", "10:00"]])
        rooms = source_reader.Table("erp.rooms", ["id", "room_no"], [[7, "A101"]])
        self.opened: list = []

        class Fake:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                pass

            def tables(self):
                return [rooms, table]

            def read(self, name, columns):
                whole = {t.name: t for t in (table, rooms)}[name]
                return source_reader.Table(name, columns, [[row[whole.columns.index(c)] for c in columns] for row in whole.rows], 1)

        opened = patch("backend.source_reader.open_database", side_effect=lambda *a, **k: self.opened.append((a, k)) or Fake())
        opened.start()
        self.addCleanup(opened.stop)

    def test_connect_with_a_table_the_room_number_points_to(self) -> None:
        seen = self.send("look", what="TIMETABLE", given=self.PLACE)["tables"][0]
        self.assertEqual((seen["name"], seen["links"]["room_id"]["text"]), ("erp.tt", "room_no"))
        plan = self.plan(table="erp.tt", columns=seen["suggested"], links=seen["links"])
        self.send("connect", name="ERP", given=self.PLACE, plan=plan, every_hours=6)
        self.assertEqual(self.coming(), [("DBMS", "A101")])
        saved = json.dumps(self.store.data_sources)
        self.assertNotIn("pw-12345", saved)
        self.assertNotIn("pw-12345", json.dumps(self.call("GET", S, self.admin).json()))
        self.assertFalse(self.opened[-1][1]["plain"])
        # The same connection for something else, without typing the password again.
        self.send("look", what="ROOMS", given={"kind": "SAVED", "source_id": self.source()["source_id"]})
        self.assertEqual(self.opened[-1][0][4], "pw-12345")

    def test_the_password_survives_a_new_encryption_key(self) -> None:
        self.send("connect", name="ERP", given=self.PLACE, plan=self.plan(table="erp.tt", columns={"course_code": "subject", "room_code": "room_id", "day": "day", "start_time": "start_time", "end_time": "end_time"}), every_hours=6)
        self.assertEqual(self.call("POST", f"/api/v1/vault/{COLLEGE}/rotate-key", self.admin, tenant_id=COLLEGE).status_code, 200)
        self.send(f"{self.source()['source_id']}/read")
        self.assertEqual(self.opened[-1][0][4], "pw-12345")

    def test_an_open_connection_only_on_their_own_server(self) -> None:
        with patch.dict(os.environ, {"DEPLOY_MODE": "onprem"}):
            self.send("look", what="TIMETABLE", given=self.PLACE)
        self.assertTrue(self.opened[-1][1]["plain"])

    def test_an_address_inside_our_network_is_refused(self) -> None:
        address_of = self.send("look", what="TIMETABLE", given=self.PLACE) and self.opened[-1][1]["address_of"]
        for host in ("127.0.0.1", "10.0.0.5", "169.254.169.254"):
            with self.assertRaises(main_mod.PermissionDeniedError):
                address_of(host, 3306)


class TestWho(SourcesCase):
    def test_only_the_admin_of_the_institution(self) -> None:
        self.connect()
        path = f"{S}/{self.source()['source_id']}"
        owner = self.login("MASTER_OWNER", "omnispace-platform", "owner@example.com")
        for who in (self.student, self.teacher, self.manager, owner, self.login("CENTRAL_ADMIN", "apex-coaching")):
            for method, address, body in (("GET", S, None), ("POST", f"{S}/look", {"what": "ROOMS", "given": {"kind": "WEB", "url": "https://a.example/x"}}), ("POST", f"{path}/read", {}), ("DELETE", path, None)):
                self.assertIn(self.call(method, address, who, body).status_code, (403, 404), address)


class TestFromInsideTheCampus(SourcesCase):
    def test_the_program_there_sends_finished_lines(self) -> None:
        made = self.send("connect", name="ERP on campus", given={"kind": "CAMPUS_PROGRAM"}, plan=self.plan(table="", columns={}), every_hours=24)["source"]
        self.assertEqual(made["state"], "WAITING_FOR_DATA")
        key = {"X-Connector-Key": self.call("POST", f"/api/v1/connectors/{COLLEGE}/keys", self.admin, {"label": "ERP", "purpose": "lists"}).json()["key"]}
        row = {"line": 1, "course_code": "DBMS", "room_code": "A101", "day": "Mon", "start_time": "09:00", "end_time": "10:00"}
        path = f"/api/v1/connectors/{COLLEGE}/source-lines"
        res = self.call("POST", path, key, {"source_id": made["source_id"], "lines": [row]})
        self.assertEqual((res.status_code, self.coming(), self.source()["state"]), (200, [("DBMS", "A101")], "OK"), res.text)
        self.assertEqual(self.call("POST", path, key, {"source_id": made["source_id"], "lines": [{**row, "student_name": "Asha"}]}).status_code, 422)
        self.assertEqual(self.call("POST", path, {}, {"source_id": made["source_id"], "lines": [row]}).status_code, 401)
        self.assertEqual(self.call("POST", path.replace(COLLEGE, "apex-coaching"), key, {"source_id": made["source_id"], "lines": [row]}).status_code, 401)

    def test_the_program_runs_without_omnispace(self) -> None:
        import subprocess
        import sys
        import tempfile

        text = self.call("GET", f"{S}/campus-program.py", self.admin).text
        with tempfile.TemporaryDirectory() as folder:
            with open(f"{folder}/omnispace_campus.py", "w") as f:
                f.write(text)
            out = subprocess.run([sys.executable, "omnispace_campus.py", "--help"], cwd=folder, capture_output=True, text=True, timeout=30, env={"PATH": os.environ["PATH"]})
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("--setup", out.stdout)



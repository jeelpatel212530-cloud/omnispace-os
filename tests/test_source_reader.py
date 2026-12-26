"""Reading rooms and timetables from files, sheets and databases as people really keep them."""

import datetime as dt
import io
import unittest

import openpyxl

from backend import source_reader as reader


def sheet(*rows, title="Sheet1", more=()):
    book = openpyxl.Workbook()
    book.active.title = title
    for row in rows:
        book.active.append(row)
    for name, lines in more:
        extra = book.create_sheet(name)
        for row in lines:
            extra.append(row)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def weekly(table, plan=None, rooms=("LH-204", "LAB 2")):
    columns = (plan or {}).pop("columns", None) or reader.guess(table.columns, "TIMETABLE")
    return reader.timetable_lines(table, columns, rooms=rooms, **(plan or {}))[0]


class TestFiles(unittest.TestCase):
    def test_a_simple_list_in_csv_and_excel(self) -> None:
        rows = [["Subject", "Room No.", "Day", "From", "To", "Strength", "Faculty Name"], ["DBMS", "LH-204", "Mon", "9:00", "10:00", 60, "Dr. Rao"]]
        as_csv = "\n".join(",".join(map(str, r)) for r in rows).encode()
        for name, data in (("t.csv", as_csv), ("t.csv", "\ufeff".encode() + as_csv.replace(b",", b";")), ("t.xlsx", sheet(*rows))):
            table = reader.tables_of_file(name, data)[0]
            self.assertEqual(weekly(table), [{
                "line": 2, "course_code": "DBMS", "room_code": "LH-204", "day": "Mon", "start_time": "09:00", "end_time": "10:00", "expected_headcount": "60"}])

    def test_the_heading_is_not_always_the_first_line(self) -> None:
        data = sheet(["Parul University"], ["Timetable, spring"], [], ["Subject", "Room", "Day", "Time"], ["Maths", "LAB 2", "Friday", "2:00 PM - 3:30 PM"])
        line = weekly(reader.tables_of_file("t.xlsx", data)[0])[0]
        self.assertEqual((line["line"], line["start_time"], line["end_time"]), (5, "14:00", "15:30"))

    def test_real_times_and_dates_in_excel(self) -> None:
        data = sheet(["Course", "Hall", "Date", "Start time", "End time"], ["Physics", "LH-204", dt.date(2027, 1, 4), dt.time(9, 30), dt.time(11, 0)])
        line = weekly(reader.tables_of_file("t.xlsx", data)[0])[0]
        self.assertEqual((line["date"], line["start_time"], line["end_time"]), ("2027-01-04", "09:30", "11:00"))

    def test_two_in_the_afternoon_written_as_two(self) -> None:
        def times(*lines, head=("Subject", "Room", "Day", "From", "To")) -> list:
            table = reader.tables_of_file("t.xlsx", sheet(list(head), *([f"C{n}", "LH-204", "Mon", *line] for n, line in enumerate(lines))))[0]
            return [f"{x['start_time']}-{x['end_time']}" for x in weekly(table)]

        nine = (dt.time(9), dt.time(10))
        self.assertEqual(times(nine, (dt.time(2), dt.time(3))), ["09:00-10:00", "14:00-15:00"])  # Excel keeps a typed 2:00 as 02:00
        self.assertEqual(times(("09:00", "10:00"), ("02:00", "03:00"), ("05:30", "07:00")), ["09:00-10:00", "14:00-15:00", "17:30-19:00"])
        self.assertEqual(times(("9.00", "10.00"), ("12.30", "1.25"), ("5.30", "7.30")), ["09:00-10:00", "12:30-13:25", "17:30-19:30"])
        self.assertEqual(times(("09:00-10:00",), ("06:00-07:00",), ("1:00-2:00",), head=("Subject", "Room", "Day", "Time")), ["09:00-10:00", "18:00-19:00", "13:00-14:00"])
        self.assertEqual(times(("06:00", "07:00"), nine), ["06:00-07:00", "09:00-10:00"])  # nothing says that this is a clock of twelve hours
        self.assertEqual(times((dt.time(14), dt.time(15)), (dt.time(2), dt.time(3))), ["14:00-15:00", "02:00-03:00"])  # here it does say 14:00
        self.assertEqual(times(("9:00 AM", "10:00 AM"), ("2:00", "3:00")), ["09:00-10:00", "14:00-15:00"])  # AM once, and then nobody bothered
        self.assertEqual(times(("9:00 AM", "10:00 AM"), ("2:00 AM", "3:00 AM")), ["09:00-10:00", "02:00-03:00"])

    def test_the_grid_people_draw(self) -> None:
        data = sheet(
            ["B.Tech CSE, semester 4"], ["Day", "9:00-10:00", "10:00-11:00", "11:15 - 12:15"],
            ["Monday", "DBMS\nLH-204\nDr. Rao", "", "Maths (LAB 2)"], ["Tue", "Break", "OS LH-204", None],
            title="CSE-4A")
        table = reader.tables_of_file("grid.xlsx", data)[0]
        self.assertTrue(table.grid)
        lines = [(x["course_code"], x["room_code"], x["day"], x["start_time"], x["end_time"]) for x in weekly(table)]
        self.assertEqual(lines, [
            ("DBMS", "LH-204", "Monday", "09:00", "10:00"), ("Maths", "LAB 2", "Monday", "11:15", "12:15"),
            ("OS", "LH-204", "Tue", "10:00", "11:00")])

    def test_a_grid_for_one_room_with_times_down_the_side(self) -> None:
        data = sheet(["", "Mon", "Tue"], ["09:00-10:00", "DBMS", ""], ["10:00-11:00", "", "OS"], title="LH-204")
        lines = [(x["course_code"], x["room_code"], x["day"], x["start_time"]) for x in weekly(reader.tables_of_file("room.xlsx", data)[0])]
        self.assertEqual(lines, [("DBMS", "LH-204", "Mon", "09:00"), ("OS", "LH-204", "Tue", "10:00")])

    def test_all_sheets_of_a_book_are_found_and_the_fitting_one_is_first(self) -> None:
        data = sheet(["Notes"], ["hello"], title="Read me", more=[("Rooms", [["Room", "Building", "Seats"], ["LH-204", "East", 60]]),
                                                                  ("Classes", [["Subject", "Room", "Day", "From", "To"], ["X", "LH-204", "Mon", "9:00", "10:00"]])])
        tables = reader.tables_of_file("all.xlsx", data)
        self.assertEqual([t.name for t in reader.best_first(tables, "TIMETABLE")][0], "Classes")
        self.assertEqual([t.name for t in reader.best_first(tables, "ROOMS")][0], "Rooms")

    def test_two_batches_in_one_cell_are_two_classes(self) -> None:
        def cell(text: str) -> list:
            data = sheet(["Day", "9:00-10:00", "10:00-11:00"], ["Mon", text, ""], title="4A")
            lines = weekly(reader.tables_of_file("w.xlsx", data)[0], rooms=("LAB 1", "LAB 2", "LH-204", "A101", "A102", "204"))
            self.assertEqual({(x["day"], x["start_time"], x["end_time"], x["group"]) for x in lines}, {("Mon", "09:00", "10:00", "4A")})
            return [(x["course_code"], x["room_code"]) for x in lines]

        both = [("B1 DBMS", "LAB 1"), ("B2 OS", "LAB 2")]
        for text in ("B1 DBMS LAB 1\nB2 OS LAB 2", "B1 DBMS (LAB-1) / B2 OS (LAB-2)", "B1 DBMS-LAB1, B2 OS-LAB2", "B1 DBMS LAB 1\nDr. Rao\nB2 OS LAB 2\nDr. Shah", "B1 DBMS\nLAB 1\nDr. Rao\nB2 OS\nLAB 2",
                     "LAB 1 B1 DBMS / LAB 2 B2 OS"):
            self.assertEqual(cell(text), both, text)
        self.assertEqual(cell("DBMS A101/A102"), [("DBMS", "A101"), ("DBMS", "A102")])  # one class in two rooms
        for text in ("DBMS\nLH-204\nDr. Rao", "LH-204\nDBMS", "DBMS LH 204", "DBMS LH-204 LH-204"):
            self.assertEqual(cell(text), [("DBMS", "LH-204")], text)
        self.assertEqual(cell("Library"), [("Library", "")])
        data = sheet(["Day", "9:00-10:00", "10:00-11:00"], ["Mon", "CS 101 LH-204", ""], title="4A")
        self.assertEqual([(x["course_code"], x["room_code"]) for x in weekly(reader.tables_of_file("w.xlsx", data)[0], rooms=("CS101", "LH-204"))], [("CS 101", "LH-204")])

    def test_sheets_that_belong_together(self) -> None:
        def week(course: str) -> list:
            return [["Day", "9:00-10:00", "2:00-3:00"], ["Mon", f"{course} LH-204", "Lab LAB 2"], ["Tue", "", f"{course} LH-204"]]

        tables = reader.tables_of_file("cse.xlsx", sheet(*week("DBMS"), title="CSE 4A", more=[("CSE 4B", week("OS")), ("Notes", [["Remember", "x"], ["a", "b"]])]))
        self.assertEqual([t.name for t in reader.together(tables)], ["CSE 4A", "CSE 4B"])
        lines, notes = reader.lines_together(reader.together(tables), {"course_code": "class", "day": "day", "start_time": "from", "end_time": "to"}, rooms=("LH-204", "LAB 2"))
        self.assertEqual({(x["sheet"], x["group"], x["course_code"], x["room_code"], x["start_time"]) for x in lines if x["day"] == "Mon"}, {
            ("CSE 4A", "CSE 4A", "DBMS", "LH-204", "09:00"), ("CSE 4A", "CSE 4A", "Lab", "LAB 2", "14:00"),
            ("CSE 4B", "CSE 4B", "OS", "LH-204", "09:00"), ("CSE 4B", "CSE 4B", "Lab", "LAB 2", "14:00")})
        self.assertEqual(len(notes), 1)  # said once, not for each sheet

    def test_lists_with_the_same_columns_belong_together_too(self) -> None:
        head = ["Subject", "Room", "From", "To"]
        by_section = reader.tables_of_file("a.xlsx", sheet([*head, "Day"], ["DBMS", "LH-204", "9:00", "10:00", "Mon"], title="CSE 4A", more=[("CSE 4B", [[*head, "Day"], ["OS", "LH-204", "9:00", "10:00", "Tue"]])]))
        columns = reader.guess(by_section[0].columns, "TIMETABLE")
        self.assertEqual([x["group"] for x in reader.lines_together(reader.together(by_section), columns)[0]], ["CSE 4A", "CSE 4B"])
        self.assertEqual(weekly(by_section[1])[0]["group"], "CSE 4B")  # also when only one of them is read
        by_day = reader.tables_of_file("a.xlsx", sheet(head, ["DBMS", "LH-204", "9:00", "10:00"], title="Monday", more=[("Tuesday", [head, ["OS", "LH-204", "9:00", "10:00"]])]))
        columns = reader.guess(by_day[0].columns, "TIMETABLE")
        self.assertEqual([(x["day"], x.get("group")) for x in reader.lines_together(reader.together(by_day), columns)[0]], [("Monday", None), ("Tuesday", None)])
        self.assertEqual(reader.together(reader.tables_of_file("a.xlsx", sheet([*head, "Day"], ["DBMS", "LH-204", "9:00", "10:00", "Mon"]))), [])

    def test_a_week_in_a_file_of_its_own_is_named_after_the_file(self) -> None:
        week = [["Day", "9:00-10:00", "10:00-11:00"], ["Mon", "DBMS LH-204", "OS LAB 2"]]
        plan = {"columns": {"course_code": "class", "day": "day", "start_time": "from", "end_time": "to"}}
        self.assertEqual(weekly(reader.tables_of_file("CSE 4A.xlsx", sheet(*week))[0], dict(plan))[0]["group"], "CSE 4A")
        self.assertEqual(weekly(reader.tables_of_file("CSE.xlsx", sheet(*week, title="CSE 4B"))[0], dict(plan))[0]["group"], "CSE 4B")

    def test_what_cannot_be_read_is_explained(self) -> None:
        for name, data, word in (("old.xls", b"\xd0\xcf\x11\xe0", ".xlsx"), ("a.pdf", b"%PDF-1.4", "Excel"), ("a.xlsx", b"nonsense", "opened"), ("a.csv", b"", "empty")):
            with self.assertRaisesRegex(reader.SourceProblem, word):
                reader.tables_of_file(name, data)


class TestColumns(unittest.TestCase):
    def test_periods_and_day_numbers(self) -> None:
        table = reader.Table("tt", ["subject_code", "room_no", "day_order", "period_no"], [["MA101", "LH-204", 1, 2], ["MA102", "LH-204", 7, 9]])
        plan = {"periods": {"1": ["09:00", "09:50"], "2": ["09:50", "10:40"]}}
        lines = weekly(table, {**plan})
        self.assertEqual((lines[0]["day"], lines[0]["start_time"], lines[0]["end_time"]), ("Monday", "09:50", "10:40"))
        self.assertEqual((lines[1]["day"], lines[1]["start_time"]), ("Sunday", ""))  # no such period: the import says so
        late = weekly(reader.Table("tt", table.columns, [["MA101", "LH-204", 1, 6]]), {"periods": {"6": ["2:00", "2:50"]}})
        self.assertEqual((late[0]["start_time"], late[0]["end_time"]), ("14:00", "14:50"))
        self.assertEqual(weekly(table, {**plan, "first_day_number": "SUNDAY_1"})[0]["day"], "Sunday")
        self.assertEqual(weekly(table, {**plan, "first_day_number": "MONDAY_0"})[0]["day"], "Tuesday")

    def test_a_number_that_points_to_another_table(self) -> None:
        table = reader.Table("lectures", ["course", "room_id", "day", "start_time", "end_time"], [["X", 7, "Mon", dt.timedelta(hours=9), dt.timedelta(hours=10)]])
        lines = weekly(table, {"names": {"room_code": {"7": "LH-204"}}, "columns": {"course_code": "course", "room_code": "room_id", "day": "day", "start_time": "start_time", "end_time": "end_time"}})
        self.assertEqual((lines[0]["room_code"], lines[0]["start_time"]), ("LH-204", "09:00"))

    def test_the_other_table_is_suggested(self) -> None:
        tables = [reader.Table("lecture", ["subject_id", "room_id", "day", "start_time", "end_time"]), reader.Table("rooms", ["id", "room_no", "seats"]),
                  reader.Table("subject", ["subject_id", "subject_name", "credits"])]
        self.assertEqual(reader.links(tables[0], tables), {
            "room_id": {"table": "rooms", "key": "id", "text": "room_no"}, "subject_id": {"table": "subject", "key": "subject_id", "text": "subject_name"}})

    def test_one_moment_for_start_and_end(self) -> None:
        table = reader.Table("ev", ["title", "venue", "starts_at", "ends_at"], [["Guest talk", "LH-204", dt.datetime(2027, 1, 5, 15, 0), dt.datetime(2027, 1, 5, 16, 30)]])
        line = weekly(table)[0]
        self.assertEqual((line["date"], line["start_time"], line["end_time"]), ("2027-01-05", "15:00", "16:30"))

    def test_personal_columns_are_never_suggested_or_taken(self) -> None:
        table = reader.Table("tt", ["student_name", "room", "day", "from", "to", "faculty_email"], [["Asha", "LH-204", "Mon", "9:00", "10:00", "a@b.c"]])
        self.assertNotIn("student_name", reader.guess(table.columns, "TIMETABLE").values())
        for column in ("student_name", "faculty_email", "Faculty Name", "mobile no", "RollNo"):
            with self.assertRaisesRegex(reader.SourceProblem, "personal"):
                reader.check_columns({"course_code": column}, [column])
        reader.check_columns({"name": "Room Name", "code": "Room No"}, ["Room Name", "Room No"])  # about a room, not a person

    def test_a_column_that_is_not_there(self) -> None:
        with self.assertRaisesRegex(reader.SourceProblem, "no column 'x; DROP TABLE y'"):
            reader.check_columns({"course_code": "x; DROP TABLE y"}, ["subject"])

    def test_rooms(self) -> None:
        table = reader.Table("rooms", ["Room No", "Room Name", "Block", "Floor", "Seating Capacity", "Type"], [["LH-204", "Big hall", "East", "2nd Floor", 120.0, "Lecture Hall"], ["G-01", "", "East", "Ground", "", "Lab"]])
        lines = reader.room_lines(table, reader.guess(table.columns, "ROOMS"))
        self.assertEqual(lines[0], {"line": 2, "code": "LH-204", "name": "Big hall", "building": "East", "floor": 2, "capacity": 120, "type": "lecture_hall"})
        self.assertEqual((lines[1]["floor"], lines[1]["capacity"], lines[1]["type"]), (0, None, "lab"))

    def test_the_same_room_written_in_another_way(self) -> None:
        for one, other in (("A-101", "A101"), ("a 101", "A101"), ("LH.204", "LH-204"), ("Room 12", "12"), ("Rm. No. 12", "12"), ("LAB-2", "Lab 2"), ("1.11", "1-11"), ("B/1/11", "B1-11")):
            self.assertEqual(reader.plain_code(one), reader.plain_code(other), one)
        for one, other in (("1-11", "11-1"), ("A101", "A102"), ("A1-01", "A10-1"), ("101", "A101")):
            self.assertNotEqual(reader.plain_code(one), reader.plain_code(other), one)
        data = sheet(["Day", "9:00-10:00", "10:00-11:00"], ["Mon", "DBMS (LH 204)", "Maths\nlab-2"], ["Tue", "CS 101 LH-204", "A 1010 class"], title="4A")
        lines = weekly(reader.tables_of_file("w.xlsx", data)[0], rooms=("LH-204", "LAB 2", "A101"))
        self.assertEqual([(x["course_code"], x["room_code"]) for x in lines], [("DBMS", "LH-204"), ("Maths", "LAB 2"), ("CS 101", "LH-204"), ("A 1010 class", "")])

    def test_floors_as_people_write_them(self) -> None:
        def floor(text) -> object:
            line = reader.room_lines(reader.Table("rooms", ["Room No", "Floor"], [["X", text]]), {"code": "Room No", "floor": "Floor"})[0]
            return line.get("floor_text", line["floor"])

        for text, level in (("Ground", 0), ("ground floor", 0), ("G", 0), ("GF", 0), ("G.F.", 0), (0, 0), ("1", 1), (1.0, 1), ("1st", 1), ("First Floor", 1), ("FF", 1), ("I", 1), ("II Floor", 2),
                            ("Second", 2), ("SF", 2), ("2nd floor", 2), ("Floor 3", 3), ("F3", 3), ("Third Floor", 3), ("IV", 4), ("tenth", 10), ("12", 12), ("", None),
                            ("Basement", "Basement"), ("-1", "-1"), ("Lower ground", "Lower ground"), ("Mezzanine", "Mezzanine"), ("1 and 2", "1 and 2")):
            self.assertEqual(floor(text), level, text)

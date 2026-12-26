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
        self.assertEqual((lines[1]["floor"], lines[1]["capacity"], lines[1]["type"]), (1, None, "wet_lab"))

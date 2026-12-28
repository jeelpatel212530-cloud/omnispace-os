"""A small Excel file can be made so that opening it takes all the memory of the server. It is refused before it is opened, or read by a program of its own."""

import datetime as dt
import io

import time
import unittest
import zipfile

import openpyxl

from backend import deps, file_reading, source_reader
from tests.campus_case import CampusCase


def book(*rows: list, merged: str = "", far: str = "") -> bytes:
    made = openpyxl.Workbook()
    for row in rows:
        made.active.append(row)
    if far:
        made.active[far] = "x"
    if merged:
        made.active.merge_cells("A1:B1")
    out = io.BytesIO()
    made.save(out)
    return changed(out.getvalue(), b'ref="A1:B1"', f'ref="{merged}"'.encode()) if merged else out.getvalue()


def changed(data: bytes, old: bytes, new: bytes, only: str = "xl/worksheets/sheet1.xml") -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as before, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as after:
        for part in before.namelist():
            text = before.read(part)
            after.writestr(part, text.replace(old, new) if part == only else text)
    return out.getvalue()


class TestExcel(unittest.TestCase):
    def refused(self, data: bytes, why: str) -> None:
        begun = time.monotonic()
        with self.assertRaisesRegex(source_reader.SourceProblem, why):
            source_reader.tables_of_file("t.xlsx", data)
        self.assertLess(time.monotonic() - begun, 3)

    def test_a_merged_cell_as_large_as_the_whole_sheet(self) -> None:
        data = book(["Subject", "Room"], ["Maths", "A101"], merged="A1:XFD1048576")
        self.assertLess(len(data), 10_000)
        self.refused(data, "Merged cells")

    def test_one_cell_far_away(self) -> None:
        self.refused(book(["Subject", "Room"], far="GR49999"), "too large")

    def test_too_many_lines_are_noticed_before_it_is_opened(self) -> None:
        many = b"<row/>" * (source_reader.MOST_ROWS + 1)
        self.refused(changed(book(["a"]), b"</sheetData>", many + b"</sheetData>"), "more than 50,000 lines")

    def test_much_after_unpacking(self) -> None:
        self.refused(changed(book(["a"]), b"</worksheet>", b" " * 16_000_000 + b"</worksheet>"), "too large")

    def test_a_long_timetable_is_still_read(self) -> None:
        rows = [["Subject", "Room", "Day", "From", "To"]] + [[f"C{n}", "A101", "Mon", "9:00", "10:00"] for n in range(5_000)]
        self.assertEqual(len(source_reader.tables_of_file("t.xlsx", book(*rows))[0].rows), 5_000)


class TestReadApart(CampusCase):
    ROWS = (["Course", "Hall", "Date", "From", "Length", "Seats", "Share", "Sure"],
            ["Physics", None, dt.datetime(2027, 1, 4, 9, 30), dt.time(9, 30), dt.timedelta(hours=1, minutes=30), 60, 0.5, True])

    def test_every_kind_of_value_arrives_as_it_was(self) -> None:
        data = book(*self.ROWS)
        self.assertEqual(file_reading.read_excel(data), source_reader.read_excel_here(data))

    def test_the_server_uses_it_and_says_what_is_wrong(self) -> None:
        self.assertIs(source_reader.read_excel, file_reading.read_excel)
        with self.assertRaisesRegex(source_reader.SourceProblem, "could not be opened"):
            source_reader.tables_of_file("t.xlsx", b"PK nothing")

    def test_only_a_few_at_the_same_time(self) -> None:
        for _ in range(file_reading.READERS):
            self.assertTrue(file_reading.free_readers.acquire(blocking=False))
            self.addCleanup(file_reading.free_readers.release)
        with self.assertRaisesRegex(deps.ConflictError, "Other files are being read"):
            file_reading.read_excel(book(*self.ROWS))


if __name__ == "__main__":
    unittest.main()

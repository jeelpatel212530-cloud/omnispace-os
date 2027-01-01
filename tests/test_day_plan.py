"""Shifts and breaks, classes past midnight, and dates however a file writes them."""

from __future__ import annotations

from datetime import date, timedelta

from backend.core import campus_timezone, parse_iso
from backend.source_reader import DAY_FIRST, MONTH_FIRST, read_the_dates
from tests.campus_case import COLLEGE
from tests.test_csv_timetable import HEAD, CsvCase

PLAN = "/api/v1/scheduler/day-plan"
MORNING = {"name": "Morning", "start": "07:00", "end": "12:00"}
NIGHT = {"name": "Night", "start": "21:00", "end": "05:00"}


def pause(name: str, start: str, end: str, shift: str = "") -> dict:
    return {"name": name, "start": start, "end": end, "shift": shift}


class TestThePlanOfADay(CsvCase):
    def save(self, shifts: list, breaks: list, status: int = 200, who: dict | None = None) -> dict:
        res = self.call("PUT", PLAN, who or self.admin, {"tenant_id": COLLEGE, "role": "", "shifts": shifts, "breaks": breaks})
        self.assertEqual(res.status_code, status, res.text)
        return res.json()

    def test_everybody_sees_what_the_admin_has_saved(self) -> None:
        self.assertEqual(self.state(self.student)["active_org"].get("day_plan"), None)
        self.save([NIGHT, MORNING], [pause("Supper", "00:30", "01:00", "night"), pause("Tea", "10:00", "10:15")])
        plan = self.state(self.student)["active_org"]["day_plan"]
        self.assertEqual([s["name"] for s in plan["shifts"]], ["Morning", "Night"])
        self.assertEqual([(b["name"], b["shift"]) for b in plan["breaks"]], [("Supper", "Night"), ("Tea", "")])

    def test_only_who_looks_after_the_timetable(self) -> None:
        for who in (self.student, self.teacher):
            self.save([], [], 403, who)
        self.save([MORNING], [], who=self.manager)

    def test_what_cannot_be(self) -> None:
        for shifts, breaks, words in (
            ([MORNING, {**NIGHT, "name": "morning"}], [], "same name"),
            ([{**MORNING, "end": "07:00"}], [], "ends when it begins"),
            ([{**MORNING, "end": "06:00"}], [], "23 hours long"),
            ([{**MORNING, "start": "25:00"}], [], "not a time"),
            ([{**MORNING, "name": " "}], [], "a name"),
            ([], [pause("Tea", "10:00", "10:15", "Morning")], "not there any more"),
            ([MORNING], [pause("Lunch", "11:50", "12:20", "Morning")], "not inside the shift"),
            ([NIGHT], [pause("Supper", "05:00", "05:30", "Night")], "not inside the shift"),
            ([], [pause("Tea", "10:00", "10:15"), pause("Prayer", "10:10", "10:30")], "at the same time"),
            ([], [pause("Late", "23:45", "00:15"), pause("Early", "00:00", "00:20")], "at the same time"),
            ([], [pause(f"B{n}", f"{n % 24:02d}:{n // 24:02d}", f"{n % 24:02d}:{n // 24 + 1:02d}") for n in range(31)], "at most"),
        ):
            self.assertIn(words, self.save(shifts, breaks, 400)["detail"])
        self.assertEqual(self.store.organizations[COLLEGE].get("day_plan"), None)

    def test_two_shifts_may_have_their_breaks_at_the_same_time(self) -> None:
        self.save([MORNING, {"name": "Noon", "start": "11:00", "end": "17:00"}], [pause("Tea", "11:15", "11:30", "Morning"), pause("Tea", "11:15", "11:30", "Noon")])

    def test_classes_that_run_into_a_break_are_named_and_stay(self) -> None:
        self.add("LAB,A101,Monday,09:00,11:00,20", "OS,A102,Monday,10:15,11:00,20", "NIGHT,A103,Monday,23:00,01:30,20")
        found = self.save([MORNING, NIGHT], [pause("Tea", "10:00", "10:15"), pause("Supper", "00:30", "01:00", "Night")])["run_into"]
        self.assertEqual([(c["title"], c["break"], c["start"], c["end"], c["days"]) for c in found],
                         [("LAB", "Tea", "09:00", "11:00", ["Monday"]), ("NIGHT", "Supper", "23:00", "01:30", ["Monday"])])
        self.assertTrue(all(ev["status"] == "ACTIVE" for ev in self.rows()))

    # ---- past midnight ----
    def test_a_class_past_midnight_ends_on_the_next_day(self) -> None:
        self.add("NIGHT,A101,Monday,22:00,01:00,20", "LATE,A102,Monday,22:00,24:00,20", "LAST,A103,Monday,23:00,00:00,20")
        zone = campus_timezone(self.store.organizations[COLLEGE])
        for ev in self.rows():
            start, end = (parse_iso(ev[k]).astimezone(zone) for k in ("start_time", "end_time"))
            self.assertEqual((start.weekday(), end.weekday()), (0, 1))
            self.assertEqual(end - start, timedelta(hours={"NIGHT": 3, "LATE": 2, "LAST": 1}[ev["course_or_dept_code"]]))
        again = self.result("NIGHT,A101,Monday,22:00,01:00,20", "LATE,A102,Monday,22:00,24:00,20", "LAST,A103,Monday,23:00,00:00,20")
        self.assertEqual((again["classes_to_add"], again["classes_to_cancel"]), (0, 0))

    def test_a_wrong_end_is_no_night(self) -> None:
        for times in ("11:00,10:00", "09:00,09:00", "24:00,01:00", "22:00,24:30", "08:00,00:30"):
            res = self.result(f"OS,A101,Monday,{times},20")
            self.assertEqual((res["classes_to_add"], len(res["anomalies_flagged"])), (0, 1), times)

    # ---- dates ----
    def test_dates_as_people_write_them(self) -> None:
        day = self.monday
        for text in (f"{day:%d/%m/%Y}", f"{day:%d-%m-%Y}", f"{day:%d.%m.%y}", f"{day.day} {day:%b %Y}", f"{day:%d %B %Y}", f"{day:%d-%b-%y}"):
            res = self.result(f"OS,A101,{text},09:00,10:00,20", head=HEAD.replace("day", "date"))
            self.assertEqual((res["classes_to_add"], res["anomalies_flagged"]), (1, []), text)


def read(*texts: str) -> tuple[list[str], list[str]]:
    lines = [{"date": t} for t in texts]
    notes = read_the_dates(lines)
    return [line["date"] for line in lines], notes


def test_one_list_has_one_way_of_writing() -> None:
    assert read("05/01/2027") == (["2027-01-05"], [DAY_FIRST.format(day="05/01/2027 is 5 January 2027")])
    assert read("05/01/2027", "25/01/2027") == (["2027-01-05", "2027-01-25"], [])
    assert read("01/05/2027", "01/25/2027") == (["2027-01-05", "2027-01-25"], [MONTH_FIRST])
    assert read("25/01/2027", "01/25/2027")[0] == ["2027-01-25", "01/25/2027"]  # it contradicts itself: the second is refused later
    assert read("30/02/2027", "soon", "", "2027-02-30") == (["30/02/2027", "soon", "", "2027-02-30"], [])
    assert read("Jan 5, 2027", "2027-01-05 00:00:00", "07/07/27") == (["2027-01-05", "2027-01-05", "2027-07-07"], [])
    assert read(date(2028, 2, 29).strftime("%d/%m/%Y"))[0] == ["2028-02-29"]

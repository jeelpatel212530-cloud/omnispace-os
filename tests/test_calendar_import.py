"""Calendar files from universities: read exactly, or listed with the reason."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import backend.main as main_mod
from backend.core import campus_timezone, parse_iso
from tests.campus_case import COLLEGE, CampusCase

IMPORT = "/api/v1/connectors/calendar/ics-import"
IST = campus_timezone()


class CalendarCase(CampusCase):
    def setUp(self) -> None:
        super().setUp()
        today = datetime.now(IST).date()
        self.monday = today + timedelta(days=14 - today.weekday())

    def day(self, offset: int) -> str:
        return (self.monday + timedelta(days=offset)).strftime("%Y%m%d")

    @staticmethod
    def event(*lines: str, uid: str = "u1", room: str = "A101", name: str = "Physics") -> str:
        return "\r\n".join(("BEGIN:VEVENT", f"UID:{uid}", f"SUMMARY:{name}", f"LOCATION:{room}", *lines, "END:VEVENT"))

    @staticmethod
    def file(*events: str, method: str = "") -> str:
        head = ["BEGIN:VCALENDAR", "VERSION:2.0"] + ([f"METHOD:{method}"] if method else [])
        return "\r\n".join((*head, *events, "END:VCALENDAR"))

    def send(self, *events: str, who: dict | None = None, method: str = ""):
        return self.post(IMPORT, who or self.admin, ics_text=self.file(*events, method=method))

    def imported(self, *events: str, **how) -> dict:
        res = self.send(*events, **how)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def rows(self) -> list:
        return sorted((e for e in self.store.schedules.values() if e["tenant_id"] == COLLEGE and e["status"] == "ACTIVE"),
                      key=lambda e: e["start_time"])

    def times(self) -> list[str]:
        """Active classes in campus time, as day offset from the first Monday and clock times."""
        out = []
        for ev in self.rows():
            start, end = parse_iso(ev["start_time"]).astimezone(IST), parse_iso(ev["end_time"]).astimezone(IST)
            out.append(f"{(start.date() - self.monday).days}: {start:%H:%M}-{end:%H:%M}")
        return out

    def reason(self, *lines: str, **how) -> str:
        """Import one event that must not be imported, and return the reason given."""
        res = self.imported(self.event(*lines, **how))
        self.assertEqual((res["imported"], self.rows()), (0, []), lines)
        return res["unmapped_events"][0]["reason"]


class TestTimes(CalendarCase):
    def test_time_zones(self) -> None:
        nine = f"{self.day(0)}T090000"
        for start in (f"DTSTART;TZID=Asia/Kolkata:{nine}", f"DTSTART:{nine}", f"DTSTART:{self.day(0)}T033000Z",
                      f'DTSTART;TZID="Asia/Kolkata":{nine}', f"DTSTART;TZID=Asia/Dubai:{self.day(0)}T073000"):
            self.imported(self.event(start, "DURATION:PT1H"))
            self.assertEqual(self.times(), ["0: 09:00-10:00"], start)

    def test_a_zone_described_in_the_file_itself(self) -> None:
        zone = "\r\n".join(("BEGIN:VTIMEZONE", "TZID:India Standard Time", "BEGIN:STANDARD", "DTSTART:16010101T000000",
                            "TZOFFSETFROM:+0530", "TZOFFSETTO:+0530", "END:STANDARD", "END:VTIMEZONE"))
        event = self.event(f"DTSTART;TZID=India Standard Time:{self.day(0)}T090000", "DURATION:PT1H")
        self.imported(zone, event)
        self.assertEqual(self.times(), ["0: 09:00-10:00"])

    def test_an_unknown_zone_is_not_guessed(self) -> None:
        self.assertIn("Mars/Base", self.reason(f"DTSTART;TZID=Mars/Base:{self.day(0)}T090000", "DURATION:PT1H"))

    def test_ends_and_lengths(self) -> None:
        start = f"DTSTART:{self.day(0)}T090000"
        for end, expected in ((f"DTEND:{self.day(0)}T120000", "0: 09:00-12:00"), ("DURATION:PT3H", "0: 09:00-12:00"),
                              ("DURATION:PT1H30M", "0: 09:00-10:30"), ("DURATION:P1D", "0: 09:00-09:00")):
            self.imported(self.event(start, end))
            self.assertEqual(self.times(), [expected])

    def test_all_day_events_are_campus_days(self) -> None:
        self.imported(self.event(f"DTSTART;VALUE=DATE:{self.day(0)}"))
        row = self.rows()[0]
        midnight = datetime.combine(self.monday, datetime.min.time(), tzinfo=IST)
        self.assertEqual((parse_iso(row["start_time"]), parse_iso(row["end_time"])), (midnight, midnight + timedelta(days=1)))
        self.imported(self.event(f"DTSTART;VALUE=DATE:{self.day(0)}", f"DTEND;VALUE=DATE:{self.day(3)}"))
        self.assertEqual(parse_iso(self.rows()[0]["end_time"]), midnight + timedelta(days=3))

    def test_what_cannot_be_understood_is_listed_not_guessed(self) -> None:
        nine = f"DTSTART:{self.day(0)}T090000"
        for lines, word in ((("DURATION:PT1H",), "start"), (("DTSTART:tomorrow", "DURATION:PT1H"), "tomorrow"), ((nine,), "end"),
                            ((nine, f"DTEND:{self.day(0)}T080000"), "end"), ((nine, "DURATION:3 hours"), "3 hours"),
                            ((nine, "DURATION:-PT1H"), "end")):
            self.assertIn(word, self.reason(*lines), lines)

    def test_a_reminder_does_not_rename_the_class(self) -> None:
        self.imported(self.event(f"DTSTART:{self.day(0)}T090000", "DURATION:PT1H", "BEGIN:VALARM", "SUMMARY:Reminder",
                                 "TRIGGER:-PT15M", "DURATION:PT5M", "END:VALARM"))
        self.assertEqual((self.rows()[0]["title"], self.times()), ("Physics", ["0: 09:00-10:00"]))

    def test_folded_and_escaped_text(self) -> None:
        self.imported(self.event(f"DTSTART:{self.day(0)}T090000", "DURATION:PT1H", name="Physics\\, Optics\\; Lab\r\n  Two \\\\ B"))
        self.assertEqual(self.rows()[0]["title"], "Physics, Optics; Lab Two \\ B")


class TestRepeats(CalendarCase):
    def repeat(self, rule: str, *lines: str, start: str | None = None) -> list[str]:
        for ev in self.rows():
            self.store.schedules = {k: v for k, v in self.store.schedules.items() if k != ev["event_id"]}
        start = start or f"DTSTART;TZID=Asia/Kolkata:{self.day(0)}T090000"
        self.imported(self.event(start, "DURATION:PT1H", f"RRULE:{rule}", *lines))
        return [t.split(":")[0] for t in self.times()]

    def test_the_forms_universities_export(self) -> None:
        until = f"{self.day(9)}T033000Z"
        for rule, days in (
            ("FREQ=WEEKLY;COUNT=5", [0, 7, 14, 21, 28]),
            ("FREQ=WEEKLY;BYDAY=MO,WE,FR;COUNT=5", [0, 2, 4, 7, 9]),
            (f"FREQ=WEEKLY;WKST=SU;UNTIL={until};BYDAY=MO,WE", [0, 2, 7, 9]),
            (f"FREQ=WEEKLY;UNTIL={self.day(8)};BYDAY=MO,TU", [0, 1, 7, 8]),
            ("FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,TH;COUNT=4", [0, 3, 14, 17]),
            ("FREQ=DAILY;COUNT=3", [0, 1, 2]),
            ("FREQ=DAILY;INTERVAL=2;COUNT=3", [0, 2, 4]),
            ("FREQ=DAILY;BYDAY=MO,TU,WE,TH,FR;COUNT=7", [0, 1, 2, 3, 4, 7, 8]),
        ):
            self.assertEqual(self.repeat(rule), [str(d) for d in days], rule)

    def test_the_first_day_of_the_week_matters_every_second_week(self) -> None:
        sunday = f"DTSTART:{self.day(6)}T090000"
        self.assertEqual(self.repeat("FREQ=WEEKLY;INTERVAL=2;BYDAY=SU,MO;COUNT=3;WKST=MO", start=sunday), ["6", "14", "20"])
        self.assertEqual(self.repeat("FREQ=WEEKLY;INTERVAL=2;BYDAY=SU,MO;COUNT=3;WKST=SU", start=sunday), ["6", "7", "20"])

    def test_left_out_and_extra_dates(self) -> None:
        skipped = f"EXDATE;TZID=Asia/Kolkata:{self.day(7)}T090000,{self.day(14)}T090000"
        self.assertEqual(self.repeat("FREQ=WEEKLY;COUNT=4", skipped), ["0", "21"])
        self.assertEqual(self.repeat("FREQ=WEEKLY;COUNT=3", f"EXDATE;VALUE=DATE:{self.day(7)}"), ["0", "14"])
        self.assertEqual(self.repeat("FREQ=WEEKLY;COUNT=2", f"RDATE;TZID=Asia/Kolkata:{self.day(3)}T140000"), ["0", "3", "7"])

    def test_one_changed_and_one_cancelled_date(self) -> None:
        series = self.event(f"DTSTART;TZID=Asia/Kolkata:{self.day(0)}T090000", "DURATION:PT1H", "RRULE:FREQ=WEEKLY;COUNT=4")
        moved = self.event(f"RECURRENCE-ID;TZID=Asia/Kolkata:{self.day(7)}T090000", f"DTSTART;TZID=Asia/Kolkata:{self.day(8)}T140000",
                           "DURATION:PT2H", room="A102")
        dropped = self.event(f"RECURRENCE-ID:{self.day(14)}T033000Z", f"DTSTART:{self.day(14)}T033000Z", "STATUS:CANCELLED")
        for events in ((series, moved, dropped), (dropped, moved, series)):
            self.imported(*events)
            self.assertEqual(self.times(), ["0: 09:00-10:00", "8: 14:00-16:00", "21: 09:00-10:00"])
            self.assertEqual([ev["space_id"] for ev in self.rows()], ["A101", "A102", "A101"])

    def test_a_later_file_can_cancel_one_date_or_everything(self) -> None:
        series = self.event(f"DTSTART;TZID=Asia/Kolkata:{self.day(0)}T090000", "DURATION:PT1H", "RRULE:FREQ=WEEKLY;COUNT=3")
        self.imported(series)
        one = self.event(f"RECURRENCE-ID;TZID=Asia/Kolkata:{self.day(7)}T090000", f"DTSTART;TZID=Asia/Kolkata:{self.day(7)}T090000",
                         "DURATION:PT1H")
        self.assertEqual(self.imported(one, method="CANCEL")["cancelled"], 1)
        self.assertEqual(self.times(), ["0: 09:00-10:00", "14: 09:00-10:00"])
        self.assertEqual(self.imported("BEGIN:VEVENT\r\nUID:u1\r\nEND:VEVENT", method="CANCEL")["cancelled"], 2)
        self.assertEqual(self.rows(), [])

    def test_a_shorter_series_cancels_the_dates_that_are_gone(self) -> None:
        start = f"DTSTART:{self.day(0)}T090000"
        self.imported(self.event(start, "DURATION:PT1H", "RRULE:FREQ=WEEKLY;COUNT=4"))
        res = self.imported(self.event(start, "DURATION:PT1H", "RRULE:FREQ=WEEKLY;COUNT=2"))
        self.assertEqual((res["imported"], res["updated"], res["cancelled"], len(self.rows())), (0, 2, 2, 2))

    def test_an_endless_series_stops_at_a_sensible_date(self) -> None:
        self.assertIn(len(self.repeat("FREQ=WEEKLY")), range(50, 60))

    def test_other_repeats_are_listed_not_guessed(self) -> None:
        start = (f"DTSTART:{self.day(0)}T090000", "DURATION:PT1H")
        for rule, word in (("FREQ=MONTHLY;COUNT=3", "monthly"), ("FREQ=WEEKLY;BYSETPOS=1;BYDAY=MO", "BYSETPOS"), ("FREQ=WEEKLY;BYDAY=1MO", "1MO"),
                           ("FREQ=WEEKLY;COUNT=zero", "zero"), ("WEEKLY", "repeat"), ("FREQ=WEEKLY;BYDAY=TU", "first date")):
            self.assertIn(word, self.reason(*start, f"RRULE:{rule}"), rule)
        later = self.event(f"RECURRENCE-ID;RANGE=THISANDFUTURE:{self.day(7)}T090000", *start)
        self.assertIn("all later dates", self.imported(later)["unmapped_events"][0]["reason"])


class TestRooms(CalendarCase):
    def slot(self, hour: int = 9) -> tuple:
        return f"DTSTART:{self.day(0)}T{hour:02d}0000", "DURATION:PT1H"

    def test_only_an_exact_room_matches(self) -> None:
        self.add_room("LAB-12", "sci", 30)
        for place in ("A101", "a101", "Room A101", "Arts Block - A101", "A101 - Room A101", "A101\\, Arts Block", "Arts Block (A101)"):
            self.imported(self.event(*self.slot(), room=place))
            self.assertEqual([ev["space_id"] for ev in self.rows()], ["A101"], place)
            self.store.schedules = {}
        for place, word in (("Room", "Room"), ("LAB", "LAB"), ("LAB-1", "LAB-1"), ("A1011", "A1011"), ("", "which room"), ("A101, A102", "more than one")):
            self.assertIn(word, self.reason(*self.slot(), room=place), place)

    def test_a_series_without_a_room_is_listed_once(self) -> None:
        res = self.imported(self.event(*self.slot(), "RRULE:FREQ=WEEKLY;COUNT=5", room="Nowhere"))
        self.assertEqual([e["times"] for e in res["unmapped_events"]], [5])

    def test_a_course_with_the_name_of_a_room_is_not_a_room(self) -> None:
        self.assertIn("which room", self.reason(*self.slot(), room="", name="A101"))

    def test_overlapping_classes_are_reported(self) -> None:
        self.imported(self.event(*self.slot(9), uid="a", name="Physics"))
        weekly = self.event(f"DTSTART:{self.day(0)}T093000", "DURATION:PT1H", "RRULE:FREQ=WEEKLY;COUNT=2", uid="b", name="Chemistry")
        res = self.imported(weekly, self.event(*self.slot(10), uid="c", room="A102"))
        self.assertEqual(res["imported"], 3)
        clash = res["overlaps"][0]
        self.assertEqual((len(res["overlaps"]), clash["room_code"], clash["classes"], clash["times"]), (1, "A101", ["Physics", "Chemistry"], 1))


class TestFiles(CalendarCase):
    def slot(self) -> tuple:
        return f"DTSTART:{self.day(0)}T090000", "DURATION:PT1H"

    def test_the_same_file_twice_gives_no_duplicates(self) -> None:
        events = (self.event(*self.slot(), "RRULE:FREQ=WEEKLY;COUNT=3"), self.event(*self.slot(), uid="u2", room="A102"))
        self.assertEqual(self.imported(*events)["imported"], 4)
        res = self.imported(*events)
        self.assertEqual((res["imported"], res["cancelled"], len(self.rows())), (0, 0, 4))

    def test_a_series_saved_as_one_wrong_class_by_the_older_version_is_corrected(self) -> None:
        old = self.add_class("A101", 60 * 24 * 14, 60 * 24 * 14 + 60, ics_uid="u1")
        self.imported(self.event(*self.slot(), "RRULE:FREQ=WEEKLY;COUNT=2"))
        self.assertEqual(self.times(), ["0: 09:00-10:00", "7: 09:00-10:00"])
        self.assertEqual(self.rows()[0]["event_id"], old)

    def test_something_else_is_not_a_calendar(self) -> None:
        for text in ("course,room\nPhysics,A101", "<html>Sign in</html>", self.file(self.event(*self.slot()))[:-20]):
            self.refused(self.post(IMPORT, self.admin, ics_text=text), 400, "calendar")
        self.assertEqual(self.rows(), [])

    def test_the_apps_own_export_can_be_imported_back(self) -> None:
        self.post("/api/v1/scheduler/book", self.teacher, course_code="PHY-1", title="Guest, lecture", min_capacity=20,
                  preferred_space_id="A101", start_time=self.at(60).isoformat(), end_time=self.at(120).isoformat())
        self.imported(self.event(*self.slot(), "RRULE:FREQ=WEEKLY;COUNT=3", room="A102"))
        before = [(ev["title"], ev["course_or_dept_code"], ev["space_id"], ev["start_time"]) for ev in self.rows()]
        text = self.call("GET", "/api/v1/connectors/calendar/export.ics", self.admin, tenant_id=COLLEGE).text
        res = self.post(IMPORT, self.admin, ics_text=text).json()
        self.assertEqual((res["imported"], res["unmapped_events"], res["overlaps"]), (0, [], []))
        self.assertEqual([(ev["title"], ev["course_or_dept_code"], ev["space_id"], ev["start_time"]) for ev in self.rows()], before)
        self.imported(self.event(*self.slot(), "RRULE:FREQ=WEEKLY;COUNT=3", room="A102"))
        self.assertEqual(len(self.rows()), 4)

    def test_a_class_released_or_cancelled_here_stays_so_until_the_calendar_moves_it(self) -> None:
        now = datetime.now(timezone.utc)
        start, later = now - timedelta(minutes=30), now + timedelta(days=1)
        event = self.event(f"DTSTART:{start:%Y%m%dT%H%M%SZ}", "DURATION:PT2H")
        self.imported(event)
        self.qr(self.teacher, "A101", "EARLY_RELEASE")
        self.imported(event)
        self.assertEqual(self.rows(), [])
        self.imported(self.event(f"DTSTART:{later:%Y%m%dT%H%M%SZ}", "DURATION:PT2H"))
        self.assertEqual(len(self.rows()), 1)

    def test_personal_details_are_left_out(self) -> None:
        res = self.imported(self.event(*self.slot(), "ORGANIZER;CN=Dr. Rao:mailto:rao@example.com", 'ATTENDEE;CN="Das; K":mailto:k@example.com',
                                       name="Physics rao@example.com"))
        self.assertEqual((res["pii_properties_dropped"], res["inline_pii_redactions"]), (2, 1))
        self.assertNotIn("rao", str(self.rows()))

    def test_two_events_with_one_id(self) -> None:
        old = self.event(*self.slot(), "SEQUENCE:1", name="Old")
        new = self.event(*self.slot(), "SEQUENCE:2", name="New")
        self.imported(new, old)
        self.assertEqual([ev["title"] for ev in self.rows()], ["New"])
        res = self.imported(self.event(*self.slot(), uid="x"), self.event(f"DTSTART:{self.day(1)}T090000", "DURATION:PT1H", uid="x"))
        self.assertIn("same ID", res["unmapped_events"][0]["reason"])


class TestWhoMayImport(CalendarCase):
    def slot(self, day: int = 0) -> tuple:
        return f"DTSTART:{self.day(day)}T090000", "DURATION:PT1H"

    def test_a_teacher_changes_only_their_own_classes(self) -> None:
        self.imported(self.event(*self.slot()), who=self.manager)
        self.imported(self.event(*self.slot(), uid="mine", room="A102"), who=self.teacher)
        for change in (self.event(*self.slot(1)), self.event(*self.slot(), "STATUS:CANCELLED")):
            res = self.imported(change, who=self.teacher)
            self.assertIn("somebody else", res["unmapped_events"][0]["reason"])
        self.assertEqual(self.times(), ["0: 09:00-10:00", "0: 09:00-10:00"])
        self.assertEqual(self.imported(self.event(*self.slot(), "STATUS:CANCELLED", uid="mine"), who=self.teacher)["cancelled"], 1)
        self.assertEqual(self.imported(self.event(*self.slot(), "STATUS:CANCELLED"), who=self.manager)["cancelled"], 1)

    def test_a_teacher_cannot_take_a_room_that_is_taken(self) -> None:
        self.imported(self.event(*self.slot(), name="Economics"))
        res = self.imported(self.event(*self.slot(), uid="mine"), who=self.teacher)
        self.assertIn("Economics", res["unmapped_events"][0]["reason"])
        self.assertEqual(len(self.rows()), 1)

    def test_students_cannot_import(self) -> None:
        self.assertEqual(self.send(self.event(*self.slot()), who=self.student).status_code, 403)


class TestCalendarSpeed(CalendarCase):
    def test_a_whole_timetable_imports_quickly(self) -> None:
        import time

        events = [self.event(f"DTSTART:{self.day(n % 5)}T{8 + n % 9:02d}0000", "DURATION:PT1H", "RRULE:FREQ=WEEKLY;COUNT=16", uid=f"u{n}",
                             room=("A101", "A102", "A103", "S101", "S102")[n % 5]) for n in range(1000)]
        started = time.perf_counter()
        main_mod.calendar_connector.import_ics(COLLEGE, "CENTRAL_ADMIN", self.file(*events))
        self.assertLess(time.perf_counter() - started, 10)
        self.assertEqual(len(self.rows()), 16000)
        self.assertIsInstance(self.monday, date)

"""What the assistant reads out of a sentence: times in campus time, and for how many people."""

from __future__ import annotations

import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from backend.assistant_reading import plain, read_people, read_time

IST = ZoneInfo("Asia/Kolkata")
NOON = datetime(2026, 12, 25, 12, 10, tzinfo=IST)  # a Friday


class TestReadTime(unittest.TestCase):
    def read(self, text: str, now: datetime = NOON) -> tuple:
        when, _ = read_time(plain(text), now)
        if when is None:
            return ()
        return tuple(t.strftime("%d %H:%M") if t else None for t in (when.start, when.end))

    def test_ranges(self) -> None:
        for text, expected in {
            "tomorrow 3 to 4 pm": ("26 15:00", "26 16:00"),
            "tomorrow from 3 to 4:30 pm": ("26 15:00", "26 16:30"),
            "tomorrow 3 pm - 4 pm": ("26 15:00", "26 16:00"),
            "tomorrow 3 p.m. to 4 p.m.": ("26 15:00", "26 16:00"),
            "tomorrow between 9 and 11": ("26 09:00", "26 11:00"),
            "tomorrow 11 to 1 pm": ("26 11:00", "26 13:00"),
            "tomorrow 10 am to 12": ("26 10:00", "26 12:00"),
            "tomorrow 9 am to 5": ("26 09:00", "26 17:00"),
            "tomorrow 15:00 to 16:30": ("26 15:00", "26 16:30"),
            "tomorrow 3 to 4": ("26 15:00", "26 16:00"),
            "tomorrow from three to four pm": ("26 15:00", "26 16:00"),
            "tomorrow 11 pm to 1 am": ("26 23:00", "27 01:00"),
            "at 3 pm for 2 hours": ("25 15:00", "25 17:00"),
            "tomorrow at 9 for 90 minutes": ("26 09:00", "26 10:30"),
            "tomorrow at half past 3 for an hour": ("26 15:30", "26 16:30"),
            "tomorrow at 2 pm, two hours": ("26 14:00", "26 16:00"),
            "tomorrow at 14:00, we need 90 minutes": ("26 14:00", "26 15:30"),
            "from now until 5 pm": ("25 12:10", "25 17:00"),
            "for 30 minutes": ("25 12:10", "25 12:40"),
        }.items():
            with self.subTest(text):
                self.assertEqual(self.read(text), expected)

    def test_one_time_without_an_end(self) -> None:
        for text, expected in {
            "at 3": ("25 15:00", None),
            "at 9 pm tonight": ("25 21:00", None),
            "tomorrow at noon": ("26 12:00", None),
            "at 8": ("25 20:00", None),  # 8 in the morning is over
            "tomorrow at 8": ("26 08:00", None),
            "in 30 minutes": ("25 12:40", None),
            "in two hours": ("25 14:10", None),
            "tomorrow at 5 pm for an hour and a half": ("26 17:00", "26 18:30"),
            "tomorrow at 5 pm for two hours and a half": ("26 17:00", "26 19:30"),
            "tomorrow 17:00 for three quarters of an hour": ("26 17:00", "26 17:45"),
            "tomorrow at 9 am for a quarter of an hour": ("26 09:00", "26 09:15"),
            "tomorrow at 5 pm for 1h30": ("26 17:00", "26 18:30"),
            "tomorrow from 9h to 11h": ("26 09:00", "26 11:00"),
            "tomorrow at 9h30 for 2h": ("26 09:30", "26 11:30"),
            "at 3 pm, two hours later than planned": ("25 15:00", None),
            "after 4 pm": ("25 16:00", None),
            "now": ("25 12:10", None),
            "at 1600 hours": ("25 16:00", None),
            "tomorrow 5 o'clock": ("26 17:00", None),
            "tomorrow at 9 in the evening": ("26 21:00", None),
        }.items():
            with self.subTest(text):
                self.assertEqual(self.read(text), expected)

    def test_a_morning_hour_that_is_over_is_not_moved_into_the_night(self) -> None:
        late = NOON.replace(hour=16)
        self.assertEqual(self.read("11:30 to 12:30", late), ("25 11:30", "25 12:30"))
        self.assertEqual(self.read("8 to 9", late), ("25 20:00", "25 21:00"))

    def test_days(self) -> None:
        for text, expected in {
            "on monday at 10 am": ("28 10:00", None),
            "next friday at 10 am": ("01 10:00", None),
            "day after tomorrow at 10": ("27 10:00", None),
            "on 27 december at 10 am": ("27 10:00", None),
            "dec 27th at 10 am": ("27 10:00", None),
            "27/12 at 10 am": ("27 10:00", None),
            "2026-12-27 10:00 to 11:00": ("27 10:00", "27 11:00"),
            "yesterday at 10 am": ("24 10:00", None),
            "the day before yesterday at 10 am": ("23 10:00", None),
            "last monday at 10 am": ("21 10:00", None),
            "last friday at 10 am": ("18 10:00", None),
            "last week": ("14 00:00", "21 00:00"),
            "tonight at 12": ("25 23:59", None),
            "tomorrow at 12 at night": ("26 23:59", None),
            "tomorrow night from 10 to 12": ("26 22:00", "26 23:59"),
            "tomorrow morning": ("26 08:00", "26 12:00"),
            "this afternoon": ("25 12:10", "25 17:00"),  # the part that is left
            "tomorrow": ("26 00:00", "27 00:00"),
            "saturday the 27th at 10 am": ("27 10:00", None),
            "wednesday next week at 10 am": ("30 10:00", None),
            "next week": ("28 00:00", "04 00:00"),
            "this week": ("25 00:00", "28 00:00"),
        }.items():
            with self.subTest(text):
                self.assertEqual(self.read(text), expected)

    def test_a_day_alone_is_known_to_have_no_time(self) -> None:
        self.assertTrue(read_time("tomorrow", NOON)[0].whole_day)
        self.assertFalse(read_time("tomorrow at 3 pm", NOON)[0].whole_day)

    def test_the_day_of_an_earlier_message_is_used_when_none_is_named(self) -> None:
        when, _ = read_time("3 to 4 pm", NOON, day=datetime(2026, 12, 29).date())
        self.assertEqual(when.start.strftime("%d %H:%M"), "29 15:00")

    def test_a_guess_is_noted(self) -> None:
        for text in ("tomorrow 3 to 4", "tomorrow morning"):
            with self.subTest(text):
                self.assertTrue(read_time(text, NOON)[0].notes)
        for text in ("tomorrow 3 to 4 pm", "tomorrow 9 to 11", "tomorrow at 9:30"):
            self.assertFalse(read_time(text, NOON)[0].notes, text)

    def test_numbers_that_are_not_times(self) -> None:
        for text in ("a room for 20 people", "20 to 30 people", "release lh-204", "room 12", "a101 for physics", "10-12 students", "fault 404 in a101", "good morning", "the 2nd floor"):
            with self.subTest(text):
                self.assertEqual(self.read(text), ())

    def test_what_is_left_no_longer_holds_the_time(self) -> None:
        for text, left in {
            "book a101 tomorrow 3 to 4 pm for physics": "book a101 for physics",
            "book a101 on friday, 27 dec from 9 am for 2 hours for cs301": "book a101 for cs301",
        }.items():
            self.assertEqual(" ".join(read_time(text, NOON)[1].split()), left)


class TestReadPeople(unittest.TestCase):
    def test_how_many(self) -> None:
        for text, expected in {
            "a room for 20 people": 20, "for 20 to 30 students": 30, "at least 50 seats": 50, "a 60-seat room": 60,
            "a room for 25": 25, "for twenty people": 20, "for a group of 5": 5, "a room with a projector": None, "a room": None, "seats in a102": None,
        }.items():
            with self.subTest(text):
                self.assertEqual(read_people(text)[0], expected)


if __name__ == "__main__":
    unittest.main()

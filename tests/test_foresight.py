"""Looking ahead: weeks added up, forecasts that are checked afterwards, and counting what if. The numbers here are made up."""

import random
import unittest
from datetime import datetime, timedelta, timezone
from itertools import permutations
from unittest.mock import patch

from backend import foresight as f
from backend.core import OmniSpaceStore

NOW = datetime(2026, 12, 2, 10, tzinfo=timezone.utc)  # a Wednesday


class LookingAhead(unittest.TestCase):
    def setUp(self) -> None:
        self.store = OmniSpaceStore()
        self.tenant = next(iter(self.store.organizations))
        self.store.schedules.clear()
        self.store.organizations[self.tenant].pop("days_off", None)
        clock = patch.object(f, "utc_now", lambda: NOW)
        clock.start()
        self.addCleanup(clock.stop)
        self.look = f.Foresight(self.store)
        self.rooms = sorted((s for s in self.store.spaces.values() if s["tenant_id"] == self.tenant and f.takes_classes(s)), key=lambda s: s["capacity"])

    def add(self, day: datetime, room: dict, students: int = 10, hours: float = 1, status: str = "ACTIVE") -> dict:
        ev = {"event_id": f"ev-{len(self.store.schedules)}", "tenant_id": self.tenant, "space_id": room["space_id"], "title": f"Class {len(self.store.schedules)}",
              "start_time": day.isoformat(), "end_time": (day + timedelta(hours=hours)).isoformat(), "status": status, "attendee_count": students}
        self.store.schedules[ev["event_id"]] = ev
        return ev

    def weeks(self, counts: list) -> None:
        """So many classes a day on Monday and Tuesday, the last number for last week."""
        for back, count in enumerate(reversed(counts), 1):
            for day in (0, 1):
                for n in range(count):
                    self.add(datetime(2026, 11, 30, 5, tzinfo=timezone.utc) - timedelta(weeks=back) + timedelta(days=day, hours=n % 6), self.rooms[n % len(self.rooms)])


class TestForecast(LookingAhead):
    def test_a_day_with_classes_is_what_counts_so_a_break_or_a_short_week_changes_nothing(self) -> None:
        self.weeks([6, 6, 0, 6, 6, 6, 6, 6, 6, 6])
        found = self.look.ahead(self.tenant)
        self.assertEqual([p["value"] for p in found["points"]], [6.0] * 9)
        self.assertEqual(found["forecast"]["points"][0]["value"], 6.0)

    def test_cancelled_classes_do_not_count_and_what_is_booked_already_stands_beside_it(self) -> None:
        self.weeks([4] * 9)
        self.add(NOW - timedelta(weeks=1), self.rooms[0], status="CANCELLED")
        self.add(NOW, self.rooms[0], hours=3)
        found = self.look.ahead(self.tenant)
        self.assertEqual(found["points"][-1]["value"], 4.0)
        self.assertEqual([p["booked"] for p in found["forecast"]["points"]][:2], [3.0, None])

    def test_too_little_past_gives_no_forecast_and_says_so(self) -> None:
        self.weeks([4] * 3)
        found = self.look.ahead(self.tenant)["forecast"]
        self.assertFalse(found["enough"])
        self.assertTrue(found["why"])
        self.assertEqual(found["points"], [])

    def test_a_building_is_a_part_of_the_campus(self) -> None:
        self.weeks([12] * 9)
        parts = [self.look.ahead(self.tenant, "hours", s["id"])["points"][-1]["value"] for s in self.look._scopes(self.tenant) if s["id"].startswith("b:")]
        self.assertAlmostEqual(sum(parts), 12.0)
        with self.assertRaises(f.CannotLookAhead):
            self.look.ahead(self.tenant, "hours", "b:of-somebody-else")

    def test_one_who_leaves_at_ten_and_one_who_comes_at_ten_need_one_room(self) -> None:
        at = [NOW + timedelta(hours=n) for n in range(4)]
        self.assertEqual(f._most_at_once([(at[0], at[1]), (at[1], at[2])]), 1)
        self.assertEqual(f._most_at_once([(at[0], at[2]), (at[1], at[3])]), 2)

    def test_forecasts_are_written_down_once_a_week_and_compared_later(self) -> None:
        self.weeks([6] * 20)
        first = self.look.every_week(self.tenant)
        self.assertEqual({s["measure"] for s in first["said"]}, {"hours", "peak"})
        self.store.foresight[self.tenant] = first
        self.assertIsNone(self.look.every_week(self.tenant))  # nothing new on the next day
        self.assertEqual(self.look.kept_its_word(self.tenant, "hours")["checked"], 0)  # this week is not over
        monday = datetime(2026, 11, 30).date()
        for wrong, drifted in ((1, False), (5, True)):
            self.store.foresight[self.tenant] = {**first, "said": [
                {"week": (monday - timedelta(weeks=n)).isoformat(), "measure": "hours", "version": f.VERSION, "low": 90 if n <= wrong else 5, "high": 99 if n <= wrong else 7, "value": 6} for n in range(8, 0, -1)]}
            word = self.look.kept_its_word(self.tenant, "hours")
            self.assertEqual((word["checked"], word["held"], word["drifted"]), (8, 8 - wrong, drifted))


    def test_what_is_written_down_is_what_the_page_shows(self) -> None:
        numbers = random.Random(5)
        for _ in range(12):
            self.store.schedules.clear()
            level = numbers.choice((0, 0.5))
            self.weeks([max(1, round(3 + level * n + numbers.choice((-2, 0, 0, 2)))) for n in range(20)])
            said = {s["measure"]: s for s in self.look.every_week(self.tenant)["said"]}
            for measure in ("hours", "peak"):
                page = self.look.ahead(self.tenant, measure)["forecast"]
                self.assertEqual({k: said[measure][k] for k in ("low", "value", "high", "method", "off")}, {**{k: page["points"][0][k] for k in ("low", "value", "high")}, "method": page["method"], "off": page["off"]})


class TestWhatIf(LookingAhead):
    def setUp(self) -> None:
        super().setUp()
        self.day = NOW + timedelta(days=7)

    def ask(self, more: int = 0, closed: tuple = (), new: tuple = ()) -> dict:
        return self.look.what_if(self.tenant, self.day.date().isoformat(), more, list(closed), list(new))

    def test_more_students_than_seats_is_found_and_a_new_room_solves_it(self) -> None:
        big = self.rooms[-1]
        self.add(self.day, big, students=big["capacity"])
        self.assertEqual(self.ask()["then"]["without"], 0)
        grown = self.ask(more=10)["then"]
        self.assertEqual((grown["without"], grown["missing"][0]["count"]), (1, 1))
        seats = grown["missing"][0]["seats"][0]
        self.assertGreaterEqual(seats, big["capacity"] * 1.1)
        self.assertEqual(self.ask(more=10, new=((1, seats),))["then"]["without"], 0)
        self.assertEqual(self.ask(more=10, new=((1, seats - 1),))["then"]["without"], 1)

    def test_a_closed_building_takes_its_rooms_away(self) -> None:
        for room in self.rooms:
            self.add(self.day, room, students=1)
        building = self.rooms[0]["building_id"]
        gone = sum(r["building_id"] == building for r in self.rooms)
        self.assertEqual((self.ask()["then"]["without"], self.ask(closed=(building,))["then"]["without"]), (0, gone))
        self.assertEqual(self.ask(closed=(self.rooms[0]["space_id"],))["then"]["without"], 1)

    def test_a_lab_class_needs_a_lab(self) -> None:
        lab = next(s for s in self.store.spaces.values() if s["tenant_id"] == self.tenant and not f.takes_classes(s))
        self.add(self.day, lab, students=1)
        found = self.ask(closed=[s["space_id"] for s in self.store.spaces.values() if s["tenant_id"] == self.tenant and s["type"] == lab["type"]], new=((5, 100),))
        self.assertEqual(found["then"]["missing"][0]["kind"], lab["type"].replace("_", " "))

    def test_a_lecture_for_two_groups_needs_one_room(self) -> None:
        for _ in range(2):
            self.add(self.day, self.rooms[-1], students=5)["sync_source"] = "file"
        found = self.ask()
        self.assertEqual((found["classes"], found["now"]["fullest"]["in_use"]), (1, 1))

    def test_the_list_of_a_group_says_how_many_come(self) -> None:
        self.store.student_groups["g"] = {"tenant_id": self.tenant, "group_id": "g", "name": "CSE 4A", "count": 10}
        self.add(self.day, self.rooms[0], students=0)["cohort_id"] = "CSE 4A"
        self.assertFalse(any("no number of students" in n for n in self.ask()["notes"]))

    def test_nothing_is_changed_and_mistakes_are_said(self) -> None:
        self.add(self.day, self.rooms[0], students=0)
        before = repr(self.store.schedules), repr(self.store.spaces)
        self.assertTrue(any("no number of students" in n for n in self.ask(more=50)["notes"]))
        self.assertEqual(before, (repr(self.store.schedules), repr(self.store.spaces)))
        for bad in ({"more": 500}, {"closed": ("nowhere",)}, {"new": ((500, 10),)}, {"new": ((1, 0),)}):
            with self.assertRaises(f.CannotLookAhead):
                self.ask(**bad)
        with self.assertRaises(f.CannotLookAhead):
            self.look.what_if(self.tenant, "2031-01-01", 0, [], [])

    def test_no_other_way_of_giving_rooms_out_would_serve_more_classes(self) -> None:
        dice = random.Random(4)  # noqa: S311
        for _ in range(200):
            classes = [(dice.randint(1, 9), dice.choice(["", "lab"])) for _ in range(dice.randint(1, 5))]
            rooms = [(dice.randint(1, 9), dice.choice(["", "lab"])) for _ in range(5)]
            best = max(sum(c[1] == r[1] and c[0] <= r[0] for c, r in zip(classes, order, strict=False)) for order in permutations(rooms))
            self.assertEqual(len(classes) - len(f._no_room(classes, rooms)), best)

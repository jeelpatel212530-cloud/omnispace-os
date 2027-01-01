"""What the words of a picture say about its rooms (backend/plan_labels.py): whose name it is, and how large everything is. The words are given here, so nothing has to be read."""

import unittest

import numpy as np

from backend.plan_labels import labels, metre_from_the_whole, read_and_used
from backend.plan_reading import how_large, understood
from backend.word_reading import Seen

WALL = 4.0
ROW = [[(102.0 * n + 2, 2.0, 98.0, 150.0)] for n in range(4)]  # four small rooms beside each other


def kind(words: str) -> str:
    return understood(words).kind


class TestNames(unittest.TestCase):
    def names(self, *seen: Seen) -> list:
        return sorted((s.x // 102, s.words) for s in labels(seen, kind, rooms=ROW))

    def test_names_that_touch_are_cut_at_the_walls(self) -> None:
        """Eight hostel rooms on a photo got one name for all of them: "107 105 103 104 Hostel room Hostel room ..."."""
        numbers = [Seen(str(101 + n), 102.0 * n + 51, 60, 26, 15, 0.99) for n in range(4)]
        for line in ("Hostel room Hostel room Hostel room Hostel room", "Hostel roomHostel room Hostel roomHostel room"):
            with self.subTest(line):
                self.assertEqual(self.names(*numbers, Seen(line, 204, 78, 392, 16, 0.97)), [(n, f"{101 + n}\nHostel room") for n in range(4)])

    def test_a_long_name_stays_whole(self) -> None:
        """It reaches over the wall into the next room, and its pieces are no names."""
        self.assertEqual(self.names(Seen("Physics laboratory", 70, 60, 130, 16, 0.97)), [(0, "Physics laboratory")])

    def test_neighbours_are_not_one_name(self) -> None:
        self.assertEqual(self.names(Seen("Office", 70, 60, 60, 16, 0.97), Seen("Store", 134, 60, 60, 16, 0.97)), [(0, "Office"), (1, "Store")])


class TestHowLarge(unittest.TestCase):
    def used(self, *seen: Seen) -> tuple:
        rooms, said, metre = read_and_used(np.full((400, 500), 255, np.uint8), None, ROW, WALL, list(seen))
        sheet = {"rooms": rooms, "metre": metre, "metre_from": "measures" if metre else "", "door": 30.0}  # the door alone would say 33 pixels for a metre
        return how_large(sheet, {n: understood(words) for n, (words, _) in said.items()})

    def test_sizes_in_the_rooms(self) -> None:
        for size in ("4.9 × 7.5 m", "4.90 x 7.50 m", "16'-1\" x 24'-7\""):
            with self.subTest(size):
                metre, by = self.used(*(Seen(*one, 0.98) for n in (0, 1, 2) for one in (("Office", 102.0 * n + 51, 60, 50, 16), (size, 102.0 * n + 51, 78, 80, 16))))
                self.assertEqual(by, "sizes")
                self.assertAlmostEqual(metre, 20, delta=0.3)

    def test_a_measure_along_the_whole_building(self) -> None:
        name = Seen("Office", 51, 60, 50, 16, 0.98)
        for text in ("20.40 m", "20400", "20,400 mm"):
            with self.subTest(text):
                metre, by = self.used(name, Seen(text, 204, 200, 60, 16, 0.98), Seen("5100", 51, 180, 40, 16, 0.98))
                self.assertEqual(by, "measures")
                self.assertAlmostEqual(metre, 20, delta=0.3)

    def test_a_measure_that_is_not_of_the_whole_building(self) -> None:
        """Beside the middle, inside of the building, or not possible, as a building with rooms of half a square metre."""
        for s in (Seen("20.40 m", 120, 200, 60, 16, 0.98), Seen("20.40 m", 204, 80, 60, 16, 0.98), Seen("4.20 m", 204, 200, 60, 16, 0.98)):
            with self.subTest(s):
                self.assertEqual(metre_from_the_whole([s], ROW, WALL), 0.0)

    def test_two_measures_that_do_not_agree(self) -> None:
        wide, deep = Seen("20.40 m", 204, 200, 60, 16, 0.98), Seen("12.00 m", 440, 77, 16, 60, 0.98)
        self.assertEqual(metre_from_the_whole([wide, deep], ROW, WALL), 0.0)
        self.assertAlmostEqual(metre_from_the_whole([wide, deep._replace(text="7.70 m")], ROW, WALL), 20, delta=0.3)


if __name__ == "__main__":
    unittest.main()

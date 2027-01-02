"""What the words of a picture say about its rooms (backend/plan_labels.py): whose name it is, and how large everything is. The words are given here, so nothing has to be read."""

import unittest

import numpy as np

from backend import plan_geometry
from backend.plan_labels import labels, metre_from_the_whole, read_and_used, spelled
from backend.plan_reading import finished, floor_parts, how_large, understood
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

    def test_a_number_above_its_name(self) -> None:
        """Clean drawings lost it: the tail of the y made "Library" higher than "108", and a piece of a desk made "203" higher than "Classroom"."""
        for number, name in ((Seen("108", 51, 60, 28, 15.5, 1.0), Seen("Library", 51, 76, 46, 19.5, 1.0)), (Seen("203", 54, 60, 76, 24.4, 1.0), Seen("Classroom", 51, 78, 77, 19, 1.0)), (Seen("204コ", 54, 60, 76, 22.9, 0.88), Seen("Classroom", 51, 78, 77, 19, 1.0))):
            with self.subTest(number.text):
                self.assertEqual(self.names(number, name), [(0, f"{number.text[:3]}\n{name.text}")])

    def test_what_is_not_the_number_of_a_room(self) -> None:
        """A measure in mm, two numbers of which nobody knows which one it is, and the number of the neighbour."""
        name = Seen("Library", 51, 76, 46, 19.5, 1.0)
        for more in ((Seen("3000", 51, 60, 30, 14, 1.0),), (Seen("108", 40, 60, 28, 14, 1.0), Seen("110", 62, 94, 28, 14, 1.0)), (Seen("108", 117, 76, 28, 14, 1.0),)):
            with self.subTest([s.text for s in more]):
                self.assertEqual(self.names(name, *more), [(0, "Library")])

    def test_rooms_with_a_number_only(self) -> None:
        """As in many hostels. The number was thrown away, and the app gave these rooms others."""
        def said(*texts: str, **more: float) -> dict:
            seen = [Seen(text, 102.0 * n + 51, 60, 30, 16, more.get("sure", 1.0)) for n, text in enumerate(texts) if text]
            return {n: words for n, (words, _) in read_and_used(np.full((400, 500), 255, np.uint8), None, ROW, WALL, seen)[1].items()}

        self.assertEqual(said("101", "102", "103", "104"), {0: "101", 1: "102", 2: "103", 3: "104"})
        self.assertEqual(said("A-101", "", "A-103", "A-104"), {0: "A-101", 2: "A-103", 3: "A-104"})
        for measures in (("230", "900", "750", "115"), ("2300", "2400", "2500", "2600"), ("900", "900", "900", "900"), ("101", "", "", "")):
            with self.subTest(measures):
                self.assertEqual(said(*measures), {})
        self.assertEqual(said("101", "102", "103", sure=0.6), {})

    def test_two_words_without_their_gap(self) -> None:
        """"Seminarroom" was no kind of room, so a seminar room had no name at all."""
        for text, right in (("Seminarroom", "Seminar room"), ("STAFFROOM", "STAFF ROOM"), ("Computerlab 2", "Computer lab 2"), ("Classroom", "Classroom"), ("Bathroom", "Bathroom"), ("Mushroom", "Mushroom"), ("Washrooms", "Washrooms"), ("Seminar room", "Seminar room")):
            with self.subTest(text):
                self.assertEqual(spelled(text), right)
        self.assertEqual(self.names(Seen("Seminarroom", 51, 76, 86, 15, 1.0)), [(0, "Seminar room")])

    def test_a_piece_of_a_line_read_as_a_letter(self) -> None:
        for text, right in (("204コ", "204"), ("口 Store", "Store"), ("Store 一", "Store"), ("教室", "教室"), ("教室 204", "教室 204"), ("[108]", "108"), ("□」102", "102"), ("□101", "101"),
                            ("Canteen]", "Canteen"), ("-Stairs 1", "Stairs 1"), ("| Seminar room -", "Seminar room"), ("Lab (wet)", "Lab (wet)"), ("-3.50", "-3.50"), ("M.C.A. Lab", "M.C.A. Lab"), ("B-12", "B-12"), ("Dept.", "Dept.")):
            with self.subTest(text):
                self.assertEqual(spelled(text), right)

    def test_a_number_that_looks_like_letters(self) -> None:
        for text, right in (("BEDROOM CI", "BEDROOM 01"), ("Lab Ol", "Lab 01"), ("Toilet 0I", "Toilet 01"), ("Lab C1", "Lab C1"), ("Classroom D1", "Classroom D1"), ("STORE", "STORE"), ("Room oil", "Room oil"), ("Hall 01", "Hall 01")):
            with self.subTest(text):
                self.assertEqual(spelled(text), right)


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

    def test_from_the_doors_of_a_home_and_of_a_school(self) -> None:
        """Nothing is written about the size. With the same door for both, homes came out a quarter too large and schools too small."""
        sheet = {"rooms": [[(0.0, 0.0, 90.0, 80.0)], [(94.0, 0.0, 90.0, 80.0)]], "door": 17.6}
        for names, things, metre in ((("Bedroom 1", "Kitchen"), {}, 22), (("Classroom", "Office"), {}, 17.6), (("Office", "Store"), {}, 18.5), ((), {"0": {"bed": 0.3}}, 22), ((), {"1": {"desks": 0.3}}, 17.6), ((), {}, 18.5)):
            with self.subTest(names=names, things=things):
                found, by = how_large({**sheet, "things": things}, {n: understood(name) for n, name in enumerate(names)})
                self.assertEqual(by, "door")
                self.assertAlmostEqual(found, metre, delta=0.1)

    def test_a_length_that_was_read_wrongly(self) -> None:
        """With 89.90 m for 39.90 m the doors would be 2.7 m wide."""
        sheet = {"rooms": [[(0.0, 0.0, 200.0, 160.0)], [(204.0, 0.0, 200.0, 160.0)]], "door": 24.0, "metre_from": "measures"}
        self.assertEqual(how_large({**sheet, "metre": 20.0}, {}), (20.0, "measures"))
        self.assertEqual(how_large({**sheet, "metre": 8.9}, {})[1], "door")

    def test_a_small_flat(self) -> None:
        """Its middle room has less than 4 square metres, as bath, entry and hall have. What the doors say was thrown away, and everything came out twice as large."""
        rooms = [[(0.0, 0.0, 320.0, 320.0)], [(324.0, 0.0, 240.0, 240.0)], [(0.0, 324.0, 140.0, 150.0)], [(144.0, 324.0, 120.0, 160.0)], [(268.0, 324.0, 130.0, 160.0)]]
        metre, by = how_large({"rooms": rooms, "door": 64.0, "things": {"0": {"bed": 0.3}}}, {})
        self.assertEqual((round(metre), by), (80, "door"))


class TestCorridors(unittest.TestCase):
    """Six rooms of 4 by 5 m on both sides of a corridor of 2 m, 20 pixels for a metre. Nothing closes the corridor at its ends, so it was found too short, and the doors behind its end led nowhere."""
    ROOMS = [[(80.0 * k + 2, 2.0, 76.0, 96.0)] for k in range(3)] + [[(80.0 * k + 2, 142.0, 76.0, 96.0)] for k in range(3)]
    DOORS = [[3, 80.0 * k + 30, y, 80.0 * k + 48, y, 0.9] for k in range(3) for y in (100.0, 140.0)]

    def read(self, corridor: tuple, more: tuple = (), doors: tuple = ()) -> dict:
        rooms = [*self.ROOMS, [corridor], *([r] for r in more)]
        sheet = {"rooms": rooms, "wall": 4.0, "size": [300, 240], "texts": [], "openings": [*self.DOORS, *doors]}
        names = {n: (str(101 + n) + "\nOffice", "") for n in range(6)} | {6: ("Corridor", "")} | {7 + n: ("Store", "") for n in range(len(more))}
        return {p["code"] or p["name"]: p for p in floor_parts(sheet, names, 1, 20.0, set())[0]}

    def test_it_goes_on_to_the_last_door(self) -> None:
        for corridor in ((2.0, 102.0, 150.0, 36.0), (90.0, 102.0, 148.0, 36.0), (90.0, 102.0, 60.0, 36.0)):
            with self.subTest(corridor):
                found = self.read(corridor)
                self.assertEqual((found["Corridor"]["x"], found["Corridor"]["w"]), (0.0, 12.0))
                self.assertFalse([p["code"] for p in found.values() if any(d.get("out") for d in p["doors"])])
                self.assertAlmostEqual(found["Corridor"]["seen"][2], 240, delta=6)  # also where it is in the picture

    def test_it_stops_where_something_else_is(self) -> None:
        found = self.read((2.0, 102.0, 156.0, 36.0), more=((162.0, 102.0, 76.0, 36.0),))
        self.assertEqual((found["Corridor"]["x"], found["Corridor"]["w"]), (0.0, 8.0))

    def test_it_does_not_grow_without_a_door(self) -> None:
        self.DOORS_BEFORE, self.DOORS = self.DOORS, [d for d in self.DOORS if d[1] < 160]
        self.assertEqual(self.read((2.0, 102.0, 156.0, 36.0))["Corridor"]["w"], 8.0)


class TestOpenSides(unittest.TestCase):
    """A flat of 8 by 7 m, 20 pixels for a metre: a living room around a corner, a kitchen that is open to it, and a front door to a verandah."""

    def read(self, verandah: bool = True, front: bool = True) -> dict:
        rooms = [[(2.0, 82.0, 156.0, 56.0), (2.0, 2.0, 76.0, 76.0)], [(82.0, 2.0, 76.0, 76.0)], *([[(40.0, 142.0, 80.0, 36.0)]] if verandah else [])]
        openings = [[6, 80.0, 10.0, 80.0, 70.0, 0.9], *([[3, 70.0, 140.0, 88.0, 140.0, 0.9]] if front else [])]
        sheet = {"rooms": rooms, "wall": 4.0, "size": [200, 200], "texts": [], "openings": openings}
        names = {0: ("Living room", ""), 1: ("Kitchen", ""), 2: ("Verandah", "")}
        return {p["name"]: p for p in finished(floor_parts(sheet, names, 1, 20.0, set())[0], 1)["parts"]}

    def test_an_open_side_is_no_door(self) -> None:
        found = self.read()
        self.assertEqual([(d["side"], d.get("open")) for d in found["Kitchen"]["doors"]], [("W", True)])
        self.assertEqual([(d["side"], d.get("open")) for d in found["Living room"]["doors"]], [("N", True), ("S", None)])  # its other part, and the front door

    def test_people_come_in_over_the_verandah(self) -> None:
        found = self.read()
        self.assertTrue(found["Verandah"]["air"])
        self.assertFalse(any(p.get("air") for name, p in found.items() if name != "Verandah"))
        self.assertEqual(found["Living room, other part"]["rest"], "study_room")  # it looks like the room that it belongs to
        layout = {"floors": 1, "as_built": True, "parts": list(found.values())}
        changed = plan_geometry.change(layout, [{"do": "set", "id": found["Living room"]["id"], "kind": "library"}])
        self.assertEqual([p["rest"] for p in changed["parts"] if p.get("rest")], ["library"])
        self.assertEqual([(name, d["side"]) for name, p in found.items() for d in p["doors"] if d.get("out")], [("Verandah", "S")])

    def test_the_doors_stay_when_the_length_is_set(self) -> None:
        for length, times in ((8.0, 1), (16.0, 2)):  # the same length: "it is right"
            with self.subTest(length):
                before = self.read()
                layout = {"floors": 1, "as_built": True, "parts": list(before.values())}
                after = {p["name"]: p for p in plan_geometry.change(layout, [{"do": "scale", "w": length}])["parts"]}
                for name in ("Kitchen", "Living room"):
                    self.assertEqual([(d["side"], d.get("open"), round(d["at"], 1), round(d["w"], 1)) for d in after[name]["doors"]],
                                     [(d["side"], d.get("open"), round(d["at"] * times, 1), round(d["w"] * times, 1)) for d in before[name]["doors"]])

    def test_a_front_door_that_was_seen_is_the_entrance(self) -> None:
        self.assertEqual([(name, d["side"]) for name, p in self.read(verandah=False).items() for d in p["doors"] if d.get("out")], [("Living room", "S")])

    def test_no_entrance_is_made_up_in_the_rest_of_a_room(self) -> None:
        self.assertFalse([name for name, p in self.read(verandah=False, front=False).items() for d in p["doors"] if d.get("out")])


class TestSeats(unittest.TestCase):
    """Guessed seats belong to the kind that was guessed. When a person says what the room really is, they are guessed anew."""

    def after(self, wanted: dict, unsure: tuple = ("kind", "seats")) -> int:
        room = {"id": "p1", "floor": 1, "kind": "classroom", "name": "Classroom", "code": "101", "seats": 58, "doors": [], "x": 0.0, "y": 0.0, "w": 11.2, "d": 7.8, "unsure": list(unsure)}
        layout = {"floors": 1, "as_built": True, "parts": [room]}
        return plan_geometry.change(layout, [{"do": "set", "id": "p1", **wanted}])["parts"][0]["seats"]

    def test_another_kind(self) -> None:
        self.assertEqual(self.after({"kind": "office", "name": "Staff room"}), 10)
        self.assertEqual(self.after({"kind": "office", "seats": 4}), 4)  # a person said it
        self.assertEqual(self.after({"name": "Room of the staff"}), 58)
        self.assertEqual(self.after({"kind": "office"}, unsure=("kind",)), 58)  # the seats are from the drawing


class TestCupboards(unittest.TestCase):
    def test_a_cupboard_is_no_room(self) -> None:
        """A wardrobe between two bedrooms became a store room and, because of the lines on it, a staircase of one square metre."""
        sheet = {"rooms": [[(2.0, 2.0, 156.0, 116.0)], [(2.0, 122.0, 76.0, 36.0)], [(82.0, 122.0, 76.0, 36.0)], [(2.0, 162.0, 156.0, 116.0)]], "wall": 4.0, "size": [160, 280], "texts": [], "openings": [[3, 160.0, 40.0, 160.0, 76.0, 0.9]],
                 "stairs": [(2.0, 122.0, 76.0, 36.0)]}
        parts, _ = floor_parts(sheet, {0: ("Bedroom 1", ""), 3: ("Bedroom 2", "")}, 1, 40.0, set())
        self.assertEqual([p["name"] for p in parts], ["Bedroom 1", "Bedroom 2"])
        parts, _ = floor_parts(sheet, {0: ("Bedroom 1", ""), 1: ("Store", ""), 3: ("Bedroom 2", "")}, 1, 40.0, set())
        self.assertEqual([p["name"] for p in parts], ["Bedroom 1", "Store", "Bedroom 2"])  # one with a name stays


if __name__ == "__main__":
    unittest.main()

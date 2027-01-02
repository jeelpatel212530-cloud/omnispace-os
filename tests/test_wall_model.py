"""What follows from what the net sees: rooms, openings, neighbours, buildings, and the doors of a plan. The net itself is not needed: its answer is drawn here."""

import unittest
from typing import Any
from unittest.mock import patch

import numpy as np

from backend import plan_geometry, plan_sight, wall_model
from backend.plan_reading import finished, floor_parts
from backend.wall_model import BORDER, DOOR, KINDS, OUTSIDE, ROOM, STAIRS, WALL, WINDOW


def sure(what: np.ndarray, by: float = 0.9) -> np.ndarray:
    """As if the net were `by` sure of each pixel."""
    share = np.full((KINDS, *what.shape), (1 - by) / (KINDS - 1), np.float32)
    np.put_along_axis(share, what[None].astype(np.int64), by, 0)
    return share


def two_rooms_and_a_hall() -> np.ndarray:
    """Left and right a room, below them a hall; the left one has a door to the hall and a window, the right one a door to the left one only."""
    what = np.full((320, 320), OUTSIDE, np.uint8)
    what[40:280, 40:280] = WALL
    what[48:156, 48:156], what[48:156, 164:272], what[164:272, 48:272] = ROOM, ROOM, ROOM
    what[156:164, 80:110], what[90:120, 156:164], what[272:280, 150:190] = DOOR, DOOR, DOOR
    what[40:48, 80:130] = WINDOW
    return what


class TestWhatTheNetSees(unittest.TestCase):
    def setUp(self) -> None:
        self.seen = wall_model.understood(sure(two_rooms_and_a_hall()), (640, 640))  # the picture was twice as large
        self.left, self.right, self.hall = (int(self.seen.inner[y, x]) for x, y in ((200, 200), (440, 200), (320, 440)))

    def test_rooms_end_at_the_middle_of_their_walls(self) -> None:
        self.assertEqual(self.seen.count, 3)
        size = (self.seen.rooms == self.left).sum() ** 0.5
        self.assertAlmostEqual(size, 2 * 116, delta=6)
        self.assertEqual((self.seen.inner == self.left).sum(), (2 * 108) ** 2)

    def test_an_open_border_makes_two_rooms_with_a_way_between_them(self) -> None:
        what = two_rooms_and_a_hall()
        what[48:156, 156:164] = ROOM  # no wall between the left and the right one any more
        self.assertEqual(wall_model.understood(sure(what), (640, 640)).count, 2)
        share = sure(what)
        share[:, 48:156, 154:166] = 0
        share[ROOM, 48:156, 154:166], share[BORDER, 48:156, 154:166] = 0.45, 0.55  # nobody can be as sure of it as of a wall
        seen = wall_model.understood(share, (640, 640))
        self.assertEqual(seen.count, 3)
        left, right = (int(seen.inner[200, x]) for x in (200, 440))
        [border] = [o for o in seen.openings if o.kind == BORDER]
        self.assertEqual((set(border.between), left != right), ({left, right}, True))
        self.assertAlmostEqual(abs(border.a[1] - border.b[1]), 216, delta=12)

    def test_openings_know_their_rooms(self) -> None:
        doors = {frozenset(o.between): o for o in self.seen.openings if o.kind == DOOR}
        self.assertEqual(set(doors), {frozenset({self.left, self.hall}), frozenset({self.left, self.right}), frozenset({self.hall, -1})})
        one = doors[frozenset({self.left, self.hall})]
        self.assertAlmostEqual(abs(one.b[0] - one.a[0]), 60, delta=4)
        self.assertAlmostEqual(one.a[1], 320, delta=4)
        self.assertEqual([set(o.between) for o in self.seen.openings if o.kind == WINDOW], [{self.left, -1}])

    def test_neighbours_share_a_wall(self) -> None:
        pairs = {frozenset(p): long for p, long in self.seen.beside.items()}
        self.assertEqual(len(pairs), 3)
        self.assertAlmostEqual(pairs[frozenset({self.left, self.right})], 2 * 116, delta=12)

    def test_stairs_and_a_second_building(self) -> None:
        what = np.full((320, 640), OUTSIDE, np.uint8)
        what[:, :320], what[:, 320:] = two_rooms_and_a_hall(), two_rooms_and_a_hall()
        what[170:270, 60:120] = STAIRS
        seen = wall_model.understood(sure(what), what.shape)
        self.assertEqual((seen.count, int(seen.building.max())), (6, 2))
        [(x, y, w, d)] = seen.stairs
        for got, want in zip((x, y, w, d), (60, 170, 60, 100), strict=True):
            self.assertAlmostEqual(got, want, delta=5)

    def test_an_empty_sheet(self) -> None:
        seen = wall_model.understood(sure(np.zeros((320, 320), np.uint8)), (320, 320))
        self.assertEqual((seen.count, seen.openings, seen.stairs), (0, [], []))


class TestWhenTheNetIsAsked(unittest.TestCase):
    """A sketch by hand on a large empty sheet: the net saw the lines, but not whether a room or nothing is between them. Then the rules decide, which need only closed lines."""

    def by_the_net(self, what: np.ndarray, by: float = 0.9) -> Any:
        sheet = np.full(what.shape, 255, np.uint8)
        with patch.object(wall_model, "shares", return_value=sure(what, by)):
            return plan_sight.by_the_net(sheet)

    def test_sure_or_in_doubt(self) -> None:
        plan = two_rooms_and_a_hall()
        self.assertEqual(len(self.by_the_net(plan)[0].rooms), 3)
        self.assertLess(wall_model.understood(sure(plan), plan.shape).doubt, 0.05)
        self.assertGreater(wall_model.understood(sure(plan, 0.6), plan.shape).doubt, 0.9)
        self.assertIsNone(self.by_the_net(plan, 0.6))

    def test_one_room_is_no_building(self) -> None:
        """Noise on a photo became one room, and the person was told to draw the inner walls instead of sending a plan."""
        plan = np.full((200, 300), OUTSIDE)
        plan[40:160, 60:240] = WALL
        plan[46:154, 66:234] = ROOM
        self.assertEqual(wall_model.understood(sure(plan), plan.shape).count, 1)
        self.assertIsNone(self.by_the_net(plan))


class TestDoorsOfTheDrawing(unittest.TestCase):
    """10 x 8 m: a room, a second room behind it, and a corridor below the first."""
    def layout(self, openings: list) -> dict:
        sheet = {"rooms": [[(2.0, 2.0, 236.0, 196.0)], [(242.0, 2.0, 156.0, 316.0)], [(2.0, 202.0, 236.0, 116.0)]], "wall": 4.0, "size": [400, 320], "texts": [], "openings": openings, "stairs": []}
        parts, _ = floor_parts(sheet, {0: ("Office 1", ""), 1: ("Office 2", ""), 2: ("Corridor", "")}, 1, 40.0, set())
        return finished(parts, 1)

    def test_a_door_between_two_rooms_stays(self) -> None:
        layout = self.layout([[3, 60.0, 200.0, 96.0, 200.0, 0.9], [3, 240.0, 40.0, 240.0, 76.0, 0.9], [3, 0.0, 240.0, 0.0, 280.0, 0.9], [4, 100.0, 0.0, 160.0, 0.0, 0.9]])
        one, two, hall = layout["parts"]
        self.assertEqual([(a, b) for a, b, how in plan_geometry.neighbours(layout) if how == "door"], [(one["id"], two["id"]), (one["id"], hall["id"])])
        self.assertEqual([(d["side"], d.get("out", False)) for d in hall["doors"]], [("W", True)])
        self.assertFalse([p for p in plan_geometry.problems(layout) if "door" in p["text"] or "entrance" in p["text"]])

    def test_what_the_drawing_does_not_show_is_said(self) -> None:
        layout = self.layout([[3, 60.0, 200.0, 96.0, 200.0, 0.9], [3, 240.0, 40.0, 240.0, 76.0, 0.3]])  # the second one is too unsure
        self.assertFalse(layout["parts"][1]["doors"])
        self.assertTrue(any("shows no door to" in p["text"] and p["parts"] == [layout["parts"][1]["id"]] for p in plan_geometry.problems(layout)))

    def test_a_room_with_a_corner_keeps_its_other_part(self) -> None:
        """One rectangle for each room: the dining place of an L-shaped living room was a hole in the building, and the bedrooms beside it had no door to anywhere."""
        sheet = {"rooms": [[(2.0, 2.0, 236.0, 196.0), (2.0, 202.0, 116.0, 116.0)], [(122.0, 202.0, 276.0, 116.0)], [(242.0, 2.0, 156.0, 196.0)]], "wall": 4.0, "size": [400, 320], "texts": [],
                 "openings": [[3, 120.0, 230.0, 120.0, 266.0, 0.9]], "stairs": []}
        parts, _ = floor_parts(sheet, {0: ("Living room", ""), 1: ("Bedroom", ""), 2: ("Kitchen", "")}, 1, 40.0, set())
        layout = finished(parts, 1)
        living, rest, bedroom, kitchen = layout["parts"]
        self.assertEqual((rest["name"], rest["kind"], rest["w"], rest["d"], rest["seen"]), ("Living room, other part", "corridor", 3.0, 3.0, [2, 198, 118, 118]))
        ways = {(a, b) for a, b, how in plan_geometry.neighbours(layout) if how == "door"}
        self.assertEqual(ways, {(living["id"], rest["id"]), (rest["id"], bedroom["id"])})
        self.assertFalse(any(plan_geometry.overlap(a, b) for a in layout["parts"] for b in layout["parts"] if a is not b))

    def test_without_a_look_for_doors_each_room_gets_one_to_the_corridor(self) -> None:
        layout = self.layout([])
        self.assertEqual([len([d for d in p["doors"] if not d.get("out")]) for p in layout["parts"]], [1, 1, 0])


class TestWhatStandsThere(unittest.TestCase):
    """A room without a word is named by its furniture, and stays a guess. Words win, except for the store under the stairs."""
    def parts(self, words: dict, things: dict, stairs: list) -> dict:
        sheet = {"rooms": [[(2.0, 2.0, 236.0, 196.0)], [(242.0, 2.0, 156.0, 196.0)], [(2.0, 202.0, 396.0, 116.0)]], "wall": 4.0, "size": [400, 320], "texts": [], "openings": [], "stairs": stairs, "things": things}
        parts, _ = floor_parts(sheet, words, 1, 40.0, set())
        return {p["seen"][0] + p["seen"][1]: p for p in parts}

    def test_furniture(self) -> None:
        parts = self.parts({2: ("Corridor", "")}, {"0": {"desks": 0.3}, "1": {"bath": 0.15, "cupboard": 0.1}}, [])
        self.assertEqual([(parts[k]["kind"], "kind" in parts[k]["unsure"]) for k in (4, 244)], [("classroom", True), ("washroom", True)])

    def test_words_win(self) -> None:
        parts = self.parts({0: ("Library", ""), 1: ("Store", "")}, {"0": {"desks": 0.3}}, [[246.0, 6.0, 140.0, 180.0]])
        self.assertEqual([parts[k]["kind"] for k in (4, 244)], ["library", "stairs"])


if __name__ == "__main__":
    unittest.main()

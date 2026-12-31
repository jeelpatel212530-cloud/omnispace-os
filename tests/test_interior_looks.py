"""How every single part of a building looks in 3D (backend/interior_looks.py, frontend/building_looks.js): the server's checks, and that all of it can be drawn."""

from __future__ import annotations

import json
import random
import runpy
import shutil
import subprocess
import unittest
from pathlib import Path

from backend import interior_looks as looks
from backend.interiors import EMPTY, catalogue, checked
from backend.plan_geometry import KINDS, generate, outline

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def _look(what: str, where: str = "building", **values: object) -> dict:
    return {"what": what, "where": where, "set": values}


class TestTheChecks(unittest.TestCase):
    def refused(self, given: object, says: str) -> None:
        with self.assertRaises(ValueError) as caught:
            checked({"looks": given}, {})
        self.assertIn(says, str(caught.exception))

    def test_good_ones_stay_as_they_are(self) -> None:
        good = [_look("window", "one:p2.window.N0", wide=2.4, colors={"39424d": "#ffffff"}), _look("wall", "side:N", surface="brick"), _look("thing:desk_for_two", "kind:classroom", gone=True), _look("lamp", "floor:2", **{"as": "round", "bright": 1.5}),
                _look("box:7a5236", "one:p9.box.3", high=1.2), _look("board", "one:p6.board.0", **{"as": "marker"}), _look("lawn", "building", surface="sand"), _look("sky", "building", **{"as": "night"}), _look("floor", "one:p3.floor", surface="marble", scale=0.5),
                _look("thing:tree", "one:out.thing:tree.4", size=2, dx=-3.5), _look("window", "room:p4", panes=3, shade=False), _look("door", "room:p4", skins={"wood": "metal"})]
        self.assertEqual(checked({"looks": good}, {})["looks"], good)

    def test_what_changes_nothing_is_left_out(self) -> None:
        self.assertNotIn("looks", checked({"looks": [_look("window"), {"what": "wall", "where": "building", "set": {}}]}, {}))
        self.assertEqual(checked({}, {}), EMPTY)  # a building from before stays as it was saved
        twice = checked({"looks": [_look("wall", color="#112233"), _look("wall", scale=2), _look("wall", color="#445566")]}, {})
        self.assertEqual(twice["looks"], [_look("wall", color="#445566", scale=2.0)])

    def test_everything_else_is_refused(self) -> None:
        for given, says in (
            ([_look("rocket")], "is no part of a building"), ([_look("thing:rocket")], "is no part"), ([_look("box:zzz")], "is no part"), ([_look("wall", "everywhere", color="#ffffff")], "is no place"),
            ([_look("wall", "one:p1.window.N0", color="#ffffff")], "is no place"), ([_look("wall", "one:p1.wall.N0<b>", color="#ffffff")], "is no place"), ([_look("wall", "room:../x", color="#ffffff")], "is no place"),
            ([_look("wall", color="red")], "like #2563eb"), ([_look("wall", color="#fff;x")], "like #2563eb"), ([_look("wall", surface="lava")], "not on the list"), ([_look("wall", wide=3)], "comes from the plan"), ([_look("door", wide=3)], "comes from the plan"),
            ([_look("wall", onclick="x()")], "cannot be changed"), ([_look("window", wide=99)], "from 0.3 to 9"), ([_look("window", wide=True)], "a number"), ([_look("window", wide=float("nan"))], "a number"), ([_look("window", wide="2")], "a number"),
            ([_look("window", gone="yes")], "yes or no"), ([_look("window", colors={"x": "#ffffff"})], "is not a colour"), ([_look("window", colors={"39424d": "url(x)"})], "like #2563eb"), ([_look("window", skins={"wood": "lava"})], "no material"),
            ([_look("thing:chair", skins={"script": "wood"})], "no material"), ([_look("window", colors={f"{n:06x}": "#ffffff" for n in range(50)})], "at most 40"), ([_look("thing:chair", **{"as": "tree"})], "not on the list"),
            ([_look("wall", f"room:p{n}", color="#ffffff") for n in range(looks.MOST_LOOKS + 1)], "At most 400"), ({"wall": 1}, "At most 400"),
        ):
            with self.subTest(says=says, given=str(given)[:80]):
                self.refused(given, says)

    def test_furniture_of_ones_own_in_other_colours(self) -> None:
        item = {"id": "i1", "kind": "thing", "part": "p1", "x": 1, "y": 1, "thing": "sofa", "size": 1.5, "colors": {"2f5d8a": "#ff0000"}, "skins": {"cloth": "metal"}}
        made = checked({"items": [item]}, {})["items"][0]
        self.assertEqual((made["size"], made["colors"], made["skins"]), (1.5, {"2f5d8a": "#ff0000"}, {"cloth": "metal"}))
        for wrong in ({"size": 99}, {"colors": {"2f5d8a": "red"}}, {"skins": {"cloth": "lava"}}):
            with self.assertRaises(ValueError):
                checked({"items": [{**item, **wrong}]}, {})

    def test_the_list_for_the_editor_is_small(self) -> None:
        self.assertLess(len(json.dumps(catalogue()["looks"])), 30_000)


@unittest.skipUnless(NODE, "needs Node")
class TestTheDrawing(unittest.TestCase):
    def test_every_part_has_an_address_and_every_value_can_be_drawn(self) -> None:
        chance = random.Random(41)
        maker = runpy.run_path(str(ROOT / "scripts" / "make_3d_tryout.py"))
        plans = [{"name": key, "layout": maker["building"](*what)} for key, what in maker["BUILDINGS"].items()]
        for n in range(5):
            rooms = [{"kind": chance.choice(list(KINDS)), "count": chance.randint(1, 4), "seats": chance.choice([2, 20, 45, 90]), "on": chance.choice(["each", None, [1]]), "near": ""} for _ in range(chance.randint(2, 5))]
            layout = generate({"floors": chance.randint(1, 3), "capacity": 0, "stairs": chance.randint(1, 3), "lifts": chance.randint(0, 2), "entrances": chance.randint(1, 3), "washrooms": True, "accessible": False, "storey": chance.choice([3.0, 3.6, 4.5]), "rooms": rooms})
            wide, deep = outline(layout)
            plans.append({"name": f"plan {n}", "layout": {**layout, "size": {"w": wide, "d": deep}}})
        done = subprocess.run([str(NODE), str(ROOT / "tests" / "building_looks_check.cjs")], input=json.dumps({"plans": plans, "lists": catalogue(), "seed": 11}), capture_output=True, text=True, timeout=280)
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        said = json.loads(done.stdout)
        self.assertEqual(said["mistakes"], [])
        self.assertGreater(said["counts"]["pieces"], 6000)
        self.assertGreater(said["counts"]["changes"], 80)
        made = checked({"looks": said["examples"][:looks.MOST_LOOKS]}, {})["looks"]  # what can be drawn is what the server takes
        self.assertGreater(len(made), 70)
        for what in ("wall", "floor", "ceiling", "skirting", "lamp", "window", "curtain", "door", "entrance", "liftdoor", "cabin", "stairs", "poster", "sign", "board", "facade", "band", "parapet", "roof", "roofhouse", "nameplate", "pipe", "lawn", "apron",
                     "path", "bed", "hills", "thing:chair", "thing:tree", "thing:solar_panel", "thing:clock"):
            if what != "thing:chair":
                self.assertIn(what, said["counts"]["kinds"], f"no {what} anywhere")


if __name__ == "__main__":
    unittest.main()

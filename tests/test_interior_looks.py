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
from backend import part_words
from backend.interior_words import COLOURS, wish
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


class TestInWords(unittest.TestCase):
    parts = runpy.run_path(str(ROOT / "scripts" / "make_3d_tryout.py"))["building"]("Science Block", "A three-floor academic building with 4 classrooms for 50 on each floor, 2 computer labs, a library for 80, a seminar room, a canteen for 80, 3 offices, two staircases, a lift")["parts"]

    def said(self, text: str, content: dict | None = None, here: str = "") -> tuple[dict, str]:
        room = next(p["id"] for p in self.parts if p["code"] == here) if here else ""
        made = wish(text, content or {}, self.parts, {}, room)
        return {(one["what"], one["where"]): one["set"] for one in made["content"].get("looks", [])}, made["said"]

    def of(self, kind: str) -> str:
        return "room:" + next(p["id"] for p in self.parts if p["kind"] == kind)

    def test_what_people_say(self) -> None:
        for text, wanted in (
            ("Make all windows on floor 2 wider", {("window", "floor:2"): {"wide": 2.45}}), ("make the windows in the library 3 m wide", {("window", self.of("library")): {"wide": 3.0}}), ("give the library wooden walls", {("wall", self.of("library")): {"surface": "panels"}}),
            ("make the library windows bigger", {("window", self.of("library")): {"size": 1.35}}), ("make it evening", {("sky", "building"): {"as": "evening"}}), ("make it night outside", {("sky", "building"): {"as": "night"}}), ("remove all posters", {("poster", "building"): {"gone": True}}),
            ("put grass on the roof", {("roof", "building"): {"surface": "grass"}}), ("make the trees twice as big", {("thing:tree", "building"): {"size": 2.0}}), ("turn the lamps in every classroom #ff0000", {("lamp", "kind:classroom"): {"color": "#ff0000"}}),
            ("make the outside of the building brick", {("facade", "building"): {"surface": "brick"}}), ("I want glass doors on the second floor", {("door", "floor:2"): {"as": "glass"}}), ("make the tables in the canteen marble", {("thing:canteen_table", self.of("canteen")): {"surface": "marble"}}),
            ("close the curtains in the seminar room", {("curtain", self.of("seminar_room")): {"shut": 1.0}}), ("replace the chairs in the seminar room with office chairs", {("thing:green_chair", self.of("seminar_room")): {"as": "office_chair"}}),
            ("make the windows on the north side bigger", {("window", "side:N"): {"size": 1.35}}), ("give every room round lamps", {("lamp", "building"): {"as": "round"}}), ("paint the stairs red", {("stairs", "building"): {"color": COLOURS["red"]}}),
            ("make the windows on floor 1 wider and paint all doors blue and make it cloudy", {("window", "floor:1"): {"wide": 2.45}, ("door", "building"): {"color": COLOURS["blue"]}, ("sky", "building"): {"as": "cloudy"}}),
        ):
            with self.subTest(text=text):
                self.assertEqual(self.said(text)[0], wanted)

    def test_in_the_room_where_somebody_is(self) -> None:
        room = "room:" + next(p["id"] for p in self.parts if p["code"] == "101")
        made, told = self.said("make the chairs red", here="101")
        self.assertEqual(made, {("thing:desk_for_two", room): {"colors": {"2b67ad": COLOURS["red"]}}, ("thing:teacher_desk", room): {"colors": {"2a3038": COLOURS["red"]}}})
        self.assertEqual(told, "The chairs in 101, Classroom: in another colour.")
        self.assertEqual(self.said("make the windows wider", here="101")[1], "The windows in 101, Classroom: width 2.45 m.")

    def test_one_wish_after_the_other(self) -> None:
        first = wish("make all windows red", {}, self.parts, {})["content"]
        one = wish("make the windows in room 101 blue", first, self.parts, {})["content"]
        self.assertEqual([x["set"] for x in one["looks"]], [{"color": COLOURS["red"]}, {"color": COLOURS["blue"]}])
        self.assertEqual([x["set"] for x in wish("make all windows green", one, self.parts, {})["content"]["looks"]], [{"color": COLOURS["green"]}])  # all means all
        self.assertNotIn("looks", wish("reset all windows", one, self.parts, {})["content"])
        gone = wish("remove all posters", {}, self.parts, {})["content"]
        self.assertNotIn("looks", wish("bring back all posters", gone, self.parts, {})["content"])

    def test_what_was_said_about_less_stays(self) -> None:
        one = wish("make the windows in room 101 blue", {}, self.parts, {})["content"]
        for more in ("make the windows green", "make the windows on floor 1 green"):
            made = wish(more, one, self.parts, {})
            self.assertEqual([x["set"] for x in made["content"]["looks"]], [{"color": COLOURS["blue"]}, {"color": COLOURS["green"]}])
            self.assertIn("Some have a setting of their own and keep it", made["said"])
        self.assertNotIn("keep it", wish("make the windows green", {}, self.parts, {})["said"])
        gone = wish("remove all posters", {}, self.parts, {})["content"]
        back = wish("bring back the posters in room 101", gone, self.parts, {})["content"]["looks"]
        self.assertEqual([x["set"] for x in back], [{"gone": True}, {"gone": False}])  # only those, and the others stay away

    def test_dark_and_light_materials(self) -> None:
        room = "room:" + next(p["id"] for p in self.parts if p["code"] == "101")
        made, told = self.said("Make the desks in this room dark wood and a little wider.", here="101")
        for desk in ("desk_for_two", "teacher_desk"):
            self.assertEqual((made[(f"thing:{desk}", room)]["surface"], made[(f"thing:{desk}", room)]["color"]), ("wood", part_words.SHADES["wood"][0]))
        self.assertIn("dark wood", told)
        purple = {"looks": [_look("thing:teacher_desk", room, color="#895da9")]}
        self.assertEqual(self.said("make the desks here dark wood", purple, here="101")[0][("thing:teacher_desk", room)]["color"], part_words.SHADES["wood"][0])
        self.assertEqual(self.said("make the walls of the library light stone")[0], {("wall", self.of("library")): {"surface": "stone", "color": part_words.SHADES["stone"][1]}})
        made, told = self.said("make the chairs in the seminar room dark cloth")
        self.assertEqual(list(made.values()), [{"surface": "cloth"}])
        self.assertIn("Not done: I do not know how dark cloth looks", told)  # said, and not left out without a word
        self.assertEqual(self.said("make the tables in the library dark blue")[0][("thing:reading_table", self.of("library"))], {"color": COLOURS["dark blue"]})

    def test_a_number_in_words_is_one_of_the_slider(self) -> None:
        for text in ("make the windows a little wider", "make the windows wider", "make the lamps a lot bigger", "make the desks a little smaller", "make the skirting a little higher", "raise the boards a little", "make the trees much taller"):
            for (what, _), values in self.said(text)[0].items():
                table = looks.kind_of(what)["set"]
                for key, value in values.items():
                    steps = (value - table[key]["low"]) / table[key]["step"]
                    self.assertAlmostEqual(steps, round(steps), 6, f"{text}: {what} {key} {value}")
                    self.assertNotEqual(value, table[key]["start"], text)
        self.assertEqual(self.said("make the windows in the library 2.43 m wide")[0], {("window", self.of("library")): {"wide": 2.43}})  # who says a number gets it

    def test_what_cannot_be_is_said(self) -> None:
        for text, here, says in (("take the sofa away", "101", "there is no sofa in 101"), ("make the door in room 101 wider", "", "comes from the plan"), ("make the lamps on floor 9 blue", "", "no floor 9"), ("make the windows in the swimming pool wider", "", "no room called"),
                                 ("make the chairs in room 101 bigger", "", "come with their desks")):
            with self.subTest(text=text), self.assertRaises(ValueError) as caught:
                self.said(text, here=here)
            self.assertIn(says, str(caught.exception))

    def test_other_wishes_stay_what_they_were(self) -> None:
        colour_of = lambda words: next((c for name, c in COLOURS.items() if name in words), "")  # noqa: E731
        for text in ("paint the walls of the library blue", "make the floor of the library wood", "put a plant in the library", "make the doors always open", "put our logo over the entrance", "paint the library blue", "call the hall \"Main lobby\"",
                     "when somebody uses the clock show \"Hello\"", "play the welcome video in the hall", "tag the library as quiet", "open the door", "welcome people with good morning"):
            self.assertIsNone(part_words.step(text, colour_of), text)

    def test_a_model_can_do_no_more_than_a_person(self) -> None:
        def ask(answer: dict) -> dict:
            return wish("qwertz zuiop", {}, self.parts, {}, ask=lambda question: ({"steps": [answer]}, "a model"))["content"]

        self.assertEqual(ask({"do": "part", "what": "windows", "where": "the library", "set": {"wide": 2}})["looks"], [_look("window", self.of("library"), wide=2.0)])
        self.assertEqual(ask({"do": "part", "what": ["lamp"], "where": "", "set": {"color": "#112233", "onclick": "x"}})["looks"], [_look("lamp", color="#112233")])
        for bad in ({"wide": 500}, {"color": "url(x)"}, {"script": "x"}, {}, "x"):
            with self.assertRaises(ValueError):
                ask({"do": "part", "what": "window", "where": "the library", "set": bad})
        with self.assertRaises(ValueError):
            ask({"do": "part", "what": "rocket", "where": "", "set": {"wide": 2}})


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
        for kind, there in said["rooms"].items():  # what part_words.py believes to be in a room, so that nobody hears of a sofa that was never there
            for what in there:
                if what.startswith("thing:") or what in ("board", "curtain", "poster", "sign", "cabin", "liftdoor", "stairs", "entrance"):
                    self.assertTrue(what in ("thing:switches",) or kind in part_words._THERE.get(what, ()), f"{what} is in a {kind}, and part_words.IN_ROOMS does not know it")
        for what, seat in part_words.CHAIRS_IN.items():
            self.assertIn(seat, said["palettes"][what], f"the chair of {what} has another colour")
        made = checked({"looks": said["examples"][:looks.MOST_LOOKS]}, {})["looks"]  # what can be drawn is what the server takes
        self.assertGreater(len(made), 70)
        for what in ("wall", "floor", "ceiling", "skirting", "lamp", "window", "curtain", "door", "entrance", "liftdoor", "cabin", "stairs", "poster", "sign", "board", "facade", "band", "parapet", "roof", "roofhouse", "nameplate", "pipe", "lawn", "apron",
                     "path", "bed", "hills", "thing:chair", "thing:tree", "thing:solar_panel", "thing:clock"):
            if what != "thing:chair":
                self.assertIn(what, said["counts"]["kinds"], f"no {what} anywhere")


if __name__ == "__main__":
    unittest.main()

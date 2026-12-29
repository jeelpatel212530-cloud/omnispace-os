"""A wish in people's own words becomes a draft of a building in 3D: by rules without a model, and with a model that can never bring in more than the editor offers."""

import json
import unittest
from unittest.mock import patch

from backend import interiors as rules
from backend.interior_words import WISH, by_rules, for_the_assistant, wish
from tests.campus_case import COLLEGE
from tests.test_building_plans import planned
from tests.test_interiors import FILM, TestWhoMay

LAYOUT = planned("A three-floor academic building with 4 classrooms for 50 on each floor, a library for 80, a canteen for 80, 3 offices, two staircases, a lift and three entrances")[0]
FILES = {n: {"file_id": n, "kind": k, "name": m, "added_at": n} for n, k, m in (("f1", "video", "Welcome film"), ("f2", "picture", "Open day poster"), ("f3", "sound", "Bell"), ("f4", "picture", "River"))}


def ids(kind: str) -> list:
    return [p["id"] for p in LAYOUT["parts"] if p["kind"] == kind]


def asked(text: str, content: dict | None = None, **more) -> dict:
    return wish(text, content or {}, LAYOUT["parts"], FILES, **more)


class TestRules(unittest.TestCase):
    def test_the_example_of_the_brief(self) -> None:
        made = asked("put our logo over the entrance and play the welcome video in the hall")
        logo, screen = made["content"]["items"]
        self.assertEqual((logo["kind"], logo["spot"]), ("logo", "entrance"))
        self.assertEqual((screen["shows"], screen["file"]), ("video", "f1"))
        self.assertIn(screen["part"], ids("lobby") + ids("corridor"))
        self.assertNotIn("Not done", made["said"])

    def test_many_ways_to_say_it(self) -> None:
        library, canteen = ids("library")[0], ids("canteen")[0]
        cases = {
            "Hang the open day poster in the canteen": lambda c: c["items"][0]["file"] == "f2" and c["items"][0]["part"] == canteen,
            "put two sofas and a plant in the library": lambda c: [i["thing"] for i in c["items"]] == ["sofa", "sofa", "plant"],
            "add a notice \"Exam. Quiet, please\" in every classroom": lambda c: {i["part"] for i in c["items"]} == set(ids("classroom")) and c["items"][0]["text"] == "Exam. Quiet, please",
            "paint the walls of the canteen light green and make the floor of the library wood": lambda c: c["rooms"] == {canteen: {"wall": "#cfe3d3"}, library: {"floor": "wood"}},
            "doors always open": lambda c: c["settings"]["doors"] == "open",
            "welcome visitors with \"Good morning!\"": lambda c: c["settings"]["welcome"] == "Good morning!",
            "call the corridor on floor 2 \"Upper street\"": lambda c: list(c["settings"]["names"].values()) == ["Upper street"],
            "play https://media.example.edu/tour.mp4 on the screen in the canteen": lambda c: c["items"][0]["url"] == "https://media.example.edu/tour.mp4" and c["items"][0]["part"] == canteen,
            "when somebody enters the library show \"Please be quiet\" and switch off the lights": lambda c: c["rules"][0]["when"] == {"does": "enter", "what": f"room:{library}"} and [a["do"] for a in c["rules"][0]["then"]] == ["text", "light"],
            "When someone uses the counter, say \"What would you like?\" and show the way to the library": lambda c: c["rules"][0]["when"]["what"] == "thing:counter" and c["rules"][0]["then"][1] == {"do": "way", "part": library},
            "when somebody comes into the building show \"Hello\" once": lambda c: c["rules"][0]["when"]["does"] == "start" and c["rules"][0]["once"],
        }
        for text, right in cases.items():
            made = asked(text)
            self.assertTrue(right(made["content"]), (text, made))
            self.assertEqual(rules.checked(made["content"], FILES), made["content"])

    def test_what_cannot_be_done_is_said(self) -> None:
        for text, says in (("play the football film in the hall", "no video of this name"), ("put a sofa in the planetarium", "no room called"), ("make it rain in the library", "do not understand"), ("remove the logo", "no 'logo' of yours"), ("", "do not know")):
            with self.assertRaises(ValueError) as caught:
                asked(text)
            self.assertIn(says, str(caught.exception), text)
        half = asked("put a sofa in the library and play the football film in the hall")
        self.assertIn("Not done", half["said"])
        self.assertEqual(len(half["content"]["items"]), 1)

    def test_it_can_be_taken_away_again(self) -> None:
        made = asked("put our logo in the canteen and hang the river picture in the library")["content"]
        left = asked("remove the logo in the canteen", made)["content"]
        self.assertEqual([i["kind"] for i in left["items"]], ["picture"])

    def test_names_and_tags_of_the_building_are_saved_apart(self) -> None:
        made = asked("tag the building as science, open late")
        self.assertEqual(made["elsewhere"], [{"space_id": "", "said": "the building", "tags": ["science", "open late"]}])
        self.assertEqual(made["content"], rules.EMPTY)


class TestWithAModel(unittest.TestCase):
    TEXT = "Mach die Bibliothek gemütlicher und zeig unser Logo am Eingang"

    def test_it_only_proposes_from_the_lists(self) -> None:
        said = {"steps": [
            {"do": "add", "kind": "logo", "where": "entrance"}, {"do": "add", "kind": "thing", "thing": "sofa", "where": "Library", "count": 500, "onclick": "x"},
            {"do": "add", "kind": "html", "where": "Library", "text": "<script>"}, {"do": "run", "code": "rm"}, {"do": "add", "kind": "thing", "thing": "rocket", "where": "Library"},
            {"do": "rule", "when": "enter", "where": "Library", "then": [{"do": "link", "url": "javascript:alert(1)"}]}, {"do": "add", "kind": "picture", "file": "secret of another college", "where": "Library"},
            {"do": "rule", "when": "enter", "where": "Library", "then": [{"do": "text", "text": "Willkommen", "html": "<b>"}]}, "nonsense", {"do": "add", "kind": "screen", "url": "http://169.254.169.254/", "where": "Library"},
        ]}
        asks: list = []
        made = asked(self.TEXT, ask=lambda q: asks.append(q) or (said, "a model"))
        kinds = [i["kind"] for i in made["content"]["items"]]
        self.assertEqual((kinds.count("logo"), kinds.count("thing"), len(kinds)), (1, 12, 13))
        self.assertEqual([r["then"] for r in made["content"]["rules"]], [[{"do": "text", "text": "Willkommen"}]])
        self.assertNotRegex(json.dumps(made["content"]), "onclick|script|html|169.254")
        self.assertIn("Not done", made["said"])
        self.assertIn(self.TEXT, asks[0])

    def test_the_model_is_only_asked_for_what_the_rules_do_not_know(self) -> None:
        def never(_q: str) -> tuple:
            raise AssertionError("asked")
        asked("put a plant in the library", ask=never)
        for answer in (None, {}, {"steps": "x"}, {"steps": []}):
            with self.assertRaises(ValueError):
                asked(self.TEXT, ask=lambda _q, a=answer: (a, "m"))

    def test_the_prompt_names_what_the_program_knows(self) -> None:
        for word in ("logo|picture|screen|text|stand|thing", "start|enter|leave|near|touch", "near|touch|open"):
            self.assertIn(word, WISH.text)


class TestSaidToTheAssistant(unittest.TestCase):
    def test_which_sentences_are_meant(self) -> None:
        one, two = [{"building_id": "b1", "name": "Science Block"}], [{"building_id": "b1", "name": "Science Block"}, {"building_id": "b2", "name": "East Wing"}]
        text, button = for_the_assistant(one, "Put our logo over the entrance and play the welcome video in the hall", True)
        self.assertEqual(button["building_id"], "b1")
        self.assertIn("nothing changes for others", text)
        _, button = for_the_assistant(two, "hang the river poster in the library of East Wing", True)
        self.assertEqual((button["building_id"], button["text"]), ("b2", "hang the river poster in the library"))
        self.assertIsNone(for_the_assistant(two, "put our logo over the entrance", True)[1])
        self.assertIsNone(for_the_assistant(one, "put our logo over the entrance", False)[1])
        for other in ("is there a video projector in A101?", "book a room with a video screen for tomorrow", "report a fault: the poster in A101 fell down", "when does the library open?", "what is on in A101?", "show me the way to the library"):
            self.assertIsNone(for_the_assistant(one, other, True), other)

    def test_clauses_keep_what_is_in_quotation_marks(self) -> None:
        steps, unread = by_rules("write \"Open, and free. Come in!\" in the hall")
        self.assertEqual((steps[0]["text"], unread), ("Open, and free. Come in!", []))


class TestOnTheServer(TestWhoMay):
    """Everything of TestWhoMay once more would be too much: only what is new."""

    def test_a_wish_saves_nothing(self) -> None:
        self.upload(FILM, "Welcome.mp4")
        ask = {"text": "play the welcome video in the library", "content": {}}
        made = self.call("POST", f"{self.at_building}/wish", self.admin, ask)
        self.assertEqual(made.status_code, 200, made.text)
        self.assertEqual(made.json()["content"]["items"][0]["part"], self.part)
        self.assertEqual(self.call("GET", self.at_building, self.student).json()["items"], [])
        self.assertEqual(self.save(made.json()["content"], 0)["version"], 1)
        self.assertEqual(self.call("POST", f"{self.at_building}/wish", self.teacher, ask).status_code, 403)
        self.assertEqual(self.call("POST", f"{self.at_building}/wish", self.admin, {**ask, "text": "make it fly"}).status_code, 400)

    def test_the_model_of_the_institution_is_asked(self) -> None:
        class Model:
            name = "test"
            seconds = 1.0

            def chat(self, messages: list, *_args: object, **_more: object) -> dict:
                assert messages[0]["content"] == WISH.text
                return {"content": 'Sure: {"steps": [{"do": "add", "kind": "thing", "thing": "plant", "where": "library"}]}'}

        from backend.deps import interiors
        with patch.object(interiors.models, "order", return_value=["local"]), patch.object(interiors.models, "one", return_value=[Model()]):
            made = self.call("POST", f"{self.at_building}/wish", self.admin, {"text": "etwas Grünes in die Bibliothek", "content": {}}).json()
        self.assertEqual((made["content"]["items"][0]["thing"], made["model"]), ("plant", "test"))

    def test_the_assistant_offers_it(self) -> None:
        said = self.call("POST", "/api/v1/copilot/chat", self.admin, {"tenant_id": COLLEGE, "role": "CENTRAL_ADMIN", "prompt": "put our logo over the entrance of East Wing"}).json()
        self.assertEqual((said["ui_action"]["type"], said["ui_action"]["building_id"], said["changed"]), ("change_3d", self.building, False))
        said = self.call("POST", "/api/v1/copilot/chat", self.student, {"tenant_id": COLLEGE, "role": "STANDARD_USER", "prompt": "put our logo over the entrance of East Wing"}).json()
        self.assertIsNone(said["ui_action"])


for _name in [n for n in dir(TestWhoMay) if n.startswith("test_")]:  # they run in test_interiors.py
    setattr(TestOnTheServer, _name, None)
del TestWhoMay


if __name__ == "__main__":
    unittest.main()

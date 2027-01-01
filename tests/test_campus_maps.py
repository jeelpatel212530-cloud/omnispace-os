"""The map of a campus: an invented one goes in, and its places stand in the 3D campus where they stand on the map."""

import base64
import unittest

import cv2
import numpy as np

from backend import word_reading
from tests.campus_case import COLLEGE, CampusCase

METRE = 2.0  # pixels for a metre
# name, kind in the app, colour (blue, green, red), x, y, width and depth on the picture
PLACES = (
    ("Faculty of Science", "building", (120, 170, 240), 140, 150, 330, 110), ("Faculty of Law", "building", (120, 170, 240), 560, 150, 260, 110), ("Library Centre", "library", (120, 170, 240), 920, 150, 240, 110),
    ("Boys Hostel", "hostel", (200, 150, 220), 140, 380, 240, 90), ("Girls Hostel", "hostel", (200, 150, 220), 480, 380, 240, 90), ("Canteen", "canteen", (110, 220, 245), 820, 380, 180, 90),
    ("Parking", "parking", (190, 190, 190), 1100, 380, 200, 120), ("Football Ground", "playground", (130, 205, 140), 140, 620, 354, 186), ("Central Garden", "garden", (130, 205, 140), 700, 620, 300, 150),
)


def drawn() -> np.ndarray:
    sheet = np.full((960, 1440, 3), 255, np.uint8)
    cv2.rectangle(sheet, (60, 300), (1380, 335), (170, 170, 235), -1)
    for name, _, colour, x, y, w, d in PLACES:
        cv2.rectangle(sheet, (x, y), (x + w, y + d), colour, -1)
        cv2.rectangle(sheet, (x, y), (x + w, y + d), (40, 40, 40), 2)
        cv2.putText(sheet, name, (x + 14, y + d // 2 + 8), (20, 20, 20), cv2.FontFace("sans"), 26)
    return sheet


def file_of(picture: np.ndarray) -> str:
    return base64.b64encode(cv2.imencode(".png", picture)[1]).decode()


@unittest.skipUnless(word_reading.can_read(), "the program that reads letters is not installed")
class TestCampusMap(CampusCase):
    BASE = f"/api/v1/campus/{COLLEGE}"

    def read(self, **more) -> dict:
        answer = self.call("POST", f"{self.BASE}/map/read", self.admin, {"filename": "map.png", "file_base64": file_of(drawn()), **more})
        self.assertEqual(answer.status_code, 200, answer.text)
        return answer.json()

    def test_from_the_picture_to_the_3d_campus(self) -> None:
        before = len(self.store.buildings)
        found = self.read()
        self.assertEqual(len(self.store.buildings), before)  # only looked at
        self.assertEqual({p["name"]: p["kind"] for p in found["places"]}, {name: kind for name, kind, *_ in PLACES})
        self.assertAlmostEqual(found["metre"], METRE, delta=0.06)  # from the football ground
        self.assertIn("Football Ground", " ".join(found["notes"]))
        self.assertTrue(any("guesses" in n for n in found["notes"]))
        answer = self.call("POST", f"{self.BASE}/map/add", self.admin, {k: found[k] for k in ("size", "metre", "places")})
        self.assertEqual((answer.status_code, answer.json()["added"]), (200, len(PLACES)), answer.text)
        scene = self.call("GET", f"/api/v1/spatial/{COLLEGE}/scene-3d", self.admin).json()
        stands = {b["name"]: (b["origin"]["x"], b["origin"]["z"]) for b in scene["buildings_3d"]} | {a["name"]: (a["coords_3d"]["x"], a["coords_3d"]["z"]) for a in scene["campus_areas_3d"]}
        for name, _, _, x, y, w, d in PLACES:
            with self.subTest(name):
                self.assertAlmostEqual(stands[name][0], (x + w / 2 - 720) / METRE, delta=4)
                self.assertAlmostEqual(stands[name][1], (y + d / 2 - 480) / METRE, delta=4)
        [ground] = [a for a in scene["campus_areas_3d"] if a["name"] == "Football Ground"]
        self.assertAlmostEqual(ground["coords_3d"]["w"], 177, delta=5)
        again = self.read()
        self.assertTrue(all(p["there"] for p in again["places"]))  # known by their names now

    def test_the_width_that_somebody_knows_counts(self) -> None:
        found = self.read(long=1440)
        self.assertEqual((found["metre"], found["metre_from"]), (1, "you"))

    def test_all_or_nothing(self) -> None:
        found, before = self.read(), len(self.store.buildings)
        for wrong, says in (({"name": " "}, "no name"), ({"name": "faculty of law"}, "Two places"), ({"kind": "castle"}, "not known"), ({"floors": 60, "kind": "other"}, "")):
            places = [dict(p) for p in found["places"]]
            places[-1].update(wrong)
            answer = self.call("POST", f"{self.BASE}/map/add", self.admin, {"size": found["size"], "metre": found["metre"], "places": places})
            if says:
                self.assertEqual(answer.status_code, 400, answer.text)
                self.assertIn(says, answer.text)
                self.assertEqual(len(self.store.buildings), before)

    def test_what_is_no_map(self) -> None:
        for picture in (np.full((600, 800, 3), 255, np.uint8), np.random.default_rng(1).integers(0, 255, (300, 300, 3)).astype(np.uint8)):
            answer = self.call("POST", f"{self.BASE}/map/read", self.admin, {"filename": "map.png", "file_base64": file_of(picture)})
            self.assertEqual(answer.status_code, 400, answer.text)
            self.assertIn("does not look like the map", answer.text)
        self.assertEqual(self.call("POST", f"{self.BASE}/map/read", self.admin, {"filename": "map.png", "file_base64": "bm8="}).status_code, 400)

    def test_only_who_may_change_the_campus(self) -> None:
        for person in (self.student, self.teacher):
            self.assertEqual(self.call("POST", f"{self.BASE}/map/read", person, {"filename": "map.png", "file_base64": file_of(drawn())}).status_code, 403)


if __name__ == "__main__":
    unittest.main()

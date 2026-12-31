"""What an institution puts into its buildings in 3D: who may, what is accepted, what is never accepted, and that nobody sees another institution's files."""

import base64
import copy
import json
import os
import re
import struct
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from backend import interiors as rules
from backend import own_files
from backend.deps import persistence
from backend.own_tags import checked_tags
from tests.campus_case import COLLEGE, CampusCase

ROOT = Path(__file__).resolve().parent.parent
BASE = f"/api/v1/interiors/{COLLEGE}"
FILM = (ROOT / "scripts" / "tryout_3d" / "welcome.mp4").read_bytes()


def picture(kind: str = ".png", wide: int = 300, high: int = 200, clear: bool = False) -> bytes:
    a = np.zeros((high, wide, 4 if clear else 3), np.uint8)
    a[: high // 2] = 200
    return bytes(cv2.imencode(kind, a)[1])


def wav() -> bytes:
    return b"RIFF" + struct.pack("<I", 36 + 200) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 8000, 16000, 2, 16) + b"data" + struct.pack("<I", 200) + bytes(200)


def box(name: bytes, content: bytes) -> bytes:
    return struct.pack(">I4s", len(content) + 8, name) + content


FILES = {"fpic": {"file_id": "fpic", "kind": "picture", "name": "River"}, "ffilm": {"file_id": "ffilm", "kind": "video", "name": "Welcome"}, "fbell": {"file_id": "fbell", "kind": "sound", "name": "Bell"}}
SCREEN = {"id": "s1", "kind": "screen", "part": "p1", "shows": "video", "file": "ffilm", "name": "Welcome"}


class TestWhatIsAccepted(unittest.TestCase):
    def one(self, **more) -> dict:
        return rules.checked({"items": [{"id": "a", "part": "p1", **more}]}, FILES)["items"][0]

    def refused(self, content: dict, says: str = "") -> None:
        with self.assertRaises(ValueError) as caught:
            rules.checked(content, FILES)
        self.assertIn(says, str(caught.exception))

    def test_the_example_of_the_file_to_try_is_valid(self) -> None:
        text = (ROOT / "scripts" / "tryout_3d" / "blue_kestrel.json").read_text(encoding="utf-8").replace("@", "p-")
        given = json.loads(text)
        kinds = {"welcome": "video", "bell": "sound"}
        files = {f: {"file_id": f, "name": f, "kind": kinds.get(f, "picture")} for f in rules.files_in(given)}
        made = rules.checked(given, files)
        self.assertEqual((len(made["items"]), len(made["rules"])), (len(given["items"]), len(given["rules"])))
        self.assertEqual(rules.checked(made, files), made)  # what was saved can be saved again

    def test_only_what_is_known_is_kept(self) -> None:
        item = self.one(kind="text", title="Hello", onclick="alert(1)", html="<b>x</b>", style="x", side="N", at=2)
        self.assertEqual(item, {"id": "a", "kind": "text", "part": "p1", "side": "N", "at": 2.0, "high": 1.7, "wide": 1.2, "title": "Hello"})
        made = rules.checked({"script": "alert(1)", "settings": {"evil": 1}}, {})
        self.assertEqual(made, rules.EMPTY)

    def test_text_stays_text(self) -> None:
        self.assertEqual(self.one(kind="text", text="<script>alert(1)</script>")["text"], "<script>alert(1)</script>")  # the page writes it as text, never as HTML

    def test_what_cannot_be(self) -> None:
        for item, says in (
            ({"kind": "html"}, "not on the list"), ({"kind": "text"}, "Write something"), ({"kind": "thing", "thing": "rocket", "x": 1, "y": 1}, "not on the list"),
            ({"kind": "picture", "file": "other"}, "not there any more"), ({"kind": "picture", "file": "ffilm"}, "a picture belongs here"), ({"kind": "picture", "url": "https://example.com/a.png"}, "not there"),
            ({"kind": "screen", "shows": "page"}, "not on the list"), ({"kind": "thing", "thing": "sofa", "x": float("nan"), "y": 1}, "a number"), ({"kind": "text", "title": "x", "wide": 100}, "width"),
            ({"kind": "text", "title": "x", "color": "red;background:url(x)"}, "#2563eb"), ({"kind": "text", "title": "x", "part": "../../x"}, "proper name"),
        ):
            self.refused({"items": [{"id": "a", "part": "p1", **item}]}, says)
        self.refused({"items": [SCREEN, SCREEN]}, "twice")
        self.refused({"items": [{**SCREEN, "id": f"s{n}"} for n in range(rules.MOST_ITEMS + 1)]}, "At most")
        self.refused({"settings": {"welcome": "x" * 200_000}}, "too much")

    def test_web_addresses(self) -> None:
        for good in ("https://media.example.edu/tour.mp4", "https://campus.local:8443/a%20b.mp4?x=1"):
            self.assertEqual(rules.web_address(good), good)
        for bad in ("http://example.edu/a.mp4", "javascript:alert(1)", "data:text/html,x", "https://", "https://user:word@example.edu/a", "https://example.edu/a b", "//example.edu/a", "https://example.edu/\"onload=", "file:///etc/passwd", ""):
            with self.assertRaises(ValueError, msg=bad):
                rules.web_address(bad)

    def test_rules(self) -> None:
        def rule(does: str, what: str, *then: dict, **more) -> dict:
            return {"items": [SCREEN], "rules": [{"id": "r1", "when": {"does": does, "what": what}, "then": list(then), **more}]}

        text = {"do": "text", "text": "Hello"}
        made = rules.checked(rule("enter", "kind:library", text, {"do": "light", "on": False}, {"do": "play", "item": "s1"}, {"do": "link", "url": "https://example.edu/x", "text": "More"}, once=True), FILES)["rules"][0]
        self.assertEqual(made["then"], [text, {"do": "light", "on": False}, {"do": "play", "item": "s1"}, {"do": "link", "url": "https://example.edu/x", "text": "More"}])
        self.assertTrue(made["once"])
        for good in (("near", "item:s1"), ("touch", "thing:counter"), ("touch", "item:s1"), ("leave", "room:p3"), ("enter", "tag:Quiet zone"), ("enter", "floor:2"), ("start", "")):
            rules.checked(rule(*good, text), FILES)
        for does, what, then, says in (
            ("run", "building", text, "not on the list"), ("enter", "building", {"do": "script", "code": "x"}, "not on the list"), ("near", "building", text, "comes near"), ("touch", "building", text, "choose the thing"),
            ("enter", "item:s1", text, "comes into"), ("touch", "item:gone", text, "not there any more"), ("enter", "building", {"do": "play", "item": "gone"}, "choose a screen"), ("enter", "building", {"do": "page", "page": "https://example.com"}, "not on the list"),
            ("enter", "building", {"do": "sound", "file": "fpic"}, "a sound belongs here"), ("enter", "building", {"do": "link", "url": "javascript:x"}, "https://"),
        ):
            self.refused(rule(does, what, then), says)
        self.refused(rule("start", ""), "between 1 and")

    def test_the_page_knows_the_same_lists(self) -> None:
        def names(file: str) -> str:
            return (ROOT / "frontend" / file).read_text(encoding="utf-8")

        engine = names("building_rules.js")
        self.assertEqual(set(re.findall(r"(\w+): \{ label: ", engine)), set(rules.ACTIONS))
        self.assertEqual(set(re.findall(r"(\w+): \"", engine.split("const WHEN = {")[1].split("}")[0])), set(rules.EVENTS))
        furniture = names("building_furniture.js") + names("building_fine.js")
        for thing in rules.THINGS:
            self.assertRegex(furniture, rf"(?m)^\s+{thing}\(")
        for surface in rules.SURFACES:
            self.assertIn(f'"{surface}"', names("building_furniture.js"))
        live = names("building_live.js")
        for thing in rules.USED:
            self.assertRegex(live, rf"\b{thing}\b")

    def test_tags(self) -> None:
        self.assertEqual(checked_tags([" step-free ", "Step-Free", "#quiet", "", "24/7"]), ["step-free", "quiet", "24/7"])
        for bad in ("<b>x</b>", "x" * 31):
            with self.assertRaises(ValueError):
                checked_tags([bad])


class TestFilesThemselves(unittest.TestCase):
    def test_a_video_loses_the_place_where_it_was_filmed(self) -> None:
        at = FILM.index(b"moov")
        size = struct.unpack(">I", FILM[at - 4:at])[0]
        secret = box(b"udta", box(b"\xa9xyz", b"\x00\x12\x15\xc7+10.0000+020.0000/"))
        with_place = FILM[:at - 4] + struct.pack(">I", size + len(secret)) + FILM[at:at - 4 + size] + secret + FILM[at - 4 + size:]
        film = own_files.look_through(with_place)
        self.assertNotIn(b"+10.0000", film.data)
        self.assertEqual(len(film.data), len(with_place))
        self.assertEqual((film.width, film.height, film.has_sound), (640, 360, False))
        self.assertAlmostEqual(film.seconds, 12, delta=0.2)

    def test_videos_that_do_not_play_everywhere_or_are_none(self) -> None:
        for data, says in ((FILM.replace(b"avc1", b"hvc1"), "HEVC"), (FILM.replace(b"avc1", b"mp4v"), "H.264"), (FILM[:5000], "broken"), (b"\x1aE\xdf\xa3" + bytes(90), "MP4")):
            with self.assertRaises(ValueError) as caught:
                own_files.look_through(data)
            self.assertIn(says, str(caught.exception))


class TestWhoMay(CampusCase):
    def setUp(self) -> None:
        super().setUp()
        plans = f"/api/v1/building-plans/{COLLEGE}"
        plan = self.call("POST", plans, self.admin, {"text": "two floor block called East Wing with 4 classrooms on each floor, a library, 1 lift"}).json()
        self.building = self.call("POST", f"{plans}/{plan['plan_id']}/publish", self.admin, {"version": 1}).json()["building_id"]
        self.at_building = f"{BASE}/buildings/{self.building}"
        self.part = next(p["id"] for p in plan["layout"]["parts"] if p["kind"] == "library") if "layout" in plan else "p5"

    def tearDown(self) -> None:
        with persistence.transaction_of(COLLEGE) as db:
            db.execute("DELETE FROM omnispace_files WHERE tenant_id = ?", (COLLEGE,))
        super().tearDown()

    def upload(self, data: bytes, name: str = "River.png", who: dict | None = None, status: int = 200) -> dict:
        res = self.call("POST", f"{BASE}/files", who or self.admin, {"name": name, "file_base64": base64.b64encode(data).decode()})
        self.assertEqual(res.status_code, status, res.text)
        return res.json()

    def save(self, content: dict, version: int, who: dict | None = None, status: int = 200) -> dict:
        res = self.call("PUT", self.at_building, who or self.admin, {"version": version, "content": content})
        self.assertEqual(res.status_code, status, res.text)
        return res.json()

    def notice(self, text: str = "Hello") -> dict:
        return {"items": [{"id": "n1", "kind": "text", "part": self.part, "text": text}]}

    def test_everybody_sees_it_and_only_the_admin_changes_it(self) -> None:
        self.assertEqual(self.save(self.notice(), 0)["version"], 1)
        for who in (self.manager, self.teacher, self.student):
            shown = self.call("GET", self.at_building, who).json()
            self.assertEqual((shown["name"], shown["items"][0]["text"]), ("North College", "Hello"))
            self.save(self.notice("Mine"), 1, who, 403)
            self.upload(picture(), who=who, status=403)
            for path in ("/lists", "/files", f"/buildings/{self.building}/earlier"):
                self.assertEqual(self.call("GET", BASE + path, who).status_code, 403, path)
        self.assertIn(self.call("GET", self.at_building, {}).status_code, (401, 403))

    def test_somebody_with_the_right_acts_as_the_admin_here(self) -> None:
        from backend.extra_rights import AT_ROUTE, role_at
        for route in (r for r, about in AT_ROUTE.items() if any(a.key == "decorate_buildings" for a in about)):
            self.assertEqual(role_at(route, "STANDARD_USER", {"decorate_buildings": True}), "CENTRAL_ADMIN")
            self.assertEqual(role_at(route, "STANDARD_USER", {}), "STANDARD_USER")

    def test_two_people_at_once_and_back_again(self) -> None:
        self.save(self.notice("One"), 0)
        self.save(self.notice("Two"), 1)
        self.save(self.notice("Late"), 1, status=409)
        earlier = self.call("GET", f"{self.at_building}/earlier", self.admin).json()["earlier"]
        self.assertEqual([e["version"] for e in earlier], [1, 0])
        draft = self.call("GET", f"{self.at_building}/earlier", self.admin, version=1).json()["content"]
        self.assertEqual(self.save(draft, 2)["items"][0]["text"], "One")
        self.assertEqual(self.save({k: v for k, v in draft.items()}, 3)["version"], 3)  # nothing changed, so nothing is saved

    def test_files_come_and_go(self) -> None:
        made = self.upload(picture(wide=3000, high=1500), "Our River.PNG")
        self.assertEqual((made["name"], made["kind"], made["type"], made["w"], made["h"]), ("Our River", "picture", "image/webp", 1600, 800))
        self.assertNotIn("tenant_id", made)
        film, sound = self.upload(FILM, "welcome.mp4"), self.upload(wav(), "bell.wav")
        self.assertEqual((film["kind"], film["w"], sound["kind"]), ("video", 640, "sound"))
        got = self.call("GET", f"{BASE}/files/{film['file_id']}", self.student)
        self.assertEqual((got.status_code, got.headers["content-type"], len(got.content)), (200, "video/mp4", len(FILM)))
        self.assertIn("private", got.headers["cache-control"])
        self.assertIn("default-src 'none'", got.headers["content-security-policy"])
        for asked, status, says in (("bytes=0-99", 206, f"bytes 0-99/{len(FILM)}"), ("bytes=100-", 206, f"bytes 100-{len(FILM) - 1}/{len(FILM)}"), ("bytes=-50", 206, f"bytes {len(FILM) - 50}-{len(FILM) - 1}/{len(FILM)}"), (f"bytes={len(FILM)}-", 416, f"bytes */{len(FILM)}")):
            part = self.call("GET", f"{BASE}/files/{film['file_id']}", {**self.student, "Range": asked})
            self.assertEqual((part.status_code, part.headers["content-range"]), (status, says))
        self.save({"items": [{"id": "s", "kind": "screen", "part": self.part, "shows": "video", "file": film["file_id"]}]}, 0)
        shown = self.call("GET", self.at_building, self.student).json()
        self.assertEqual(shown["files"][film["file_id"]]["seconds"], film["seconds"])
        no = self.call("DELETE", f"{BASE}/files/{film['file_id']}", self.admin)
        self.assertEqual(no.status_code, 400)
        self.assertIn("East Wing", no.json()["detail"])
        self.save({}, 1)
        self.assertEqual(self.call("DELETE", f"{BASE}/files/{film['file_id']}", self.admin).status_code, 200)
        self.assertEqual(self.call("GET", f"{BASE}/files/{film['file_id']}", self.student).status_code, 404)
        draft = self.call("GET", f"{self.at_building}/earlier", self.admin, version=1).json()["content"]
        self.assertEqual(draft["items"], [])  # its video is gone

    def test_files_that_are_refused(self) -> None:
        svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
        for data, name in ((svg, "logo.svg"), (svg, "logo.png"), (b"<html><script>x</script>", "a.mp4"), (b"MZ" + bytes(100), "a.png"), (b"%PDF-1.7", "a.pdf"), (picture()[:60], "half.png"), (b"", "none.png"), (b"\x89PNG\r\n\x1a\n" + bytes(8) + struct.pack(">II", 60000, 60000) + bytes(40), "bomb.png")):
            self.assertTrue(self.upload(data, name, status=400)["detail"], name)
        hidden = picture() + b"<script>alert(1)</script>"
        made = self.upload(hidden)
        self.assertNotIn(b"script", self.call("GET", f"{BASE}/files/{made['file_id']}", self.admin).content)

    def test_there_is_only_so_much_room(self) -> None:
        with self.settings(INTERIOR_FILES_MB="0.05"):
            self.assertIn("no room", self.upload(FILM, "a.mp4", status=400)["detail"])
        with self.settings(INTERIOR_VIDEO_MB="0.05"):
            self.assertIn("too large", self.upload(FILM, "a.mp4", status=400)["detail"])

    def settings(self, **values: str):
        from unittest.mock import patch
        return patch.dict("os.environ", values)

    def test_another_institution_sees_nothing_of_it(self) -> None:
        other = "south-college"
        self.store.organizations[other] = {**copy.deepcopy(self.store.organizations[COLLEGE]), "tenant_id": other, "name": "South College"}
        theirs = self.login("CENTRAL_ADMIN", other)
        made = self.upload(FILM, "a.mp4")
        self.save(self.notice(), 0)
        for path in (f"{BASE}/files/{made['file_id']}", self.at_building, f"{BASE}/files"):
            self.assertIn(self.call("GET", path, theirs).status_code, (403, 404), path)
        as_theirs = f"/api/v1/interiors/{other}"
        self.assertEqual(self.call("GET", f"{as_theirs}/files/{made['file_id']}", theirs).status_code, 404)
        self.assertEqual(self.call("GET", f"{as_theirs}/buildings/{self.building}", theirs).status_code, 404)
        self.assertEqual(self.call("DELETE", f"{as_theirs}/files/{made['file_id']}", theirs).status_code, 404)
        self.assertEqual(self.call("GET", f"{as_theirs}/files", theirs).json()["files"], [])
        building = self.call("POST", f"/api/v1/campus/{other}/buildings", theirs, {"tenant_id": other, "name": "South Block"}).json()["building"]["building_id"]
        stolen = {"items": [{"id": "s", "kind": "screen", "part": "p1", "shows": "video", "file": made["file_id"]}]}
        res = self.call("PUT", f"{as_theirs}/buildings/{building}", theirs, {"version": 0, "content": stolen})
        self.assertEqual(res.status_code, 400)
        self.assertIn("not there any more", res.json()["detail"])

    def test_files_come_back_with_a_backup(self) -> None:
        from backend import backup

        persistence.save_store(self.store)
        film = self.upload(FILM, "Welcome.mp4")
        with patch.dict(os.environ, {"BACKUP_KEY": "b" * 20 + "7Tz1" * 5}):
            document = backup.make(persistence, COLLEGE)
            with persistence.transaction_of(COLLEGE) as db:
                db.execute("DELETE FROM omnispace_files WHERE tenant_id = ?", (COLLEGE,))
            backup.restore(persistence, document, replace=True)
        with persistence.transaction_of(COLLEGE) as db:
            kept = db.execute("SELECT data FROM omnispace_files WHERE tenant_id = ? AND file_id = ?", (COLLEGE, film["file_id"])).fetchone()
        self.assertEqual(self.call("GET", f"{BASE}/files/{film['file_id']}", self.student).content, base64.b64decode(kept[0]))

    def test_a_building_has_a_name_and_tags_of_its_own(self) -> None:
        path = f"/api/v1/campus/{COLLEGE}/buildings/{self.building}"
        res = self.call("PATCH", path, self.admin, {"tenant_id": COLLEGE, "name": "Kestrel House", "labels": ["open late", "Open late", "science"]})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(self.call("GET", self.at_building, self.student).json()["building"], {"name": "Kestrel House", "tags": ["open late", "science"]})
        self.assertEqual(self.call("PATCH", path, self.manager, {"tenant_id": COLLEGE, "labels": ["x"]}).status_code, 403)
        self.assertEqual(self.call("PATCH", path, self.admin, {"tenant_id": COLLEGE, "labels": ["<img src=x>"]}).status_code, 400)
        building = next(b for b in self.state()["buildings"] if b["building_id"] == self.building)
        self.assertEqual(building["labels"], ["open late", "science"])
        space = next(s for s in self.store.spaces.values() if s["building_id"] == self.building)
        res = self.call("PATCH", f"/api/v1/spatial/{COLLEGE}/units/{space['space_id']}", self.admin, {"tenant_id": COLLEGE, "labels": ["quiet"]})
        self.assertEqual((res.status_code, res.json()["labels"]), (200, ["quiet"]))
        model = self.call("GET", f"/api/v1/buildings/{self.building}/model", self.student, tenant_id=COLLEGE).json()["model"]
        self.assertEqual(next(p for p in model["parts"] if p.get("space_id") == space["space_id"])["tags"], ["quiet"])


if __name__ == "__main__":
    unittest.main()

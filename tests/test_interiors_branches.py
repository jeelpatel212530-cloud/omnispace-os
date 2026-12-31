"""Buildings in 3D and branches of one organisation: what each branch puts into its buildings is its own, guests may look, and it goes along when a building moves."""

from __future__ import annotations

import base64
import os
from unittest.mock import patch

from backend.deps import persistence
from tests.campus_case import COLLEGE
from tests.test_access_control import OTHER
from tests.test_branches import BASE as BRANCHES
from tests.test_branches import BranchCase
from tests.test_interiors import FILM, picture
from tests.test_loaded_on_demand import RestCase

WORDS = "two floor block called {} with 4 classrooms on each floor, a library, 1 lift"


class Inside:
    """A building of each branch, made from a drawing, with a picture and words of its own."""

    def put_in_place(self) -> None:
        self.here, self.part = self.block(COLLEGE, self.admin, "East Wing")
        self.there, self.part_there = self.block(self.london, self.head_there, "River Wing")
        self.addCleanup(self.empty)

    def empty(self) -> None:
        for tenant in (COLLEGE, self.london):
            with persistence.transaction_of(tenant) as db:
                db.execute("DELETE FROM omnispace_files WHERE tenant_id = ?", (tenant,))

    def rows(self, tenant: str) -> set:
        with persistence.transaction_of(tenant) as db:
            return {r[0] for r in db.execute("SELECT file_id FROM omnispace_files WHERE tenant_id = ?", (tenant,)).fetchall()}

    def block(self, tenant: str, admin: dict, name: str) -> tuple:
        plans = f"/api/v1/building-plans/{tenant}"
        plan = self.ok(self.call("POST", plans, admin, {"text": WORDS.format(name)}))
        building = self.ok(self.call("POST", f"{plans}/{plan['plan_id']}/publish", admin, {"version": 1}))["building_id"]
        return building, next(p["id"] for p in plan["layout"]["parts"] if p["kind"] == "library")

    def send(self, tenant: str, admin: dict, data: bytes = b"", name: str = "River.png"):
        return self.call("POST", f"/api/v1/interiors/{tenant}/files", admin, {"name": name, "file_base64": base64.b64encode(data or picture()).decode()})

    def fit_out(self, tenant: str, admin: dict, building: str, part: str, version: int = 0, *files: str, words: str = "Welcome") -> dict:
        things = [{"id": f"p{n}", "kind": "picture", "part": part, "file": f, "side": "N", "at": n} for n, f in enumerate(files)]
        content = {"items": [{"id": "n1", "kind": "text", "part": part, "text": words}, *things]}
        return self.ok(self.call("PUT", f"/api/v1/interiors/{tenant}/buildings/{building}", admin, {"version": version, "content": content}))

    def seen(self, tenant: str, building: str, who: dict):
        return self.call("GET", f"/api/v1/interiors/{tenant}/buildings/{building}", who)

    def file(self, tenant: str, file_id: str, who: dict):
        return self.call("GET", f"/api/v1/interiors/{tenant}/files/{file_id}", who)


class TestEachBranchItsOwn(Inside, BranchCase):
    def setUp(self) -> None:
        super().setUp()
        self.put_in_place()

    def test_guests_look_and_change_nothing(self) -> None:
        shown, draft = (self.ok(self.send(self.london, self.head_there))["file_id"] for _ in range(2))
        self.fit_out(self.london, self.head_there, self.there, self.part_there, 0, shown, words="Good to see you by the river")
        for guest in (self.student, self.teacher):
            seen = self.ok(self.seen(self.london, self.there, guest))
            self.assertEqual((seen["items"][0]["text"], list(seen["files"])), ("Good to see you by the river", [shown]))
            self.assertEqual(self.file(self.london, shown, guest).status_code, 200)  # a player and a picture send no header, only the address
            self.assertEqual(self.file(self.london, draft, guest).status_code, 404)  # it is not in any building yet
            for method, path, body in (("GET", "/files", None), ("GET", "/lists", None), ("GET", f"/buildings/{self.there}/earlier", None), ("DELETE", f"/files/{shown}", None),
                                       ("PUT", f"/buildings/{self.there}", {"version": 1, "content": {}}), ("POST", f"/buildings/{self.there}/wish", {"text": "a plant", "content": {}})):
                self.assertEqual(self.call(method, f"/api/v1/interiors/{self.london}{path}", guest, body).status_code, 403, path)
            self.assertEqual(self.send(self.london, guest).status_code, 403)
        self.assertEqual(self.file(self.london, draft, self.teacher_there).status_code, 200)

    def test_a_branch_that_keeps_guests_out_shows_nothing(self) -> None:
        shown = self.ok(self.send(self.london, self.head_there))["file_id"]
        self.fit_out(self.london, self.head_there, self.there, self.part_there, 0, shown)
        self.ok(self.call("PATCH", f"{BRANCHES}/{self.london}", self.admin, {"visitors": False}))
        self.assertEqual((self.seen(self.london, self.there, self.student).status_code, self.file(self.london, shown, self.student).status_code), (403, 403))
        self.assertEqual(self.seen(self.london, self.there, self.admin).status_code, 200)

    def test_admins_of_a_branch_and_of_the_organisation(self) -> None:
        self.fit_out(self.london, self.admin, self.there, self.part_there, words="From the main branch")  # its admins are admins everywhere
        self.assertEqual(self.call("PUT", f"/api/v1/interiors/{COLLEGE}/buildings/{self.here}", self.head_there, {"version": 0, "content": {}}).status_code, 403)
        self.assertEqual(self.send(COLLEGE, self.head_there).status_code, 403)

    def test_files_of_one_branch_are_not_in_another(self) -> None:
        mine = self.ok(self.send(COLLEGE, self.admin))["file_id"]
        self.assertEqual(self.file(self.london, mine, self.admin).status_code, 404)
        res = self.call("PUT", f"/api/v1/interiors/{self.london}/buildings/{self.there}", self.admin, {"version": 0, "content": {"items": [{"id": "a", "kind": "picture", "part": self.part_there, "file": mine}]}})
        self.assertEqual(res.status_code, 400, res.text)
        for path in (f"/buildings/{self.here}", f"/files/{mine}"):  # nor in the address of the other branch, whatever the header says
            self.assertEqual(self.call("GET", f"/api/v1/interiors/{self.london}{path}", {**self.head_there, "X-Branch": COLLEGE}).status_code, 404)
            self.assertIn(self.call("GET", f"/api/v1/interiors/{OTHER}{path}", self.admin).status_code, (403, 404))

    def test_all_branches_together_have_a_limit(self) -> None:
        self.ok(self.send(COLLEGE, self.admin))
        size = next(iter(self.store.own_files.values()))["bytes"]
        with patch.dict(os.environ, INTERIOR_FILES_MB_ALL_BRANCHES=str(size * 2.5 / 1_000_000)):
            self.ok(self.send(self.london, self.head_there))
            res = self.send(self.london, self.head_there)
            self.assertEqual((res.status_code, "all branches together" in res.json()["detail"]), (400, True))


class Moving(Inside):
    def move(self, building: str):
        return self.call("POST", f"{BRANCHES}/move-building", self.admin, {"building_id": building, "to": self.london})

    def renumbered(self, building: str) -> None:
        with persistence.change(self.store, COLLEGE):
            self.store._assert_tenant(COLLEGE)
            for space in [s for s in self.store.spaces.values() if s["building_id"] == building]:
                space["code"] = f"E{space['code']}"

    def goes_along(self) -> None:
        second, part = self.block(COLLEGE, self.admin, "West Wing")
        both, only = (self.ok(self.send(COLLEGE, self.admin))["file_id"] for _ in range(2))
        film = self.ok(self.send(COLLEGE, self.admin, FILM, "Welcome.mp4"))["file_id"]
        self.fit_out(COLLEGE, self.admin, self.here, self.part, 0, only, words="Before")
        self.fit_out(COLLEGE, self.admin, self.here, self.part, 1, both, only, words="Our house")
        self.fit_out(COLLEGE, self.admin, second, part, 0, both)
        self.renumbered(self.here)
        content = self.file(COLLEGE, only, self.admin).content
        self.ok(self.move(self.here))
        seen = self.ok(self.seen(self.london, self.here, self.teacher_there))
        self.assertEqual((seen["items"][0]["text"], seen["version"], len(seen["files"]), len(seen["items"])), ("Our house", 2, 2, 3))
        self.assertFalse(set(seen["files"]) & {both, only})  # under numbers of the new branch
        self.assertEqual(self.file(self.london, seen["items"][2]["file"], self.teacher_there).content, content)
        self.assertEqual(self.seen(COLLEGE, self.here, self.student).status_code, 404)
        self.assertEqual((self.file(COLLEGE, only, self.admin).status_code, self.file(COLLEGE, both, self.admin).status_code), (404, 200))
        self.assertEqual(list(self.ok(self.seen(COLLEGE, second, self.student))["files"]), [both])
        self.assertEqual((self.rows(COLLEGE), self.rows(self.london)), ({both, film}, set(seen["files"])))
        back = self.ok(self.call("GET", f"/api/v1/interiors/{self.london}/buildings/{self.here}/earlier", self.head_there, version=1))["content"]
        self.assertEqual((back["items"][0]["text"], back["items"][1]["file"]), ("Before", seen["items"][2]["file"]))
        self.fit_out(self.london, self.head_there, self.here, self.part, 2, words="Now by the river")  # and the new branch goes on with it


class TestMoving(Moving, BranchCase):
    def setUp(self) -> None:
        super().setUp()
        self.put_in_place()

    def test_it_goes_along_with_its_files(self) -> None:
        self.goes_along()

    def test_an_earlier_picture_survives_a_move_without_appearing_to_guests(self) -> None:
        old, current = (self.ok(self.send(COLLEGE, self.admin))["file_id"] for _ in range(2))
        expected = self.file(COLLEGE, old, self.admin).content
        self.fit_out(COLLEGE, self.admin, self.here, self.part, 0, old, words=f"Reference {old}")
        self.fit_out(COLLEGE, self.admin, self.here, self.part, 1, current, words="Now")
        self.renumbered(self.here)
        self.ok(self.move(self.here))
        draft = self.ok(self.call("GET", f"/api/v1/interiors/{self.london}/buildings/{self.here}/earlier", self.head_there, version=1))["content"]
        self.assertEqual([i["kind"] for i in draft["items"]], ["text", "picture"])
        self.assertEqual(draft["items"][0]["text"], f"Reference {old}")
        restored = draft["items"][1]["file"]
        self.assertNotEqual(restored, old)
        self.assertEqual(self.file(self.london, restored, self.head_there).content, expected)
        self.assertEqual(self.file(self.london, restored, self.student).status_code, 404)
        self.assertNotIn(restored, self.ok(self.seen(self.london, self.here, self.student))["files"])
        self.assertEqual(self.rows(COLLEGE), set())
        self.assertEqual(len(self.rows(self.london)), 2)
        self.ok(self.call("PUT", f"/api/v1/interiors/{self.london}/buildings/{self.here}", self.head_there, {"version": 2, "content": draft}))
        self.assertEqual(self.file(self.london, restored, self.student).content, expected)

    def test_a_picture_kept_in_another_buildings_history_stays_there_too(self) -> None:
        second, part = self.block(COLLEGE, self.admin, "West Wing")
        shared = self.ok(self.send(COLLEGE, self.admin))["file_id"]
        self.fit_out(COLLEGE, self.admin, second, part, 0, shared)
        self.fit_out(COLLEGE, self.admin, second, part, 1)
        self.fit_out(COLLEGE, self.admin, self.here, self.part, 0, shared)
        self.renumbered(self.here)
        size = self.store.own_files[shared]["bytes"]
        with patch.dict(os.environ, INTERIOR_FILES_MB_ALL_BRANCHES=str(size * 1.5 / 1_000_000)):
            self.assertEqual(self.move(self.here).status_code, 409)
        self.assertEqual((self.rows(COLLEGE), self.rows(self.london)), ({shared}, set()))
        self.ok(self.move(self.here))
        draft = self.ok(self.call("GET", f"/api/v1/interiors/{COLLEGE}/buildings/{second}/earlier", self.admin, version=1))["content"]
        self.assertEqual(draft["items"][1]["file"], shared)
        self.assertEqual(self.file(COLLEGE, shared, self.admin).status_code, 200)
        self.assertEqual(len(self.rows(self.london)), 1)

    def test_only_the_history_needs_space_at_the_destination(self) -> None:
        file = self.ok(self.send(COLLEGE, self.admin))["file_id"]
        self.fit_out(COLLEGE, self.admin, self.here, self.part, 0, file)
        self.fit_out(COLLEGE, self.admin, self.here, self.part, 1)
        self.renumbered(self.here)
        with patch.dict(os.environ, INTERIOR_FILES_MB="0.00001"):
            self.assertEqual(self.move(self.here).status_code, 409)
        self.assertEqual((self.store.buildings[self.here]["tenant_id"], self.rows(COLLEGE), self.rows(self.london)), (COLLEGE, {file}, set()))
        self.ok(self.call("DELETE", f"/api/v1/interiors/{COLLEGE}/files/{file}", self.admin))
        self.ok(self.move(self.here))
        draft = self.ok(self.call("GET", f"/api/v1/interiors/{self.london}/buildings/{self.here}/earlier", self.head_there, version=1))["content"]
        self.assertEqual([i["kind"] for i in draft["items"]], ["text"])
        self.assertEqual(self.rows(self.london), set())

    def test_nothing_moves_if_the_files_do_not_fit(self) -> None:
        file = self.ok(self.send(COLLEGE, self.admin))["file_id"]
        self.fit_out(COLLEGE, self.admin, self.here, self.part, 0, file)
        self.renumbered(self.here)
        with patch.dict(os.environ, INTERIOR_FILES_MB="0.00001"):
            res = self.move(self.here)
        self.assertEqual((res.status_code, "do not fit there" in res.json()["detail"]), (409, True))
        self.assertEqual((self.store.buildings[self.here]["tenant_id"], self.store.interiors[self.here]["tenant_id"], self.rows(COLLEGE), self.rows(self.london)), (COLLEGE, COLLEGE, {file}, set()))


class TestNotLoaded(Moving, RestCase):
    """The same when neither branch is in memory: nobody may notice."""

    def setUp(self) -> None:
        super().setUp()
        self.put_in_place()
        self.restart()

    def test_it_goes_along_with_its_files(self) -> None:
        self.goes_along()
        self.restart()
        self.assertEqual(self.ok(self.seen(self.london, self.here, self.student))["items"][0]["text"], "Now by the river")

    def test_a_poster_and_a_slide_in_an_earlier_version_share_one_file_after_restart(self) -> None:
        image = self.ok(self.send(COLLEGE, self.admin))["file_id"]
        film = self.ok(self.send(COLLEGE, self.admin, FILM, "Welcome.mp4"))["file_id"]
        saved = self.file(COLLEGE, film, self.admin).content  # the upload removes metadata
        screens = [
            {"id": "a", "kind": "screen", "part": self.part, "shows": "video", "file": film, "poster": image},
            {"id": "b", "kind": "screen", "part": self.part, "shows": "pictures", "files": [image]},
        ]
        self.ok(self.call("PUT", f"/api/v1/interiors/{COLLEGE}/buildings/{self.here}", self.admin, {"version": 0, "content": {"items": screens}}))
        self.fit_out(COLLEGE, self.admin, self.here, self.part, 1)
        self.renumbered(self.here)
        self.restart()
        self.ok(self.move(self.here))
        self.restart()
        version = self.ok(self.call("GET", f"/api/v1/interiors/{self.london}/buildings/{self.here}/earlier", self.head_there, version=1))
        video, slides = version["content"]["items"]
        self.assertEqual(slides["files"], [video["poster"]])
        self.assertEqual(self.rows(self.london), {video["poster"], video["file"]})
        self.assertEqual(self.file(self.london, video["file"], self.head_there).content, saved)

    def test_a_guest_opens_a_building_that_is_not_loaded(self) -> None:
        shown = self.ok(self.send(self.london, self.head_there))["file_id"]
        self.fit_out(self.london, self.head_there, self.there, self.part_there, 0, shown)
        self.restart()
        self.assertEqual(self.file(self.london, shown, self.student).status_code, 200)
        self.restart()
        self.assertEqual(self.ok(self.seen(self.london, self.there, self.student))["building"]["name"], "River Wing")
        self.restart()
        wish = self.ok(self.call("POST", f"/api/v1/interiors/{self.london}/buildings/{self.there}/wish", self.head_there, {"text": "put two sofas in the library", "content": {}}))
        self.assertIn("sofa", str(wish).lower())

"""From an architect: reading drawings with their layers, laying them on each other, and keeping models and pictures exactly as they came."""

from __future__ import annotations

import base64
import functools
import hashlib
import importlib.util
import json
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

import backend.main as main_mod
from backend import architect_models, deps
from backend.architect import Architect
from backend.architect_files import read_layers
from backend.architect_layers import SYSTEMS, from_legend, guess, said_beside, thing_of
from backend.architect_store import PIECE
from backend.sealed_records import ChangedOutsideError
from scripts import architect_sample, architect_sample_3d
from tests.campus_case import COLLEGE, CampusCase

BASE = f"/api/v1/architect/{COLLEGE}"
drawings = functools.cache(architect_sample.files)
GROUND = ("kingfisher_ground_floor_architecture.dxf", "kingfisher_ground_floor_water_and_drainage.dxf", "kingfisher_ground_floor_electrical.dxf")


@functools.cache
def layers_of(name: str) -> dict:
    sheet = read_layers(name, drawings()[name])[0]
    return {**sheet, "by": {one["name"]: one for one in sheet["layers"]}}


class TestWhatALayerIs(unittest.TestCase):
    def test_names_of_offices(self) -> None:
        for name, kind in {
            "A-WALL": "walls", "P-DOMW-COLD": "cold_water", "P-DOMW-HOTW": "hot_water", "P-SANR": "drainage", "P-SANR-VENT": "vent", "P-STRM": "rain", "E-LITE": "lighting", "E-POWR": "power", "T-DATA": "data", "F-SPRN": "fire", "M-SUPP": "air",
            "site$0$A-WALL": "walls", "ColdWater": "cold_water", "Abwasser": "drainage", "Trinkwasser": "cold_water", "Steckdosen": "power", "rwp": "rain", "CCTV": "alarm", "Ground floor walls": "walls",
            "Layer7": "unknown", "0": "unknown", "": "unknown", "waterproofing": "unknown",
        }.items():
            with self.subTest(name):
                self.assertEqual(guess(name), kind)
                self.assertIn(kind, SYSTEMS)

    def test_words_beside_a_pipe(self) -> None:
        for text, said in {
            "%%c25 CW AT +2700 AFFL": {"size": 25.0, "height": 2.7}, "DN110 1:80": {"size": 110.0, "slope": 80.0}, "Ø 50 2%": {"size": 50.0, "slope": 50.0}, "RAINWATER DN160": {"size": 160.0}, "IL -0.85": {"height": -0.85},
            "3/4\"": {"size": 19.0}, "SCALE 1:100": {}, "Office 204": {}, "G01": {},
        }.items():
            with self.subTest(text):
                self.assertEqual(said_beside(text), said)
        self.assertEqual(said_beside("3C x 2.5 mm2"), {"cable": "3C x 2.5 mm2"})

    def test_symbols(self) -> None:
        self.assertEqual([thing_of(v).title if thing_of(v) else None for v in ("SOCKET_DOUBLE", "SWITCH_1G", "MSB switch board", "P-Basin 600", "Fan coil", "Arrow")], ["Socket", "Switch", "Distribution board", "Wash basin", "Fan", None])

    def test_a_legend_tells_what_a_color_is(self) -> None:
        layers = [{"lines": [[18.0, 9.0, 19.0, 9.0], [0.0, 0.0, 5.0, 0.0]]}]
        self.assertEqual(from_legend(layers, [("Drainage", 20.2, 9.0, 0.24)]), [(0, 0, "drainage", "Drainage")])
        self.assertEqual(from_legend(layers, [("Drainage", 20.2, 4.0, 0.24), ("Kitchen", 20.2, 9.0, 0.24)]), [])


class TestDrawings(unittest.TestCase):
    def test_a_dxf_keeps_every_layer_in_metres(self) -> None:
        sheet = layers_of(GROUND[1])
        self.assertEqual({n: one["kind"] for n, one in sheet["by"].items() if n.startswith("P-")}, {"P-DOMW-COLD": "cold_water", "P-DOMW-HOTW": "hot_water", "P-SANR": "drainage", "P-VENT": "vent", "P-FIXT": "fixtures", "P-STRM": "rain"})
        self.assertEqual((sheet["metre_from"], [round(sheet["walls"][k + 2] - sheet["walls"][k], 2) for k in (0, 1)]), ("units", [16.3, 10.3]))
        cold = sheet["by"]["P-DOMW-COLD"]
        line = max(cold["lines"], key=len)
        self.assertEqual([round(line[i + 2] - line[i], 2) for i in (0, 2, 4, 6)], [0.0, 2.1, 0.0, 2.2])  # as it was drawn, corner by corner
        self.assertEqual((cold["said"]["0"]["size"], cold["said"]["0"]["height"]), (25.0, 2.7))
        self.assertEqual([t["name"] for t in cold["things"]], ["WATER_RISER"])
        self.assertEqual({v["slope"] for v in sheet["by"]["P-SANR"]["said"].values()}, {80.0})
        self.assertEqual(sheet["left_out"], {})

    def test_a_pdf_with_layers_and_an_svg_say_the_same(self) -> None:
        for name in ("kingfisher_ground_floor_all.pdf", "kingfisher_ground_floor_all.svg"):
            with self.subTest(name):
                sheet = layers_of(name)
                kinds = {n: one["kind"] for n, one in sheet["by"].items()}
                self.assertEqual({k: kinds[k] for k in ("A-WALL", "P-SANR", "E-LITE", "Layer7")}, {"A-WALL": "walls", "P-SANR": "drainage", "E-LITE": "lighting", "Layer7": "unknown"})
                self.assertAlmostEqual(sheet["walls"][2] - sheet["walls"][0], 16.3, delta=0.05)

    def test_a_pdf_without_layers_is_told_by_its_legend(self) -> None:
        kinds = {one["kind"] for one in layers_of("kingfisher_ground_floor_colours_only.pdf")["layers"]}
        self.assertLessEqual({"cold_water", "hot_water", "drainage", "power", "lighting"}, kinds)

    def test_what_is_no_drawing(self) -> None:
        for name, data in (("plan.dxf", b"hello"), ("plan.pdf", b"%PDF-1.4 nothing"), ("plan.svg", b"<svg"), ("plan.dwg", b"AC1032" + b"\0" * 50), ("plan.txt", b"x")):
            with self.subTest(name), self.assertRaises(ValueError) as wrong:
                read_layers(name, data)
            self.assertGreater(len(str(wrong.exception)), 20)


class ArchitectCase(CampusCase):
    def setUp(self) -> None:
        super().setUp()
        self.id = self.ok("POST", "", {"name": " Kingfisher   House "})["project_id"]

    def ask(self, method: str, path: str = "", body: dict | None = None, who: dict | None = None):
        return self.call(method, f"{BASE}{path}", who or self.admin, body)

    def ok(self, method: str, path: str = "", body: dict | None = None) -> dict:
        res = self.ask(method, path, body)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def draw(self, name: str, as_name: str = ""):
        return self.ask("POST", f"/{self.id}/drawings", {"filename": as_name or name, "file_base64": base64.b64encode(drawings()[name]).decode()})

    def now(self) -> dict:
        return self.ok("GET", f"/{self.id}")

    def change(self, **does):
        return self.ask("POST", f"/{self.id}/change", {"version": self.now()["version"], "does": [does]})

    def pieces_there(self) -> int:
        with main_mod.persistence.transaction_of(COLLEGE) as db:
            return db.execute("SELECT COUNT(*) FROM omnispace_files WHERE tenant_id = ?", (COLLEGE,)).fetchone()[0]

    def bring(self, name: str, data: bytes, sha256: str = "", ends: bool = True):
        begun = self.ok("POST", f"/{self.id}/files", {"filename": name, "bytes": len(data), "sha256": sha256 or hashlib.sha256(data).hexdigest()})
        for n in range(begun["pieces"]):
            sent = self.client.request("PUT", f"{BASE}/{self.id}/files/{begun['file_id']}/pieces/{n}", content=data[n * PIECE:(n + 1) * PIECE], headers={**self.admin, "Content-Type": "application/octet-stream"})
            self.assertEqual(sent.status_code, 200, sent.text)
        return begun["file_id"], self.ok("POST", f"/{self.id}/files/{begun['file_id']}/done", {}) if ends else {}


class TestOneBuilding(ArchitectCase):
    def test_drawings_lie_on_each_other_by_their_walls(self) -> None:
        for name in (*GROUND, "kingfisher_first_floor_architecture.dxf"):
            self.assertEqual(self.draw(name).status_code, 200)
        project = self.now()
        self.assertEqual((project["name"], [s["level"] for s in project["sheets"]], [s["placed_from"] for s in project["sheets"]]), ("Kingfisher House", [0, 0, 0, 1], ["first", "walls", "walls", "walls"]))
        for s in project["sheets"]:  # the corner of the house is in the same place on each of them
            self.assertAlmostEqual(s["walls"][0] + s["dx"], 0, delta=0.011)
            self.assertAlmostEqual(s["walls"][1] + s["dy"], 0, delta=0.011)
        first, water, *_ = project["sheets"]
        self.assertFalse(any("again" in one for one in first["layers"]))
        self.assertEqual({one["name"] for one in water["layers"] if one.get("again") == first["sheet_id"]}, {"A-WALL", "A-GLAZ", "A-DOOR", "A-FLOR-STRS"})
        self.assertIn("OmniSpace does not know what 1 layer is", " ".join(n["text"] for n in project["notes"]))
        self.assertEqual(self.draw(GROUND[0]).status_code, 409)
        lines = self.ok("GET", f"/{self.id}/sheets/{water['sheet_id']}")
        self.assertEqual([len(one["lines"]) for one in lines["layers"]], [one["lines"] for one in water["layers"]])
        self.assertEqual(self.ok("GET")["projects"][0]["drawings"], 4)

    def test_a_person_has_the_last_word(self) -> None:
        self.draw(GROUND[1])
        self.draw(GROUND[2])
        water, wires = self.now()["sheets"]
        number = {one["name"]: n for n, one in enumerate(wires["layers"])}
        said = self.change(do="layer", sheet=wires["sheet_id"], layer=number["Layer7"], kind="gas").json()["sheets"][1]["layers"][number["Layer7"]]
        self.assertEqual((said["kind"], said["why"]), ("gas", "you"))
        said = self.change(do="layer", sheet=wires["sheet_id"], layer=number["Layer7"], height=2.4, size=32).json()["sheets"][1]["layers"][number["Layer7"]]
        self.assertEqual((said["height"], said["size"]), (2.4, 32))
        said = self.change(do="layer", sheet=wires["sheet_id"], layer=number["Layer7"], forget=["height"]).json()["sheets"][1]["layers"][number["Layer7"]]
        self.assertNotIn("height", said)
        project = self.change(do="layer", sheet=water["sheet_id"], layer=0, shown=False, everywhere=True).json()  # the layer of this name in both drawings
        self.assertEqual([s["layers"][0].get("shown") for s in project["sheets"]], [False, False])
        project = self.change(do="floor", level=0, name="Ground", storey=3.6).json()
        self.assertEqual(project["floors"], {"0": {"name": "Ground", "storey": 3.6}})
        project = self.change(do="sheet", sheet=wires["sheet_id"], level=2, dx=1.5, dy=-2).json()
        self.assertEqual([project["sheets"][1][k] for k in ("level", "level_from", "dx", "dy", "placed_from")], [2, "you", 1.5, -2, "you"])
        self.assertAlmostEqual(self.change(do="sheet", sheet=water["sheet_id"], length=32.6).json()["sheets"][0]["scale"], 2.0, places=3)
        for wrong in ({"do": "layer", "sheet": wires["sheet_id"], "layer": 99, "kind": "gas"}, {"do": "layer", "sheet": wires["sheet_id"], "layer": 0, "height": 2}, {"do": "layer", "sheet": wires["sheet_id"], "layer": number["Layer7"], "height": 99},
                      {"do": "layer", "sheet": wires["sheet_id"], "layer": 0, "kind": "magic"}, {"do": "floor", "level": 0, "storey": 99}, {"do": "sheet", "sheet": wires["sheet_id"], "level": 99}, {"do": "name", "name": " "}):
            with self.subTest(wrong):
                before = self.now()
                self.assertEqual(self.change(**wrong).status_code, 400)
                self.assertEqual(self.now(), before)
        old = self.ask("POST", f"/{self.id}/change", {"version": 1, "does": [{"do": "name", "name": "Other"}]})
        self.assertEqual(old.status_code, 409)

    def test_a_drawing_of_unknown_size_takes_that_of_the_others(self) -> None:
        self.draw(GROUND[0])
        with mock.patch.object(deps.architect, "_read", self._half):
            self.draw(GROUND[2])
        sheet = self.now()["sheets"][1]
        self.assertEqual((sheet["size_from"], sheet["placed_from"]), ("other drawing", "walls"))
        self.assertAlmostEqual(sheet["scale"], 2.0, places=2)

    @staticmethod
    def _half(name: str, data: bytes):
        about, lines = Architect._read(name, data)
        about = json.loads(json.dumps(about))
        for sheet in about:
            sheet.update(metre_from="guess", walls=[v / 2 for v in sheet["walls"]], walls_at=[[[at / 2, long / 2] for at, long in one] for one in sheet["walls_at"]])
        return about, lines

    def test_nobody_else_sees_where_the_pipes_are(self) -> None:
        self.draw(GROUND[1])
        sheet = self.now()["sheets"][0]["sheet_id"]
        other = self.login("CENTRAL_ADMIN", "apex-tech")
        for who in (self.manager, self.teacher, self.student, other):
            for method, path, body in (("GET", "", None), ("GET", f"/{self.id}", None), ("GET", f"/{self.id}/sheets/{sheet}", None), ("POST", f"/{self.id}/change", {"version": 2, "does": [{"do": "name", "name": "x"}]}), ("DELETE", f"/{self.id}", None)):
                self.assertEqual(self.ask(method, path, body, who).status_code, 403, (method, path))
        mine = self.call("GET", f"/api/v1/architect/apex-tech/{self.id}", other)
        self.assertEqual(mine.status_code, 404, mine.text)
        self.assertNotIn("architect_projects", json.dumps(self.state(self.student)))

    def test_every_way_in_is_closed_for_everybody_else(self) -> None:
        """All of them, as the server itself lists them: a new one cannot be forgotten here. Nothing may be seen, changed or left behind."""
        from backend.routers import architect as pages

        self.draw(GROUND[1])
        file_id, _ = self.bring("hall.png", small_picture())
        before = (self.now(), self.pieces_there())
        ids = {"{target_tenant_id}": COLLEGE, "{project_id}": self.id, "{sheet_id}": before[0]["sheets"][0]["sheet_id"], "{file_id}": file_id, "{number}": "0"}
        bodies = {"/drawings": {"filename": "a.dxf", "file_base64": "AAAA"}, "/change": {"version": before[0]["version"], "does": [{"do": "name", "name": "x"}]}, "/files": {"filename": "a.png", "bytes": 9, "sha256": "0" * 64}}
        tried = 0
        for route in pages.router.routes:
            path = route.path
            for name, value in ids.items():
                path = path.replace(name, value)
            body = next((b for end, b in bodies.items() if path.endswith(end)), {"name": "House"})
            for method in route.methods - {"HEAD"}:
                for who in (self.manager, self.teacher, self.student, self.login("CENTRAL_ADMIN", "apex-tech"), {}):
                    got = self.client.request(method, path, content=b"xx", headers={**who, "Content-Type": "application/octet-stream"}) if "/pieces/" in path else self.call(method, path, who, None if method in ("GET", "DELETE") else body)
                    self.assertIn(got.status_code, (403,) if who else (401, 403), (method, route.path, got.text[:200]))
                    tried += 1
        self.assertGreaterEqual(tried, 55)
        self.assertEqual((self.now(), self.pieces_there()), before)

    def test_what_is_deleted_is_gone(self) -> None:
        before = self.pieces_there()
        self.draw(GROUND[0])
        self.draw(GROUND[1])
        self.assertEqual(self.pieces_there(), before + 2)  # each of them once
        self.change(do="remove", sheet=self.now()["sheets"][0]["sheet_id"])
        self.assertEqual(self.pieces_there(), before + 1)
        self.bring("outside.jpg", small_picture())
        self.ok("DELETE", f"/{self.id}")
        self.assertEqual((self.pieces_there(), self.ok("GET")["projects"], self.ask("GET", f"/{self.id}").status_code), (before, [], 404))


@functools.cache
def small_picture(wide: int = 640, high: int = 480) -> bytes:
    import cv2
    import numpy as np

    return cv2.imencode(".png", np.random.default_rng(3).integers(0, 255, (high, wide, 3), np.uint8))[1].tobytes()


class TestModelsAndPictures(ArchitectCase):
    def test_a_picture_comes_out_as_it_went_in(self) -> None:
        data = small_picture(1600, 1100)
        self.assertGreater(len(data), PIECE)  # more than one piece
        file_id, project = self.bring("living room.png", data)
        about = project["files"][0]
        self.assertEqual({k: about[k] for k in ("kind", "name", "w", "h", "around", "type", "ready", "bytes")}, {"kind": "picture", "name": "living room", "w": 1600, "h": 1100, "around": False, "type": "image/png", "ready": True, "bytes": len(data)})
        seen = self.ask("GET", f"/{self.id}/files/{file_id}")
        self.assertEqual((seen.status_code, seen.headers["content-type"], seen.headers["content-length"]), (200, "image/png", str(len(data))))
        self.assertEqual(hashlib.sha256(seen.content).hexdigest(), hashlib.sha256(data).hexdigest())
        self.assertEqual(self.ask("GET", f"/{self.id}/files/{file_id}", who=self.student).status_code, 403)
        again = self.ask("POST", f"/{self.id}/files", {"filename": "living room.png", "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
        self.assertEqual(again.status_code, 409)

    def test_a_model_comes_out_as_it_went_in(self) -> None:
        data = architect_sample_3d.as_glb(64)
        file_id, project = self.bring("pavilion.glb", data)
        self.assertEqual({k: project["files"][0][k] for k in ("format", "triangles", "textures", "kind")}, {"format": "GLB", "triangles": 144, "textures": 2, "kind": "model"})
        self.assertEqual(self.ask("GET", f"/{self.id}/files/{file_id}").content, data)

    def test_the_platform_team_sees_nothing_even_with_permission(self) -> None:
        file_id, _ = self.bring("hall.png", small_picture())
        self.assertEqual(self.call("POST", f"/api/v1/platform-access/{COLLEGE}/allow", self.admin, {"who": "OWNER", "hours": 4, "can_change": True}).status_code, 200)
        owner = self.login("MASTER_OWNER", "omnispace-platform", "owner@example.com")
        self.assertEqual(self.call("GET", "/api/v1/state", owner, tenant_id=COLLEGE).status_code, 200)
        for method, path, body in (("GET", "", None), ("GET", f"/{self.id}", None), ("GET", f"/{self.id}/files/{file_id}", None), ("POST", "", {"name": "House"})):
            with self.subTest(f"{method} {path}"):
                self.assertEqual(self.ask(method, path, body, who=owner).status_code, 403)

    def test_whoever_has_only_the_database_sees_nothing(self) -> None:
        self.draw(GROUND[1])
        data = small_picture()
        file_id, _ = self.bring("hall.png", data)
        store = deps.architect.files
        with main_mod.persistence.transaction_of(COLLEGE) as db:
            rows = {row[0]: row[1] for row in db.execute("SELECT file_id, data FROM omnispace_files WHERE tenant_id = ?", (COLLEGE,)).fetchall()}
        self.assertGreaterEqual(len(rows), 2)
        for saved in rows.values():
            self.assertRegex(saved, r"^1\.[A-Za-z0-9+/]+=*$")
            raw = base64.b64decode(saved[2:])
            self.assertFalse(any(word in raw for word in (b"lines", b"AFFL", data[:24])))
        with mock.patch.object(store, "_folder", Path(__file__) / "none"):  # a place that cannot be made, so there is no copy on this computer
            self.assertEqual(store.piece(COLLEGE, file_id, 0), data)
            other = next(name for name in rows if not name.startswith(file_id))
            with main_mod.persistence.transaction_of(COLLEGE) as db:  # one piece in the place of another
                db.execute("UPDATE omnispace_files SET data = ? WHERE tenant_id = ? AND file_id = ?", (rows[other], COLLEGE, f"{file_id}.0"))
            self.assertRaises(ChangedOutsideError, store.piece, COLLEGE, file_id, 0)
        deps.tenant_vault._add_key(deps.tenant_vault.ensure_tenant_vault(COLLEGE), 2)  # a new key does not close what is there
        self.assertEqual(store.piece(COLLEGE, other.rpartition(".")[0], 0), store._open(COLLEGE, other, rows[other]))

    def test_points_join_the_pictures(self) -> None:
        room, _ = self.bring("room.png", small_picture(2000, 1000))
        garden, project = self.bring("garden.png", small_picture())
        self.assertEqual([f["around"] for f in project["files"]], [True, False])  # twice as wide as high: all around
        project = self.change(do="point", file=room, dx=0.25, dy=0.5, to=garden).json()
        project = self.change(do="point", file=garden, dx=0.5, dy=0.5, text="  The old   oak ").json()
        self.assertEqual([(p["file"], p["to"], p["text"]) for p in project["points"]], [(room, garden, ""), (garden, "", "The old oak")])
        for wrong in ({"file": room, "dx": 0.5, "dy": 0.5}, {"file": room, "dx": 1.5, "dy": 0.5, "text": "x"}, {"file": room, "dx": 0.5, "dy": 0.5, "to": room}):
            self.assertEqual(self.change(do="point", **wrong).status_code, 400)
        project = self.change(do="file", file=room, name="Living room", around=False, level=0, dx=4, dy=3.5).json()
        self.assertEqual([project["files"][0][k] for k in ("name", "around", "place")], ["Living room", False, {"level": 0, "x": 4, "y": 3.5}])
        project = self.change(do="file", file=garden, gone=True).json()
        self.assertEqual((len(project["files"]), project["points"]), (1, []))

    def test_what_arrives_broken_is_not_kept(self) -> None:
        before = self.pieces_there()
        _, project = self.bring("room.png", small_picture(), sha256="0" * 64)
        self.assertEqual((project["files"], "did not arrive" in project["refused"]), ([], True))
        _, project = self.bring("room.png", b"<svg onload='alert(1)'></svg>" * 9)
        self.assertIn("no JPEG, PNG or WebP", project["refused"])
        _, project = self.bring("house.glb", b"glTF" + b"\0" * 60)
        self.assertEqual((project["files"], bool(project["refused"])), ([], True))
        self.assertEqual(self.pieces_there(), before)
        for name, said in {"house.rvt": "Revit", "house.skp": "SketchUp", "plan.dwg": "DXF", "plan.dxf": "Drawings", "house.zip": "GLB or IFC"}.items():
            res = self.ask("POST", f"/{self.id}/files", {"filename": name, "bytes": 1000, "sha256": "0" * 64})
            self.assertEqual((res.status_code, said in res.json()["detail"]), (400, True), res.text)

    def piece(self, file_id: str, number: int, data: bytes):
        return self.client.request("PUT", f"{BASE}/{self.id}/files/{file_id}/pieces/{number}", content=data[number * PIECE:(number + 1) * PIECE], headers={**self.admin, "Content-Type": "application/octet-stream"})

    def test_a_second_try_goes_on_where_the_first_one_stopped(self) -> None:
        data = architect_sample_3d.as_glb(64)
        data += b" " * (PIECE * 2 + 1000 - len(data))  # three pieces
        said = {"filename": "hall.glb", "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        begun = self.ok("POST", f"/{self.id}/files", said)
        self.assertEqual((begun["pieces"], begun["there"]), (3, []))
        for n in (0, 1):
            self.assertEqual(self.piece(begun["file_id"], n, data).status_code, 200)
        before = self.pieces_there()
        again = self.ok("POST", f"/{self.id}/files", {**said, "filename": "hall, new.glb"})
        self.assertEqual((again["file_id"], again["there"]), (begun["file_id"], [0, 1]))  # only the last piece has to be sent
        self.assertEqual(([(f["file_id"], f["name"]) for f in self.now()["files"]], self.pieces_there()), ([(begun["file_id"], "hall, new")], before))
        other = self.ok("POST", f"/{self.id}/files", {**said, "filename": "roof.glb", "sha256": "a" * 64})  # something else that is on its way stays
        self.assertEqual([f["file_id"] for f in self.now()["files"]], [begun["file_id"], other["file_id"]])
        as_picture = self.ok("POST", f"/{self.id}/files", {**said, "filename": "hall.png"})  # the same bytes as something else: then the first try was a mistake
        self.assertEqual((as_picture["there"], [f["file_id"] for f in self.now()["files"]]), ([], [other["file_id"], as_picture["file_id"]]))

    def test_two_windows_send_the_same_file(self) -> None:
        data = small_picture(1600, 1100)
        said = {"filename": "hall.png", "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        first, second = (self.ok("POST", f"/{self.id}/files", said) for _ in range(2))
        self.assertEqual(first["file_id"], second["file_id"])
        for n in range(first["pieces"]):
            self.assertEqual(self.piece(first["file_id"], n, data).status_code, 200)
        self.assertEqual(self.piece(second["file_id"], 0, data).status_code, 200)
        self.assertTrue(self.ok("POST", f"/{self.id}/files/{first['file_id']}/done", {})["files"][0]["ready"])
        self.assertEqual(self.piece(second["file_id"], 1, b"x" * (PIECE * 2)).status_code, 200)  # it is here already: nothing of it changes any more
        self.assertTrue(self.ok("POST", f"/{self.id}/files/{second['file_id']}/done", {})["files"][0]["ready"])
        self.assertEqual(self.ask("GET", f"/{self.id}/files/{first['file_id']}").content, data)

    def test_a_very_long_name_is_shortened_in_its_middle(self) -> None:
        drawing = base64.b64encode(architect_sample.files()["kingfisher_first_floor_electrical.dxf"]).decode()
        for many in (4, 7):  # 141 letters and 243: a Mac allows 255
            name = f"{'kingfisher_first_floor_electrical_' * many}{many}.dxf"
            with self.subTest(len(name)):
                project = self.ok("POST", f"/{self.ok('POST', '', {'name': f'House {many}'})['project_id']}/drawings", {"filename": name, "file_base64": drawing})
                shown = project["sheets"][0]["filename"]
                self.assertEqual((len(shown), shown[:20], shown[-5:]), (120, name[:20], f"{many}.dxf"))
                self.assertEqual([s["level"] for s in project["sheets"]], [1])
                self.ok("POST", f"/{self.id}/files", {"filename": name.replace(".dxf", ".glb"), "bytes": 1000, "sha256": f"{many}" * 64})

    def test_there_is_only_so_much_room(self) -> None:
        with mock.patch.dict("os.environ", {"ARCHITECT_FILES_MB": "0.5"}):
            res = self.ask("POST", f"/{self.id}/files", {"filename": "house.glb", "bytes": 600_000, "sha256": "0" * 64})
            self.assertEqual((res.status_code, "no room" in res.json()["detail"]), (400, True))

    @unittest.skipUnless(importlib.util.find_spec("ifcopenshell"), "IfcOpenShell is not installed")
    def test_an_ifc_becomes_single_walls_and_pipes(self) -> None:
        data = architect_sample_3d.as_ifc()
        file_id, project = self.bring("kingfisher.ifc", data)
        about = project["files"][0]
        self.assertEqual((about["format"], about["parts"], about["left_out"], [s["name"] for s in about["storeys"]]), ("IFC4", 159, 0, ["Ground Floor", "First Floor"]))
        glb = self.ask("GET", f"/{self.id}/files/{file_id}").content
        nodes = json.loads(glb[20:20 + int.from_bytes(glb[12:16], "little")])["nodes"]
        self.assertEqual({n["extras"]["system"] for n in nodes if n["name"].startswith("Soil and waste")}, {"drainage"})
        self.assertEqual(next(n["extras"]["says"]["Fire Rating"] for n in nodes if n["name"] == "Inner wall 1.5"), "REI 60")
        original = self.client.get(f"{BASE}/{self.id}/files/{file_id}?original=true", headers=self.admin)
        self.assertEqual((original.content == data, "attachment" in original.headers["content-disposition"]), (True, True))


class TestLooking(unittest.TestCase):
    def test_a_glb_that_cannot_be_shown_says_why(self) -> None:
        def glb(**tree) -> bytes:
            said = json.dumps({"asset": {"version": "2.0"}, **tree}).encode()
            said += b" " * (-len(said) % 4)
            return b"glTF" + (2).to_bytes(4, "little") + (20 + len(said)).to_bytes(4, "little") + len(said).to_bytes(4, "little") + b"JSON" + said

        for tree, said in (({"extensionsRequired": ["KHR_draco_mesh_compression"]}, "Draco"), ({"images": [{"uri": "https://example.com/wall.png"}]}, "other files"), ({"buffers": [{"uri": "data:x"}]}, "binary"), ({}, "nothing to see"), ({"nodes": [{"mesh": 4}]}, "broken")):
            with self.subTest(said), self.assertRaisesRegex(ValueError, said):
                architect_models._glb(glb(**tree))

    def test_without_the_package_an_ifc_is_refused_kindly(self) -> None:
        with mock.patch.dict("sys.modules", {"ifcopenshell": None}), self.assertRaisesRegex(ValueError, "Export the model as GLB"):
            architect_models._ifc(b"ISO-10303-21;")


@unittest.skipUnless(shutil.which("node"), "Node is not installed")
class TestIn3D(ArchitectCase):
    """What the page raises from the lines of the server, calculated in Node by the same file as in the browser."""

    def raised(self, *names: str) -> dict:
        for name in names:
            self.assertEqual(self.draw(name).status_code, 200, name)
        return self.again()

    def again(self) -> dict:
        everything = self.ok("GET")
        project = self.now()
        asked = {"project": project, "lines": {s["sheet_id"]: self.ok("GET", f"/{self.id}/sheets/{s['sheet_id']}") for s in project["sheets"]}, "systems": everything["systems"], "storey": everything["storey"]}
        done = subprocess.run(["node", str(Path(__file__).with_name("architect_check.cjs"))], input=json.dumps(asked), capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])
        made = json.loads(done.stdout)
        self.assertEqual(made["mistakes"], [])
        return made

    @staticmethod
    def things(made: dict, kind: str, level: int = 0) -> list:
        return [thing for part in made["parts"] if part["kind"] == kind and part["level"] == level for thing in part["things"]]

    def test_two_floors_stand_on_each_other(self) -> None:
        made = self.raised(GROUND[0], "kingfisher_first_floor_architecture.dxf")
        self.assertEqual([(f["level"], f["at"], f["from"]) for f in made["floors"]], [(0, 0, "assumed"), (1, 3.2, "assumed")])
        for level in (0, 1):
            walls = [t for t in self.things(made, "walls", level) if t["what"] == "Wall"]
            self.assertAlmostEqual(min(t["low"][1] for t in walls), 3.2 * level, places=2)
            self.assertAlmostEqual(max(t["high3"][0] for t in walls) - min(t["low"][0] for t in walls), 16.3, delta=0.02)  # as in the drawing
            self.assertAlmostEqual(max(t["high3"][2] for t in walls) - min(t["low"][2] for t in walls), 10.3, delta=0.02)
        self.assertLess(max(t["high3"][1] for t in self.things(made, "walls", 0)), 3.2)
        self.assertEqual(len(self.things(made, "windows")), 12)
        self.assertTrue(all(t["sill"]["from"] == "assumed" for t in self.things(made, "windows")))  # a plan does not say it
        self.assertIn(["G01", "Studio"], [n["text"] for n in made["names"]])
        self.change(do="floor", level=0, storey=4)
        made = self.again()
        self.assertEqual([(f["at"], f["from"]) for f in made["floors"]], [(0, "you"), (4, "assumed")])
        # Nobody has said 3.8: that is worked out from the 4 m, and from a slab that is assumed.
        high = [{repr(t["high"]) for t in self.things(made, "walls", level) if t["what"] == "Wall"} for level in (0, 1)]
        self.assertEqual(high, [{repr({"value": 3.8, "from": "floor", "storey": 4, "said": True, "less": 0.2})}, {repr({"value": 3, "from": "assumed", "storey": 3.2, "said": False, "less": 0.2})}])
        self.change(do="floor", level=0, storey=0)  # an empty field: as it was
        self.assertEqual([(f["at"], f["from"]) for f in self.again()["floors"]], [(0, "assumed"), (3.2, "assumed")])

    def test_pipes_say_what_is_written_and_what_is_assumed(self) -> None:
        made = self.raised(*GROUND)
        main = next(t for t in self.things(made, "cold_water") if t.get("said"))
        self.assertEqual((main["said"], main["size"], main["high"]), ("Ø25 CW AT +2700 AFFL", {"value": 25, "from": "drawing"}, {"value": 2.7, "from": "drawing"}))
        self.assertAlmostEqual((main["low"][1] + main["high3"][1]) / 2, 2.7, places=2)
        self.assertEqual({t["size"]["from"] for t in self.things(made, "cold_water") if t.get("size") and not t.get("said")}, {"joined"})
        self.assertEqual({t["high"]["from"] for t in self.things(made, "power") if t.get("high") and t.get("long")}, {"assumed"})
        drains = [t for t in self.things(made, "drainage") if t.get("slope")]
        self.assertTrue(all(t["high3"][1] < 0 for t in drains))  # under the floor, and every one falls towards the manhole outside
        last = max(drains, key=lambda t: t["long"])
        self.assertEqual((last["outlet"], last["slope"]["value"]), (True, 80))
        self.assertAlmostEqual(last["high3"][1] - last["low"][1] - 0.11, last["long"] / 80, delta=0.006)
        self.assertEqual(min(t["low"][1] for t in drains), last["low"][1])
        self.assertEqual([p["how"] for p in made["parts"] if p["kind"] == "unknown"], ["flat"])  # what nobody knows is not raised

    def test_a_person_changes_what_is_raised(self) -> None:
        self.raised(GROUND[2])
        sheet = self.now()["sheets"][0]
        number = {one["name"]: n for n, one in enumerate(sheet["layers"])}
        self.change(do="layer", sheet=sheet["sheet_id"], layer=number["Layer7"], kind="gas", height=1.1, size=32)
        gas = self.things(self.again(), "gas")
        self.assertEqual([(t["high"], t["size"]) for t in gas if t.get("high")], [({"value": 1.1, "from": "you"}, {"value": 32, "from": "you"})])
        self.change(do="layer", sheet=sheet["sheet_id"], layer=number["Layer7"], shown=False)
        self.assertEqual(self.things(self.again(), "gas"), [])

    def test_a_pdf_and_an_svg_give_the_same_building(self) -> None:
        for name in ("kingfisher_ground_floor_all.pdf", "kingfisher_ground_floor_all.svg"):
            with self.subTest(name):
                self.id = self.ok("POST", "", {"name": name})["project_id"]
                made = self.raised(name)
                longest = {kind: round(max(t.get("long", 0) for t in self.things(made, kind)), 1) for kind in ("cold_water", "drainage", "power")}
                self.assertEqual(longest, {"cold_water": 4.9, "drainage": 10.3 if name.endswith("pdf") else 10.2, "power": 12.2})
                self.assertEqual((len(self.things(made, "windows")), len(self.things(made, "doors"))), (12, 6))
                # A symbol has no name there. A basin is a box and a circle, but one thing that stands on the floor, and the pipes go to it.
                self.assertEqual([(t["what"], t["high"]["from"], t["low"][1], t["high3"][1]) for t in self.things(made, "fixtures")], [("Basin, toilet or the like", "assumed", 0, 0.4)] * 3)
                to_it = {kind: sum(t["what"].endswith(" to: basin, toilet or the like") for t in self.things(made, kind)) for kind in ("cold_water", "hot_water", "drainage")}
                self.assertEqual(to_it, {"cold_water": 3, "hot_water": 2, "drainage": 3})

    def test_where_only_colours_are_known_a_person_says_the_rest(self) -> None:
        made = self.raised("kingfisher_ground_floor_colours_only.pdf")
        self.assertEqual(self.things(made, "walls"), [])
        sheet = self.now()["sheets"][0]
        most = max((n for n, one in enumerate(sheet["layers"]) if one["kind"] == "unknown"), key=lambda n: sheet["layers"][n]["lines"])
        self.change(do="layer", sheet=sheet["sheet_id"], layer=most, kind="walls")
        self.assertGreater(len(self.things(self.again(), "walls")), 20)


if __name__ == "__main__":
    unittest.main()

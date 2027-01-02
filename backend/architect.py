"""
"From an architect": the drawings of one building, each with its layers, laid on each other and above each other until they are one building in 3D. Also the architect's own 3D models and pictures, as they are.

backend/architect_files.py reads a drawing, backend/architect_layers.py says what its layers probably are, frontend/architect_shapes.js raises them. This file keeps what belongs together, puts each drawing
on its floor and in its place, and remembers what a person has said: which layer is what, how high a pipe runs, how high a floor is. What nobody has said stays marked as assumed.

The lines of a drawing are never changed. They lie as one packed file in backend/architect_store.py; the project only holds how they are to be seen.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import math
import re
import uuid
from collections import defaultdict
from time import monotonic
from datetime import timedelta
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from backend.architect_files import read_layers
from backend.architect_layers import LINES_WITH_SIZE, STOREY, SYSTEMS, thing_of
from backend.architect_models import kind_of, look
from backend.architect_store import PIECE, ArchitectStore, new_id, total_limit
from backend.core import ConflictError, OmniSpaceStore, TenantIsolationError, iso_now, utc_now
from backend.plan_reading import floor_of_sheet

MOST_PROJECTS, MOST_SHEETS, MOST_FILES, MOST_POINTS = 20, 60, 60, 300
LEVELS = (-5, 60)
NOTE = ("This is a picture of the drawings and no survey. Heights marked as assumed are not in the drawing: nobody should drill, build or order by them. "
        "Whoever works in the building asks the architect and looks at the place.")


class Architect:
    def __init__(self, store: OmniSpaceStore, spatial: Any, files: ArchitectStore) -> None:
        self.store, self.spatial, self.files = store, spatial, files
        self._answers: Dict[Tuple[Any, ...], Tuple[float, Any]] = {}

    def _need(self, role: str, actor_tenant: str, tenant_id: str) -> None:
        """Only who may change buildings: where pipes, wires and cameras run is not for everybody."""
        self.spatial._may_edit_campus(role, actor_tenant, tenant_id, "design_building")

    def _mine(self, tenant_id: str) -> List[Dict[str, Any]]:
        return [p for p in self.store.architect_projects.values() if p["tenant_id"] == tenant_id]

    def _project(self, tenant_id: str, project_id: str) -> Dict[str, Any]:
        return self.store.get_by_tenant(self.store.architect_projects, tenant_id, project_id)

    def _now(self, tenant_id: str, project_id: str, version: int) -> Dict[str, Any]:
        project = self._project(tenant_id, project_id)
        if project["version"] != version:
            raise ConflictError("Somebody has changed this building meanwhile. Look at it as it is now, then try again.")
        return project

    def _once(self, key: Tuple[Any, ...], work: Callable[[], Any]) -> Any:
        """Reading takes long, so it runs without the turn of its institution (SLOW_PATHS in backend/main.py), and the request once more with it. The second time nothing is read again."""
        now = monotonic()
        self._answers = {k: v for k, v in self._answers.items() if now - v[0] < 120}
        if key not in self._answers:
            self._answers[key] = (monotonic(), work())
        return self._answers[key][1]

    def _used(self, tenant_id: str) -> int:
        return sum(one["bytes"] for p in self._mine(tenant_id) for one in [*p["sheets"], *p["files"]])

    def _check_room(self, tenant_id: str, more: int) -> None:
        if self._used(tenant_id) + more > total_limit():
            raise ValueError(f"There is no room for this file: {self._used(tenant_id) / 1_000_000:.1f} of {total_limit() / 1_000_000:.0f} MB are used. Delete one that you do not need any more. "
                             "A 3D file can also be looked at without sending it, and an own server can allow more (ARCHITECT_FILES_MB).")

    # ---- what there is ----
    def list(self, tenant_id: str) -> Dict[str, Any]:
        self.store._assert_tenant(tenant_id)
        rows = [{"project_id": p["project_id"], "name": p["name"], "changed_at": p["changed_at"], "floors": len({s["level"] for s in p["sheets"]}), "drawings": len(p["sheets"]),
                 "models": sum(f["kind"] == "model" for f in p["files"]), "pictures": sum(f["kind"] == "picture" for f in p["files"])} for p in self._mine(tenant_id)]
        return {"projects": sorted(rows, key=lambda p: p["changed_at"], reverse=True), "used": self._used(tenant_id), "most": total_limit(), "piece": PIECE, "note": NOTE, "storey": STOREY,
                "systems": {key: {"title": s.title, "group": s.group, "how": s.how, "color": s.color, "height": s.height, "size": s.size, "under": s.under} for key, s in SYSTEMS.items()}}

    def show(self, tenant_id: str, project_id: str) -> Dict[str, Any]:
        project = self._project(tenant_id, project_id)
        sheets = [{**{k: v for k, v in s.items() if k != "walls_at"}, "layers": [dict(one) for one in s["layers"]]} for s in project["sheets"]]
        for sheet in sheets:
            again = self._drawn_elsewhere(sheets, sheet)
            for layer in sheet["layers"]:
                if again and layer["kind"] in _BUILDING and layer.get("shown") is None:
                    layer["again"] = again
        return {**{k: v for k, v in project.items() if k != "tenant_id"}, "sheets": sheets, "notes": self._notes(sheets), "note": NOTE}

    @staticmethod
    def _drawn_elsewhere(sheets: List[Dict[str, Any]], sheet: Dict[str, Any]) -> str:
        """The offices for water and wiring draw on top of the walls of the architect. Those walls are there once, from the drawing that says most about the building."""
        def says(one: Dict[str, Any]) -> Tuple[int, int, int]:
            kinds = {layer["kind"] for layer in one["layers"]} & _BUILDING
            return ("walls" in kinds, len(kinds), sum(layer["lines"] for layer in one["layers"] if layer["kind"] in _BUILDING))

        best = max((one for one in sheets if one["level"] == sheet["level"]), key=says)
        return "" if best["sheet_id"] == sheet["sheet_id"] or not says(best)[0] else best["sheet_id"]

    @staticmethod
    def _notes(sheets: List[Dict[str, Any]]) -> List[Dict[str, str]]:
        """What somebody should look at, in the order of its weight."""
        notes: List[Dict[str, str]] = []
        for s in sheets:
            where = f"{s['filename']}{', ' + s['name'] if s['name'] else ''}"
            if s["size_from"] in ("guess", "no unit"):
                notes.append({"kind": "check", "sheet": s["sheet_id"], "text": f"{where}: the drawing does not say how large it is. Give the real length of the building."})
            if s["placed_from"] == "guess":
                notes.append({"kind": "check", "sheet": s["sheet_id"], "text": f"{where}: it was not clear how this drawing lies on the others. Move it until the walls fit."})
            if s["level_from"] == "guess" and len(sheets) > 1:
                notes.append({"kind": "check", "sheet": s["sheet_id"], "text": f"{where}: the drawing does not say which floor it is. Look whether it is right."})
            if s["left_out"]:
                notes.append({"kind": "left_out", "sheet": s["sheet_id"], "text": f"{where}: not shown are {', '.join(f'{n} {what}' for what, n in s['left_out'].items())}."})
        unknown = sum(one["kind"] == "unknown" for s in sheets for one in s["layers"])
        if unknown:
            notes.append({"kind": "ask", "sheet": "", "text": f"OmniSpace does not know what {unknown} layer{'s are. They lie' if unknown > 1 else ' is. It lies'} flat on the floor until you say it."})
        return notes

    def new(self, tenant_id: str, name: str, email: Optional[str]) -> Dict[str, Any]:
        self.store._assert_tenant(tenant_id)
        if len(self._mine(tenant_id)) >= MOST_PROJECTS:
            raise ValueError(f"There can be {MOST_PROJECTS} buildings from architects at most. Delete an old one.")
        project_id = f"arch-{uuid.uuid4().hex[:10]}"
        self.store.architect_projects[project_id] = {
            "project_id": project_id, "tenant_id": tenant_id, "name": _name(name) or "Building of an architect", "version": 1, "made_by": email, "made_at": iso_now(), "changed_at": iso_now(),
            "floors": {}, "sheets": [], "files": [], "points": []}
        return self.show(tenant_id, project_id)

    def delete(self, tenant_id: str, project_id: str) -> Dict[str, Any]:
        project = self._project(tenant_id, project_id)
        for file_id, size in {(one["file_id"], one["bytes_of_file"]) for one in project["sheets"]}:
            self.files.delete(tenant_id, file_id, size)
        for one in project["files"]:
            self._throw_away(tenant_id, one)
        del self.store.architect_projects[project_id]
        return {"deleted": project_id}

    # ---- drawings ----
    def add_drawing(self, tenant_id: str, project_id: str, filename: str, data: bytes) -> Dict[str, Any]:
        project = self._project(tenant_id, project_id)
        said, filename = filename, short_name(filename) or "drawing"  # the whole name may say which floor it is
        print_ = hashlib.sha256(data).hexdigest()
        if any(s["fingerprint"] == print_ for s in project["sheets"]):
            raise ConflictError("This file is here already.")
        read, lines, file_id = self._once((tenant_id, project_id, print_, filename), lambda: (*self._read(filename, data), new_id()))  # the same number the second time, so that nothing lies there twice
        if len(project["sheets"]) + len(read) > MOST_SHEETS:
            raise ValueError(f"A building can have {MOST_SHEETS} drawings at most.")
        packed = len(lines)
        self._check_room(tenant_id, packed)
        self.files.put_all(tenant_id, file_id, lines)
        read = json.loads(json.dumps(read))  # the request may run once more with the same answer, so that one stays as it is
        levels = _levels(said, read)
        for n, sheet in enumerate(read):
            level, level_from = levels[n]
            one = {"sheet_id": f"s{uuid.uuid4().hex[:8]}", "file_id": file_id, "number": n, "filename": filename, "name": sheet["name"], "fingerprint": print_, "bytes": packed if n == 0 else 0, "bytes_of_file": packed,
                   "level": level, "level_from": level_from, "size": sheet["size"], "walls": sheet["walls"], "walls_at": sheet["walls_at"], "origin": sheet["origin"], "size_from": sheet["metre_from"], "scale": 1.0, "dx": 0.0, "dy": 0.0, "placed_from": "first",
                   "left_out": sheet["left_out"], "layers": sheet["layers"]}
            self._place(project["sheets"], one)
            project["sheets"].append(one)
        self._changed(project)
        return self.show(tenant_id, project_id)

    @staticmethod
    def _read(filename: str, data: bytes) -> Tuple[List[Dict[str, Any]], bytes]:
        """(what the project remembers of each floor, all of their lines as one packed file)"""
        sheets = read_layers(filename, data)
        about = [{**{k: s[k] for k in ("name", "size", "walls", "origin", "metre_from", "left_out")}, "walls_at": _walls_at(s), "titles": [w for w in s["words"] if re.search(r"floor|level|storey|basement", w[0], re.IGNORECASE)][:40], "layers": [
            {"name": one["name"], "color": one["color"], "style": one["style"], "kind": one["kind"], "why": one["why"], "lines": len(one["lines"]), "things": len(one["things"]), "said": len(one["said"])} for one in s["layers"]]} for s in sheets]
        return about, gzip.compress(json.dumps(sheets, separators=(",", ":")).encode(), 6, mtime=0)

    def lines(self, tenant_id: str, project_id: str, sheet_id: str) -> Dict[str, Any]:
        """Everything that is drawn on one sheet."""
        sheet = self._sheet(self._project(tenant_id, project_id), sheet_id)
        packed = b"".join(self.files.all(tenant_id, sheet["file_id"], sheet["bytes_of_file"]))
        if not packed:
            raise TenantIsolationError("This drawing is not there any more.")
        found: Dict[str, Any] = json.loads(gzip.decompress(packed))[sheet["number"]]
        for layer in found["layers"]:
            for one in layer["things"]:
                if known := thing_of(one["name"]):
                    one.update(title=known.title, height=known.height, upright=known.upright, outlet=known.outlet)
        return found

    @staticmethod
    def _sheet(project: Dict[str, Any], sheet_id: str) -> Dict[str, Any]:
        found: Optional[Dict[str, Any]] = next((s for s in project["sheets"] if s["sheet_id"] == sheet_id), None)
        if found is None:
            raise TenantIsolationError("This drawing is not there any more.")
        return found

    def _place(self, others: List[Dict[str, Any]], one: Dict[str, Any]) -> None:
        """Lays a drawing on those that are there, by the walls in both. The first one stays where it is."""
        if not others:
            return
        near = sorted(others, key=lambda s: (s["walls"] is None, abs(s["level"] - one["level"]), s["placed_from"] == "guess"))[0]
        if one["walls"] and near["walls"]:
            if one["size_from"] in ("guess", "no unit") and near["size_from"] not in ("guess", "no unit"):  # the other drawing knows how large the building is
                ratios = [(near["walls"][k + 2] - near["walls"][k]) * near["scale"] / (one["walls"][k + 2] - one["walls"][k]) for k in (0, 1) if one["walls"][k + 2] - one["walls"][k] > 0.1]
                if len(ratios) == 2 and abs(ratios[0] / ratios[1] - 1) < 0.02:
                    one.update(scale=round(sum(ratios) / 2, 5), size_from="other drawing")
            shift, fits = _laid_on(one, near)
            if fits > 0.5:
                one.update(dx=round(near["dx"] + shift[0], 3), dy=round(near["dy"] + shift[1], 3), placed_from="walls")
                return
        if one["size_from"] == near["size_from"] == "units":
            dx, dy = one["origin"][0] - near["origin"][0], one["origin"][1] - near["origin"][1]
            if abs(dx) < 2 * max(near["size"]) and abs(dy) < 2 * max(near["size"]):  # drawn in the same place of the same plan
                one.update(dx=round(near["dx"] + dx, 3), dy=round(near["dy"] + dy, 3), placed_from="origin")
                return
        middle = [near["dx" if k == 0 else "dy"] + (near["size"][k] * near["scale"] - one["size"][k] * one["scale"]) / 2 for k in (0, 1)]
        one.update(dx=round(middle[0], 3), dy=round(middle[1], 3), placed_from="guess")

    @staticmethod
    def _changed(project: Dict[str, Any]) -> None:
        project["version"] += 1
        project["changed_at"] = iso_now()

    # ---- models and pictures, kept as they came ----
    @staticmethod
    def _file(project: Dict[str, Any], file_id: str) -> Dict[str, Any]:
        found: Optional[Dict[str, Any]] = next((f for f in project["files"] if f["file_id"] == file_id), None)
        if found is None:
            raise TenantIsolationError("This file is not there any more.")
        return found

    def _throw_away(self, tenant_id: str, one: Dict[str, Any]) -> None:
        self.files.delete(tenant_id, one["file_id"], one["bytes_of_file"])
        if one.get("view_id"):
            self.files.delete(tenant_id, one["view_id"], one["view_bytes"])

    def start_file(self, tenant_id: str, project_id: str, filename: str, size: int, sha256: str) -> Dict[str, Any]:
        """
        A large file comes in pieces. This says that one is coming, before anything of it is sent, so that somebody hears at once if it cannot be shown or has no room.
        If the same file was on its way before and the connection broke, or another window sends it too, it goes on: `there` are the pieces that need not be sent.
        """
        project = self._project(tenant_id, project_id)
        filename = short_name(filename)
        kind = kind_of(filename)
        long_ago = (utc_now() - timedelta(hours=6)).isoformat()
        same = [f for f in project["files"] if sha256 and f["sha256"] == sha256 and not f["ready"]]
        begun = next((f for f in same if (f["kind"], f["bytes_of_file"]) == (kind, size)), None)
        for old in [f for f in project["files"] if not f["ready"] and f is not begun and (f["added_at"] < long_ago or f in same)]:  # the connection broke, and nobody came back
            self._throw_away(tenant_id, old)
            project["files"].remove(old)
        if sha256 and any(f["sha256"] == sha256 and f["ready"] for f in project["files"]):
            raise ConflictError("This file is here already.")
        if begun:
            begun.update(filename=filename, name=_name(filename.rpartition(".")[0]) or kind.capitalize(), added_at=iso_now())
            self._changed(project)
            return {"file_id": begun["file_id"], "piece": PIECE, "pieces": self.files.pieces_of(size), "there": self.files.there(tenant_id, begun["file_id"], size)}
        if len(project["files"]) >= MOST_FILES:
            raise ValueError(f"A building can have {MOST_FILES} models and pictures at most.")
        if size < 20:
            raise ValueError("This file is empty.")
        self._check_room(tenant_id, size)
        one = {"file_id": new_id(), "kind": kind, "name": _name(filename.rpartition(".")[0]) or kind.capitalize(), "filename": filename, "sha256": sha256, "bytes": size, "bytes_of_file": size, "added_at": iso_now(), "ready": False}
        project["files"].append(one)
        self._changed(project)
        return {"file_id": one["file_id"], "piece": PIECE, "pieces": self.files.pieces_of(size), "there": []}

    def file_piece(self, tenant_id: str, project_id: str, file_id: str, number: int, data: bytes) -> Dict[str, Any]:
        one = self._file(self._project(tenant_id, project_id), file_id)
        pieces = self.files.pieces_of(one["bytes_of_file"])
        if not 0 <= number < pieces:
            raise ValueError("The file has no such piece.")
        if one["ready"]:  # another window was faster with the same file. It was compared with its fingerprint, and nothing of it changes any more
            return {"number": number}
        if len(data) != (PIECE if number < pieces - 1 else one["bytes_of_file"] - PIECE * (pieces - 1)):
            raise ValueError("A piece of the file did not arrive completely. Please send it again.")
        self.files.put(tenant_id, file_id, number, data)
        return {"number": number}

    def file_done(self, tenant_id: str, project_id: str, file_id: str) -> Dict[str, Any]:
        """Looks whether all of it has arrived unchanged, and what it is. Whatever cannot be shown is thrown away again."""
        project = self._project(tenant_id, project_id)
        one = self._file(project, file_id)
        if one["ready"]:
            return self.show(tenant_id, project_id)
        about, view, view_id = self._once((tenant_id, file_id), lambda: self._look(tenant_id, one))
        if about is None:
            self._throw_away(tenant_id, one)
            project["files"].remove(one)
            self._changed(project)
            return {**self.show(tenant_id, project_id), "refused": view}
        one.update(about, ready=True)
        if view:  # what an IFC looks like, built once
            self._check_room(tenant_id, len(view))
            self.files.put_all(tenant_id, view_id, view)
            one.update(view_id=view_id, view_bytes=len(view), bytes=one["bytes_of_file"] + len(view))
        self._changed(project)
        return self.show(tenant_id, project_id)

    def _look(self, tenant_id: str, one: Dict[str, Any]) -> Tuple[Any, Any, str]:
        data = b"".join(self.files.all(tenant_id, one["file_id"], one["bytes_of_file"]))
        found = hashlib.sha256(data).hexdigest()
        if len(data) != one["bytes_of_file"] or found != (one["sha256"] or found):
            return None, "The file did not arrive as it was sent. Please choose it again.", ""
        try:
            about, view = look(one["filename"], data)
            return {**about, "sha256": found}, view, new_id()
        except ValueError as exc:
            return None, str(exc), ""

    def file_content(self, tenant_id: str, project_id: str, file_id: str, original: bool) -> Tuple[Iterator[bytes], int, str, str]:
        """(its bytes, how many, what it is, its name). `original`: an IFC itself and not the shapes that were built from it."""
        one = self._file(self._project(tenant_id, project_id), file_id)
        if not one["ready"]:
            raise TenantIsolationError("This file has not arrived completely.")
        if one.get("view_id") and not original:
            return self.files.all(tenant_id, one["view_id"], one["view_bytes"]), one["view_bytes"], "model/gltf-binary", f"{one['name']}.glb"
        kind = one.get("type") or ("model/gltf-binary" if one["format"] == "GLB" else "application/octet-stream")
        return self.files.all(tenant_id, file_id, one["bytes_of_file"]), one["bytes_of_file"], kind, one["filename"]

    def _do_file(self, tenant_id: str, project: Dict[str, Any], one: Dict[str, Any]) -> None:
        """Its name, whether a picture goes all around, where in the building it was taken, or that it goes."""
        file = self._file(project, one.get("file") or "")
        if one.get("gone"):
            self._throw_away(tenant_id, file)
            project["files"].remove(file)
            project["points"] = [p for p in project["points"] if file["file_id"] not in (p["file"], p["to"])]
            return
        if name := _name(one.get("name") or ""):
            file["name"] = name
        if one.get("around") is not None and file["kind"] == "picture":
            file["around"] = bool(one["around"])
        if (level := one.get("level")) is not None:
            if not LEVELS[0] <= level <= LEVELS[1] or not all(one.get(k) is not None and abs(one[k]) <= 5000 for k in ("dx", "dy")):
                raise ValueError("This place is not in the building.")
            file["place"] = {"level": level, "x": round(one["dx"], 2), "y": round(one["dy"], 2)}
        if "place" in (one.get("forget") or ()):
            file.pop("place", None)

    def _do_point(self, _tenant: str, project: Dict[str, Any], one: Dict[str, Any]) -> None:
        """A point in a picture: pressing it leads to another picture or model, or shows a few words."""
        if point_id := one.get("point"):
            project["points"] = [p for p in project["points"] if p["point_id"] != point_id]
            return
        file = self._file(project, one.get("file") or "")
        to, text = one.get("to") or "", " ".join(str(one.get("text") or "").split())[:300]
        if file["kind"] != "picture" or not all(one.get(k) is not None and 0 <= one[k] <= 1 for k in ("dx", "dy")):
            raise ValueError("Press the place in the picture where the point should be.")
        if to and (to == file["file_id"] or not self._file(project, to)["ready"]):
            raise ValueError("A point leads to another picture or model.")
        if not (to or text):
            raise ValueError("Say where the point leads, or write something for it.")
        if len(project["points"]) >= MOST_POINTS:
            raise ValueError(f"There can be {MOST_POINTS} points at most.")
        project["points"].append({"point_id": f"p{uuid.uuid4().hex[:8]}", "file": file["file_id"], "x": round(one["dx"], 5), "y": round(one["dy"], 5), "to": to, "text": text})

    # ---- what a person says ----
    def change(self, tenant_id: str, project_id: str, version: int, does: List[Dict[str, Any]]) -> Dict[str, Any]:
        project = self._now(tenant_id, project_id, version)
        for one in does:
            getattr(self, f"_do_{one['do']}")(tenant_id, project, one)
        self._changed(project)
        return self.show(tenant_id, project_id)

    def _do_name(self, _tenant: str, project: Dict[str, Any], one: Dict[str, Any]) -> None:
        if not (name := _name(one.get("name") or "")):
            raise ValueError("Give it a name, please.")
        project["name"] = name

    def _do_layer(self, _tenant: str, project: Dict[str, Any], one: Dict[str, Any]) -> None:
        """Says what a layer is, how high it runs, how wide its pipes are, or whether it is seen. `everywhere`: also for layers of this name in the other drawings."""
        layers = self._sheet(project, one["sheet"])["layers"]
        if not 0 <= (one.get("layer") or 0) < len(layers):
            raise ValueError("This layer is not there any more.")
        chosen = layers[one.get("layer") or 0]
        same = (lambda layer: layer["name"] == chosen["name"]) if chosen["name"] else (lambda layer: not layer["name"] and (layer["color"], layer["style"]) == (chosen["color"], chosen["style"]))
        also = [layer for s in project["sheets"] for layer in s["layers"] if same(layer)] if one.get("everywhere") else [chosen]
        for layer in also:
            if (kind := one.get("kind")) is not None:
                if kind not in SYSTEMS:
                    raise ValueError("There is no such kind of layer.")
                if kind != layer["kind"]:
                    layer.pop("height", None)
                    layer.pop("size", None)
                layer.update(kind=kind, why="you" if kind != "unknown" else "")
            if one.get("shown") is not None:
                layer["shown"] = bool(one["shown"])
            for key, low, high, what in (("height", -10.0, 30.0, "A height is between 10 m below the floor and 30 m above it."), ("size", 2.0, 3000.0, "A size is between 2 and 3,000 mm.")):
                if one.get(key) is not None:
                    if layer["kind"] not in LINES_WITH_SIZE:
                        raise ValueError("Only pipes, wires and ducts have a height and a size.")
                    if not low <= one[key] <= high:
                        raise ValueError(what)
                    layer[key] = round(one[key], 3)
            for key in one.get("forget") or ():  # back to what was assumed
                if key in ("height", "size", "shown"):
                    layer.pop(key, None)

    def _do_sheet(self, _tenant: str, project: Dict[str, Any], one: Dict[str, Any]) -> None:
        """Puts a drawing on another floor, moves it, or says how long the building in it really is."""
        sheet = self._sheet(project, one["sheet"])
        if (level := one.get("level")) is not None:
            if not LEVELS[0] <= level <= LEVELS[1]:
                raise ValueError(f"A floor is between {LEVELS[0]} and {LEVELS[1]}.")
            sheet.update(level=level, level_from="you")
        if (length := one.get("length")) is not None:
            if not 2 <= length <= 2000:
                raise ValueError("A building is between 2 and 2,000 metres long.")
            long = (sheet["walls"][2] - sheet["walls"][0]) if sheet["walls"] else sheet["size"][0]
            if long <= 0:
                raise ValueError("This drawing has no length from left to right.")
            sheet.update(scale=round(length / long, 6), size_from="you")
            if sheet["placed_from"] != "you" and len(project["sheets"]) > 1:
                self._place([s for s in project["sheets"] if s["sheet_id"] != sheet["sheet_id"]], sheet)
        for key in ("dx", "dy"):
            if one.get(key) is not None:
                if not abs(one[key]) <= 5000:
                    raise ValueError("This is too far away.")
                sheet.update({key: round(one[key], 3), "placed_from": "you"})

    def _do_floor(self, _tenant: str, project: Dict[str, Any], one: Dict[str, Any]) -> None:
        """The name of a floor and how high it is, from floor to floor. 0: nobody says it any more, and it is assumed again."""
        level = one.get("level")
        if level is None or not LEVELS[0] <= level <= LEVELS[1]:
            raise ValueError("Say which floor, please.")
        floor = project["floors"].setdefault(str(level), {})
        if one.get("name") is not None:
            floor["name"] = _name(one["name"])
        if (storey := one.get("storey")) == 0:
            floor.pop("storey", None)
        elif storey is not None:
            if not 2 <= storey <= 15:
                raise ValueError("A floor is between 2 and 15 metres high.")
            floor["storey"] = round(storey, 3)

    def _do_remove(self, tenant_id: str, project: Dict[str, Any], one: Dict[str, Any]) -> None:
        """Takes a drawing away. Its lines are deleted when no other floor of the same file is left."""
        sheet = self._sheet(project, one["sheet"])
        project["sheets"] = [s for s in project["sheets"] if s["sheet_id"] != sheet["sheet_id"]]
        rest = [s for s in project["sheets"] if s["file_id"] == sheet["file_id"]]
        if rest:
            rest[0]["bytes"] = sheet["bytes_of_file"]
        else:
            self.files.delete(tenant_id, sheet["file_id"], sheet["bytes_of_file"])


_BUILDING = frozenset(key for key, s in SYSTEMS.items() if s.group == "building")


def _name(text: str) -> str:
    return " ".join(str(text).replace("\x00", "").split())[:100]


def short_name(filename: str, most: int = 120) -> str:
    """One that is too long loses its middle. The ending stays, because it says what kind of file this is."""
    name = " ".join(filename.split())
    return name if len(name) <= most else f"{name[:most - 13]}…{name[-12:]}"


def _levels(filename: str, sheets: List[Dict[str, Any]]) -> List[Tuple[int, str]]:
    """Which floor each sheet is: 0 for the ground floor."""
    words = re.sub(r"[_\W]+", " ", filename.rpartition(".")[0])
    from_name = floor_of_sheet({"texts": [[words]]})
    if len(sheets) == 1:
        found = from_name or floor_of_sheet({"texts": sheets[0]["titles"]})
        return [(found[0], "drawing") if found else (0, "guess")]
    said = [floor_of_sheet({"texts": s["titles"]}) for s in sheets]
    levels = [v[0] if v else None for v in said]
    if None in levels or len(set(levels)) < len(levels):
        return [(n, "guess") for n in range(len(sheets))]  # in their order, from the ground upwards
    from_one = all(v and v[1] for v in said) and min(v for v in levels if v is not None) >= 1  # "Floor 1" is the entrance for whoever counts from 1
    return [(int(v or 0) - from_one, "drawing") for v in levels]


def _walls_at(sheet: Dict[str, Any]) -> List[List[List[float]]]:
    """The longest straight pieces of the walls: those that go up and down, as [x, length], and those from left to right, as [y, length]. By them two drawings are laid on each other."""
    found: Tuple[Dict[float, float], Dict[float, float]] = (defaultdict(float), defaultdict(float))
    for layer in sheet["layers"]:
        if layer["kind"] == "walls":
            for line in layer["lines"]:
                for i in range(0, len(line) - 3, 2):
                    dx, dy = abs(line[i + 2] - line[i]), abs(line[i + 3] - line[i + 1])
                    if max(dx, dy) > 0.4 and min(dx, dy) < 0.01 * max(dx, dy):
                        found[0 if dy > dx else 1][round(line[i] if dy > dx else line[i + 1], 2)] += max(dx, dy)
    return [[[at, round(long, 2)] for at, long in sorted(one.items(), key=lambda v: -v[1])[:120]] for one in found]


def _laid_on(one: Dict[str, Any], other: Dict[str, Any]) -> Tuple[Tuple[float, float], float]:
    """(how far `one` has to be moved so that most of its walls lie on walls of `other`, the share of walls that then do)"""
    shift, shares = [], []
    for k in (0, 1):
        mine = [(at * one["scale"], long * one["scale"]) for at, long in one["walls_at"][k]]
        theirs = [(at * other["scale"], long * other["scale"]) for at, long in other["walls_at"][k]]
        votes: Dict[int, float] = defaultdict(float)
        for a, la in mine:
            for b, lb in theirs:
                votes[round((b - a) / 0.02)] += min(la, lb)
        if not votes:
            return (0.0, 0.0), 0.0
        best = max(votes, key=lambda v: (votes[v] + votes.get(v - 1, 0) + votes.get(v + 1, 0), -abs(v)))
        near = [v for v in (best - 1, best, best + 1) if v in votes]
        weight = sum(votes[v] for v in near)
        shift.append(0.02 * sum(v * votes[v] for v in near) / weight)
        shares.append(weight / max(1e-9, min(sum(long for _, long in mine), sum(long for _, long in theirs))))
    return (shift[0], shift[1]), min(1.0, math.sqrt(max(0.0, shares[0] * shares[1])))

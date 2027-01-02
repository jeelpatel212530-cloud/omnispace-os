"""
Plans of buildings that do not exist yet, or are to be changed: from a description to a plan on the screen, by hand from there, and
then into the campus. backend/plan_words.py reads the description, backend/plan_geometry.py draws and checks.

Every change makes a new version, so undo, redo and going back are only another number. A plan with something wrong in it can be
kept, but not published. Publishing writes the rooms into the campus the same way as every other plan does
(SpatialAIEngine.publish_spatial_layout), so codes, floors and rights follow one set of rules.
"""

from __future__ import annotations

import base64
import hashlib
import json
import math
import re
import uuid
from collections import Counter
from time import monotonic
from typing import Any, Callable, Dict, List, Optional, Tuple

from backend import plan_geometry as geometry
from backend.amenities import kind_for
from backend.core import ConflictError, OmniSpaceStore, iso_now
from backend.local_llm import LocalModelError
from backend.plan_files import read_plan, too_many
from backend.plan_geometry import KINDS, NOT_CERTIFIED, Layout
from backend.plan_reading import ON_ONE_SHEET, ask_rooms, ask_twice, describe, finished, floor_of_sheet, floor_parts, hard_to_read, how_large, json_in, too_blurred, understood, words_in
from backend.plan_words import check_spec, complete, only_said, read_words
from backend.prompts import DESIGN
from backend.spatial_ai import _scrub_training_pii
from backend.way_inside import Ways

MOST_PLANS, MOST_VERSIONS, MOST_TEXT = 30, 60, 4000
NAMES_READ = "Names read from the drawing"
LARGEST_NICHE = 6.0  # square metres; smaller spaces without a word are no rooms
READ_AGAIN = 60.0  # seconds; a model of the institution that reads twelve rooms faster reads them twice, and what differs is marked
_LARGE_FROM = {  # what how_large() says -> for people, and whether somebody has to check it first of all
    "length": ("How large everything is comes from the length that you gave.", False), "units": ("How large everything is comes from the drawing program.", False),
    "measures": ("How large everything is comes from the measures that are written on the plan.", False),
    "scale": ("How large everything is comes from the scale that is written on the sheet.", False), "sizes": ("How large everything is comes from the sizes that are written in the rooms.", False),
    "unit": ("How large everything is was guessed: the drawing has numbers, but does not say whether they are metres, millimetres or feet. Set the real length of the building under the plan.", True),
    "door": ("How large everything is was guessed from the width of the doors. Set the real length of the building under the plan.", True),
    "guess": ("How large everything is was guessed, because the drawing does not say it. Set the real length of the building under the plan.", True),
}


def _nothing_found(filename: str, one_space: bool, model_sees: bool) -> str:
    """What to do next, for the kind of file that was sent."""
    words = "describe the building in words above and correct that plan by hand"
    sketch = "" if model_sees else " A sketch by hand works if the lines of its walls are closed. A rougher one needs an AI model that can look at pictures, and your institution has connected none."
    if one_space:
        return f"Only one closed space was found in this drawing, and no wall inside of it. If the building has more rooms, their walls have to be drawn as well. If it is one room, {words}."
    ending = filename.lower().rpartition(".")[2]
    if ending in ("pdf", "dxf", "svg"):
        return (f"No rooms with closed walls were found in this {ending.upper()}. A room is found when lines for its walls go all around it, with gaps only for the doors. Look whether the file shows the floor plan "
                f"{'with its walls switched on' if ending != 'pdf' else 'and not only a title or a view from outside'}, and send it again. Or {words}.{sketch if ending == 'pdf' else ''}")
    return ("No rooms with closed walls were found in this picture. One taken straight from above, in good light and with nothing else on it, works better; best is the PDF or DXF from the drawing program. "
            f"Or {words}.{sketch}")


class BuildingPlans:
    def __init__(self, store: OmniSpaceStore, spatial: Any, models: Any) -> None:
        self.store, self.spatial, self.models = store, spatial, models
        self.ways = Ways(store)
        self._answers: Dict[Tuple[Any, ...], Tuple[float, Any]] = {}

    def _need(self, role: str, actor_tenant: str, tenant_id: str) -> None:
        self.spatial._may_edit_campus(role, actor_tenant, tenant_id, "design_building")

    def _plan(self, tenant_id: str, plan_id: str) -> Dict[str, Any]:
        return self.store.get_by_tenant(self.store.building_plans, tenant_id, plan_id)

    def _version(self, plan: Dict[str, Any], number: Optional[int] = None) -> Dict[str, Any]:
        return self.store.building_plan_versions[f"{plan['plan_id']}:{plan['version'] if number is None else number}"]

    def _versions(self, plan: Dict[str, Any]) -> List[Dict[str, Any]]:
        return sorted((v for v in self.store.building_plan_versions.values() if v["plan_id"] == plan["plan_id"]), key=lambda v: v["number"])

    # ---- what there is ----
    def list(self, tenant_id: str) -> Dict[str, Any]:
        self.store._assert_tenant(tenant_id)
        plans = [{k: p[k] for k in ("plan_id", "name", "status", "changed_at", "floors", "rooms", "capacity")} for p in self.store.building_plans.values() if p["tenant_id"] == tenant_id]
        return {"plans": sorted(plans, key=lambda p: p["changed_at"], reverse=True), "note": NOT_CERTIFIED, "sees": self._sees(tenant_id),
                "kinds": [{"kind": k, "title": v.title, "per_seat": v.per_seat, "teaches": v.teaches} for k, v in KINDS.items()], "others": {**geometry.WALKS, **geometry.SHAFTS}}

    def _sees(self, tenant_id: str) -> Dict[str, str]:
        return self.models.sees(self.store._assert_tenant(tenant_id)) if self.models else {"own": "", "outside": ""}

    def show(self, tenant_id: str, plan_id: str) -> Dict[str, Any]:
        plan = self._plan(tenant_id, plan_id)
        layout, versions = self._version(plan)["layout"], self._versions(plan)
        width, depth = geometry.outline(layout)
        return {**plan, "layout": layout, "size_guessed": bool(layout.get("size_guessed")), "problems": geometry.problems(layout), "size": {"w": width, "d": depth}, "holds": geometry.capacity(layout), "note": NOT_CERTIFIED,
                "pictures": sorted(p["floor"] for p in self._pictures(plan)), "to_ask": {f: n for f in range(1, layout["floors"] + 1) if (n := len(self._to_ask(layout, f)))} if layout.get("as_built") else {},
                "versions": [{k: v[k] for k in ("number", "what", "at", "by")} for v in versions], "can_undo": versions[0]["number"] < plan["version"], "can_redo": plan["version"] < versions[-1]["number"]}

    # ---- a new plan ----
    def ask_model(self, tenant_id: str, text: str) -> Tuple[Optional[Dict[str, Any]], str]:
        """The wishes as the language model of this institution reads them. Whatever it says goes through check_spec()."""
        org = self.store._assert_tenant(tenant_id)
        for service in self.models.order(org) if self.models else ():
            for model in self.models.one(org, service, "building design", DESIGN):
                if service != "local" and self.models.calls_left(org) <= 0:
                    break
                messages = [{"role": "system", "content": DESIGN.text}, {"role": "user", "content": text if service == "local" else _scrub_training_pii(text)}]
                try:
                    said = model.chat(messages)["content"] if service == "local" else model.chat(messages, None, None, as_json=True)["content"]
                    found = re.search(r"\{[\s\S]*\}", said or "")
                    return only_said(check_spec(json.loads(found.group(0)) if found else None), text), model.name
                except (LocalModelError, ValueError, KeyError, TypeError):
                    continue
        return None, ""

    # ---- from a drawing ----
    def _once(self, key: Tuple[Any, ...], work: Callable[[], Any]) -> Any:
        """
        Reading and asking take long, so these requests run without the turn of their institution (SLOW_PATHS in backend/main.py), and once more with it if its data
        changed meanwhile. The second time nothing is read or asked again, because everybody else waits then.
        """
        now = monotonic()
        self._answers = {k: v for k, v in self._answers.items() if now - v[0] < 120}
        if key not in self._answers:
            self._answers[key] = (monotonic(), work())
        return self._answers[key][1]

    def _pictures(self, plan: Dict[str, Any]) -> List[Dict[str, Any]]:
        return [p for p in self.store.building_plan_pictures.values() if p["plan_id"] == plan["plan_id"]]

    def _asker(self, tenant_id: str, outside: bool) -> Any:
        """Asks the models that may see this drawing, one after the other: (the JSON that it answered, which model)."""
        org = self.store._assert_tenant(tenant_id)

        def ask(prompt: Any, content: List[Dict[str, Any]]) -> Tuple[Optional[Dict[str, Any]], str]:
            for model in self.models.that_see(org, "reading a drawing", prompt, outside) if self.models else ():
                if model.service != "local" and self.models.calls_left(org) <= 0:
                    break
                more = {} if model.service == "local" else {"as_json": True}
                try:
                    answer = json_in(model.chat([{"role": "system", "content": prompt.text}, {"role": "user", "content": content}], **more)["content"])
                except LocalModelError:
                    continue
                if answer:
                    return answer, model.name
            return None, ""
        return ask

    def from_drawing(self, tenant_id: str, role: str, actor_tenant: str, email: Optional[str], filename: str, data: bytes, length: float = 0.0, outside: bool = False) -> Dict[str, Any]:
        """
        A photo, a scan, a PDF or a CAD drawing of a building that exists. Its walls are found here and its own words are read; what is only visible, the names in a
        photo, is asked afterwards floor by floor (read_names), because a model can need minutes for a whole building.
        """
        self._need(role, actor_tenant, tenant_id)
        if sum(p["tenant_id"] == tenant_id for p in self.store.building_plans.values()) >= MOST_PLANS:
            raise ValueError(f"There can be {MOST_PLANS} plans at most. Delete an old one.")
        if length and not 3 <= length <= geometry.MOST_LENGTH:
            raise ValueError(f"A building is between 3 and {geometry.MOST_LENGTH:.0f} metres long.")
        file = hashlib.sha256(data).hexdigest()
        read = self._once((tenant_id, file, filename), lambda: read_plan(filename, data))
        by, notes, seen = "drawing", [], {}  # type: str, List[Dict[str, Any]], Dict[int, Dict[int, Tuple[str, str]]]
        sheets = [s for s in read if len(s["rooms"]) > 1]
        too_many(len(sheets), "floors")
        if not sheets:  # a sketch, for example: only a model can tell where the rooms are
            shows = ""
            for sheet in read[:2]:
                boxes, names, name, shows = self._once((tenant_id, file, sheet["name"], outside), lambda sheet=sheet: ask_rooms(sheet, self._asker(tenant_id, outside)))
                if len(boxes) > 1:
                    seen[id(sheet)], by = names, name
                    sheets.append({**sheet, "rooms": [[list(b)] for b in boxes], "door": 0.0})
                    seen[id(sheets[-1])] = names
            if not sheets:
                can = self._sees(tenant_id)
                if shows:
                    raise ValueError(f"This does not look like a floor plan. The language model sees: {shows}. A photo from outside does not show the rooms: describe such a building in words above.")
                raise ValueError(_nothing_found(filename, any(s["rooms"] for s in read), can["own"] or outside))
            notes.append({"kind": "assumed", "text": "No clear walls were found, so a language model said where the rooms are. Compare every room with the drawing."})
        elif len(sheets) < len(read):
            notes.append({"kind": "unread", "text": f"{len(read) - len(sheets)} of {len(read)} pages show no floor plan and were left out."})
        if why := next((s["no_net"] for s in read if s.get("no_net")), ""):
            notes.insert(0, {"kind": "assumed", "text": f"The older reader had to read this drawing, because the newer one cannot run on this server: {why}. The older one makes more mistakes and reads no words in a picture, so compare every room."})
        layout, pictures, lowest, more = self._layout_of(sheets, seen, length)
        layout["size_guessed"] = any(n["kind"] == "conflict" and n["text"].startswith("How large") for n in more)
        notes += more
        plan_id = f"plan-{uuid.uuid4().hex[:10]}"
        plan = {"plan_id": plan_id, "tenant_id": tenant_id, "name": re.sub(r"[_\W]+", " ", filename.rpartition(".")[0] or filename).strip()[:100] or "Building from a drawing", "text": "", "spec": None, "notes": notes,
                "read_by": by, "drawing": filename[:120], "lowest": lowest, "status": "DRAFT", "version": 0, "building_id": None, "made_by": email, "made_at": iso_now()}
        self.store.building_plans[plan_id] = plan
        for floor, picture in pictures.items():
            self.store.building_plan_pictures[f"{plan_id}:{floor}"] = {"plan_id": plan_id, "tenant_id": tenant_id, "floor": floor, "picture": picture}
        self._keep(plan, layout, f"Read from {filename}", email)
        return self.show(tenant_id, plan_id)

    @staticmethod
    def _layout_of(sheets: List[Dict[str, Any]], seen: Dict[int, Dict[int, Tuple[str, str]]], length: float) -> Tuple[Layout, Dict[int, str], int, List[Dict[str, Any]]]:
        """(layout, picture of each floor, which level the lowest one is, notes)"""
        notes: List[Dict[str, Any]] = []
        names = [seen.get(id(s)) or {n: (w, "") for n, w in words_in(s).items()} for s in sheets]
        large = [how_large(s, {n: understood(w) for n, (w, _) in known.items()}, length if k == 0 else 0.0) for k, (s, known) in enumerate(zip(sheets, names, strict=True))]
        order = list(_LARGE_FROM)
        best = min(range(len(sheets)), key=lambda k: order.index(large[k][1]))
        if len(sheets) > 1:  # sheets of one file have one scale, unless each says its own
            for k, (_, source) in enumerate(large):
                if _LARGE_FROM[source][1] and sheets[k]["size"] == sheets[best]["size"]:
                    large[k] = large[best]
        text, check = _LARGE_FROM[large[best][1]]
        notes.append({"kind": "conflict" if check else "assumed", "text": text})

        said = [floor_of_sheet(s) for s in sheets]
        # "Floor 1" is the entrance for whoever counts from 1, and "first floor" the one above it.
        from_one = all(v and v[1] for v in said) and min(v[0] for v in said if v) >= 1
        levels = [v[0] - from_one if v else None for v in said]
        if len(sheets) > 1 and (None in levels or len(set(levels)) < len(levels)):
            notes.append({"kind": "assumed", "text": "The sheets do not say which floor each one is, so they were taken in their order, from the ground upwards."})
            levels = list(range(len(sheets)))
        known_levels = [0 if v is None else v for v in levels]
        low = min(known_levels)
        floors = max(known_levels) - low + 1
        if floors > geometry.MOST_FLOORS:
            raise ValueError(f"A plan can have {geometry.MOST_FLOORS} floors at most.")
        if floors > len(sheets):
            notes.append({"kind": "conflict", "text": "A floor between the others is missing in the file. It is empty in this plan."})
        parts: List[Dict[str, Any]] = []
        codes: set[str] = set()
        pictures, places = {}, {}
        for sheet, known, (metre, _), level in sorted(zip(sheets, names, large, known_levels, strict=True), key=lambda one: one[3]):
            floor = level - low + 1
            some, (left, top) = floor_parts(sheet, known, floor, metre, codes)
            if len(some) < min(3, len(sheet["rooms"])) or hard_to_read(sheet, metre):
                notes.insert(0, {"kind": "unread", "text": f"The walls{f' of floor {floor}' if len(sheets) > 1 else ''} were hard to read, so many rooms are probably wrong. Compare every room, or describe the building in words: that can be quicker."})
            if too_blurred(sheet):
                notes.append({"kind": "unread", "text": f"The writing on this photo{f' of floor {floor}' if len(sheets) > 1 else ''} is blurred, so many names will be read wrongly. Take it again from closer and with more light, or check every name."})
            parts += some
            pictures[floor] = sheet["picture"]
            places[str(floor)] = {"x": round(-left / metre, 3), "y": round(-top / metre, 3), "w": round(sheet["size"][0] / metre, 3), "h": round(sheet["size"][1] / metre, 3), "metre": round(metre, 4)}
        if sum(p["kind"] in KINDS for p in parts) > geometry.MOST_ROOMS:
            raise ValueError(f"A plan can have {geometry.MOST_ROOMS} rooms at most. Send the floors one by one, please.")
        if not parts:
            raise ValueError("The rooms in this drawing would all be less than 1 m wide. Give the real length of the building, please.")
        width, depth = geometry.outline({"parts": parts})
        if max(width, depth) > 2 * geometry.MOST_LENGTH:
            raise ValueError("This building would be longer than half a kilometre. Give its real length, please.")
        layout = finished(parts, floors)
        layout["pictures"] = places
        return layout, pictures, low + 1, notes

    @staticmethod
    def _to_ask(layout: Layout, floor: int) -> List[Dict[str, Any]]:
        """Rooms whose words nobody has read yet: neither the drawing had them as text, nor a model has seen them, nor a person changed them."""
        return [p for p in layout["parts"] if p["floor"] == floor and p.get("seen") and not p.get("asked") and "kind" in p.get("unsure", ())]

    def read_names(self, tenant_id: str, role: str, actor_tenant: str, email: Optional[str], plan_id: str, version: int, floor: int, outside: bool = False) -> Dict[str, Any]:
        """The next rooms of this floor, cut out of the drawing, for a model that sees pictures. The page asks again until none is left ("to_ask")."""
        plan = self._now(tenant_id, role, actor_tenant, plan_id, version)
        kept = self.store.building_plan_pictures.get(f"{plan_id}:{floor}")
        old = self._version(plan)
        layout = json.loads(json.dumps(old["layout"]))
        some = self._to_ask(layout, floor)[:ON_ONE_SHEET]
        if not kept or not some:
            return self.show(tenant_id, plan_id)
        sees = self._sees(tenant_id)
        if not sees["own"] and not (outside and sees["outside"]):
            raise ValueError("Your institution has connected no AI model that can look at pictures. Name the rooms by hand: press a room, then type.")
        key = (tenant_id, plan_id, version, floor, outside)
        place = layout["pictures"][str(floor)]
        sheet = {"picture": kept["picture"], "size": [place["w"] * place["metre"], place["h"] * place["metre"]], "rooms": [[p["seen"]] for p in some]}
        found, by, doubtful = self._once(key, lambda: ask_twice(sheet, list(range(len(some))), self._asker(tenant_id, outside), READ_AGAIN if sees["own"] and not outside else 0.0))  # a service outside costs money each time
        if not by:
            self._answers.pop(key, None)  # so that trying again asks again
            raise ConflictError("The language model did not answer. Try it again, or name the rooms by hand.")
        if not found:  # rooms that do not exist, or no form at all: nobody has read these rooms
            self._answers.pop(key, None)
            raise ConflictError("The answer of the language model could not be used, so nothing was changed. Try it again, or name the rooms by hand.")
        # The model needed a while. What somebody has changed meanwhile counts.
        plan = self._now(tenant_id, role, actor_tenant, plan_id, version)
        written = {c for words, _ in found.values() if (c := understood(words).code)}
        for part in layout["parts"]:  # a number that was only a guess makes way for the same one that stands in the drawing
            if part["code"] in written and "code" in part.get("unsure", ()):
                part["code"] = ""
        codes = {p["code"] for p in layout["parts"] if p["code"]}
        for n, part in enumerate(some):
            part["asked"] = True  # also a room that the answer leaves out, or it would be asked for again and again
            words, kind = found.get(n, ("", ""))
            if words or kind:
                was = part["kind"]
                describe(part, understood(words), kind, codes, written)
                if part["kind"] != was:
                    part["doors"] = []
                if n in doubtful:
                    part["unsure"] = [*part.get("unsure", []), "words"]
        # A window, a basin, a cupboard: small, no word in it, and the model does not know it as anything.
        sizes = sorted(p["w"] * p["d"] for p in layout["parts"] if p["floor"] == floor and p["kind"] in KINDS)
        most = min(LARGEST_NICHE, 0.2 * sizes[len(sizes) // 2]) if sizes else 0.0
        nothing = {p["id"] for n, p in enumerate(some) if n in found and not any(found[n]) and p["w"] * p["d"] <= most}
        layout["parts"] = [p for p in layout["parts"] if p["id"] not in nothing]
        for part in layout["parts"]:
            if part["kind"] in KINDS and not part["code"]:
                part["code"] = next(c for n in range(1, 2000) if (c := f"{part['floor']}{n:02d}") not in codes)
                codes.add(part["code"])
        layout = geometry.with_doors(layout)
        self._keep(plan, layout, NAMES_READ, email)
        if old["what"] == NAMES_READ and old["number"] != plan.get("published_version"):  # one version for all of them is enough
            self.store.building_plan_versions.pop(f"{plan_id}:{old['number']}", None)
        if nothing:
            before = next((n for n in plan["notes"] if n.get("left_out")), None)
            count = len(nothing) + (before["left_out"] if before else 0)
            plan["notes"] = [n for n in plan["notes"] if n is not before] + [{"kind": "assumed", "left_out": count, "text": f"{count} small space{'s' if count > 1 else ''} without any word, like a cupboard or a window, {'were' if count > 1 else 'was'} left out. If one is a room, add it."}]
        if not any(n.get("by") == by for n in plan["notes"]):
            plan["notes"] = [*plan["notes"], {"kind": "assumed", "by": by, "text": f"The names in the picture were read by the language model {by}. It can misread a number: compare each room with the drawing."}]
        return self.show(tenant_id, plan_id)

    def picture(self, tenant_id: str, plan_id: str, floor: int) -> bytes:
        self._plan(tenant_id, plan_id)
        kept = self.store.building_plan_pictures.get(f"{plan_id}:{floor}")
        if not kept:
            raise ValueError("There is no drawing for this floor.")
        return base64.b64decode(kept["picture"])

    def read(self, tenant_id: str, text: str) -> Tuple[Dict[str, Any], List[Dict[str, Any]], str]:
        """The wishes in a description, what somebody should know about them, and who read it."""
        text = text.strip()
        if not text:
            raise ValueError("Describe the building, for example: a two-floor block with 6 classrooms on each floor and one laboratory.")
        if len(text) > MOST_TEXT:
            raise ValueError(f"This is too long. Describe the building in {MOST_TEXT} characters at most.")
        spec, unread = read_words(text)
        by = "rules"
        if unread or not spec["rooms"]:
            said, name = self.ask_model(tenant_id, text)
            if said and said["rooms"]:
                # The rules read numbers exactly. What they found counts, the model only adds what they did not understand.
                kinds = {r["kind"] for r in spec["rooms"]}
                spec = {**said, **{k: v for k, v in spec.items() if k != "rooms" and v}, "rooms": spec["rooms"] + [r for r in said["rooms"] if r["kind"] not in kinds]}
                by, unread = name, []
        new, notes = complete(check_spec(spec))
        for piece in unread:
            notes.insert(0, {"kind": "unread", "text": f"\"{piece}\" was not understood and is not in the plan."})
        if by != "rules":
            notes.insert(0, {"kind": "assumed", "text": "A language model helped to read this description. Compare the list of rooms with what you wrote."})
        return new, notes, by

    def new(self, tenant_id: str, role: str, actor_tenant: str, email: Optional[str], text: str = "", spec: Optional[Dict[str, Any]] = None, building_id: str = "", file: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        self._need(role, actor_tenant, tenant_id)
        if sum(p["tenant_id"] == tenant_id for p in self.store.building_plans.values()) >= MOST_PLANS:
            raise ValueError(f"There can be {MOST_PLANS} plans at most. Delete an old one.")
        by, building = "rules", None
        notes: List[Dict[str, Any]] = []
        wishes: Optional[Dict[str, Any]]
        if file is not None:
            name, layout = self._from_file(file)
            wishes, what = None, "Brought in from a file"
        else:
            if building_id:
                building = self.store.get_by_tenant(self.store.buildings, tenant_id, building_id)
                wishes, notes = complete(self._from_building(building))
                what = f"Rooms of {building['name']}"
                notes = [{"kind": "assumed", "text": "OmniSpace knows the rooms of this building, but not where they really are. This plan puts them in order; move them to where they belong."}]
            elif spec is not None:
                (wishes, notes), what = complete(check_spec(spec)), "Made from the list of rooms"
            else:
                wishes, notes, by = self.read(tenant_id, text)
                what = "Made from the description"
            name, layout = wishes["name"], geometry.generate(wishes)
        plan_id = f"plan-{uuid.uuid4().hex[:10]}"
        plan = {"plan_id": plan_id, "tenant_id": tenant_id, "name": name[:100], "text": text.strip(), "spec": wishes, "notes": notes, "read_by": by, "status": "DRAFT", "version": 0,
                "building_id": building["building_id"] if building else None, "made_by": email, "made_at": iso_now()}
        self.store.building_plans[plan_id] = plan
        self._keep(plan, layout, what, email)
        return self.show(tenant_id, plan_id)

    @staticmethod
    def _from_file(file: Dict[str, Any]) -> Tuple[str, Layout]:
        """A plan that was saved from here. Every number in it is checked again."""
        refused = ValueError("This is not a plan saved from OmniSpace (JSON).")
        try:
            old, parts = file["layout"], []
            floors = int(old["floors"])
            if file.get("format") != "omnispace-plan-1" or not 1 <= floors <= geometry.MOST_FLOORS or not 1 <= len(old["parts"]) <= 1200:
                raise refused
            for n, p in enumerate(old["parts"], 1):
                numbers = [float(p[k]) for k in "xywd"]
                if p["kind"] not in geometry.TITLES or not 1 <= int(p["floor"]) <= floors or not all(math.isfinite(v) for v in numbers):
                    raise refused
                part = {"id": f"p{n}", "floor": int(p["floor"]), "kind": p["kind"], "name": str(p.get("name") or geometry.TITLES[p["kind"]])[:100], "code": re.sub(r"\s+", "", str(p.get("code") or ""))[:20].upper(),
                        "seats": min(5000, max(0, int(p.get("seats") or 0))), "doors": [], **({"department": str(p["department"])[:80]} if p.get("department") else {}), **dict(zip("xywd", numbers, strict=True))}
                if part["kind"] in geometry.SHAFTS:
                    part["shaft"] = str(p.get("shaft") or f"{part['kind']}{n}")[:30]
                for door in list(p.get("doors") or [])[:6]:
                    if door["side"] in ("N", "S", "E", "W") and math.isfinite(float(door["at"])):
                        out = bool(door.get("out")) and part["kind"] in geometry.WALKS
                        part["doors"].append({"side": door["side"], "at": geometry._r(door["at"]), "w": geometry.ENTRANCE_W if out else geometry.DOOR_W, **({"out": True} if out else {})})
                parts.append(geometry._placed(part, {}))
            if sum(p["kind"] in KINDS for p in parts) > geometry.MOST_ROOMS:
                raise ValueError(f"A plan can have {geometry.MOST_ROOMS} rooms at most.")
            site = [float(v) for v in old.get("site") or ()]
            if site and (len(site) != 2 or not all(5 <= v <= 2000 for v in site)):
                raise refused
            layout = {"floors": floors, "storey": min(12.0, max(2.2, float(old.get("storey") or geometry.STOREY))), "capacity": min(100_000, max(0, int(old.get("capacity") or 0))), "site": site or None, "lift_wanted": bool(old.get("lift_wanted")), "parts": parts}
            return str(file.get("name") or "Plan from a file")[:100], geometry.with_doors(layout)
        except (KeyError, TypeError, AttributeError, OverflowError, IndexError):
            raise refused from None

    def _from_building(self, building: Dict[str, Any]) -> Dict[str, Any]:
        """The rooms that are in the campus already, as wishes that keep their code."""
        floors = {f["floor_id"]: int(f.get("level") or 0) for f in self.store.floors.values() if f["building_id"] == building["building_id"]}
        lowest = min(floors.values(), default=1)
        rooms = sorted((s for s in self.store.spaces.values() if s["building_id"] == building["building_id"]), key=lambda s: s["code"])
        if not rooms:
            raise ValueError(f"{building['name']} has no rooms yet. Describe it in words.")
        if len(rooms) > geometry.MOST_ROOMS:
            raise ValueError(f"A plan can have {geometry.MOST_ROOMS} rooms at most.")
        known = []
        for s in rooms:
            size = s.get("custom_dimensions") or {}
            kind = s["type"] if s["type"] in KINDS else "storage_room" if s.get("unit_category") in ("STORAGE", "UTILITY") else "classroom"
            known.append({"kind": kind, "count": 1, "on": [floors.get(s["floor_id"], lowest) - lowest + 1], "seats": s["capacity"], "w": size.get("w") or 0, "d": size.get("d") or 0, "near": "",
                          "given": {"code": s["code"], "name": s["name"], "space_id": s["space_id"], "type": s["type"], "department": s.get("department") or ""}})
        return {"name": building["name"], "floors": max(floors.values(), default=lowest) - lowest + 1, "rooms": known, "lowest": lowest}

    # ---- versions ----
    def _keep(self, plan: Dict[str, Any], layout: Layout, what: str, email: Optional[str]) -> None:
        """
        A new version behind the one on the screen. What had been undone is gone then, but its number is never used again: it may be
        the number that was published, or the one that somebody else still has on the screen.
        """
        there = self._versions(plan)
        number = max([plan["version"], plan.get("last_number", 0), *(v["number"] for v in there)]) + 1
        stay = [v["number"] for v in there if v["number"] <= plan["version"]][-(MOST_VERSIONS - 1):]
        for v in there:
            if v["number"] not in stay:
                del self.store.building_plan_versions[f"{plan['plan_id']}:{v['number']}"]
        plan["last_number"] = number
        self.store.building_plan_versions[f"{plan['plan_id']}:{number}"] = {
            "plan_id": plan["plan_id"], "tenant_id": plan["tenant_id"], "number": number, "what": what[:120], "at": iso_now(), "by": email, "layout": layout}
        self._show_version(plan, number)

    def _show_version(self, plan: Dict[str, Any], number: int) -> None:
        layout = self._version(plan, number)["layout"]
        plan.update(version=number, changed_at=iso_now(), floors=layout["floors"], rooms=sum(p["kind"] in KINDS for p in layout["parts"]), capacity=geometry.capacity(layout),
                    status="DRAFT" if plan.get("published_version") != number else "PUBLISHED")

    def _now(self, tenant_id: str, role: str, actor_tenant: str, plan_id: str, version: int) -> Dict[str, Any]:
        self._need(role, actor_tenant, tenant_id)
        plan = self._plan(tenant_id, plan_id)
        if plan["version"] != version:
            raise ConflictError("Somebody has changed this plan since you opened it. It is loaded again; make your change once more.")
        return plan

    def change(self, tenant_id: str, role: str, actor_tenant: str, email: Optional[str], plan_id: str, version: int, does: List[Dict[str, Any]], name: str = "") -> Dict[str, Any]:
        plan = self._now(tenant_id, role, actor_tenant, plan_id, version)
        if name.strip():
            plan["name"] = name.strip()[:100]
        if does:
            layout = self._version(plan)["layout"]
            self._keep(plan, geometry.change(layout, does), self._said(layout, does), email)
        return self.show(tenant_id, plan_id)

    @staticmethod
    def _said(layout: Layout, does: List[Dict[str, Any]]) -> str:
        one = does[0]
        part = next((p for p in layout["parts"] if p["id"] == one.get("id")), None)
        name = geometry._name(part) if part else geometry.TITLES.get(one.get("kind") or "", "")
        words = {"add": f"{name} added", "remove": f"{name} removed", "place": f"{name} moved or resized", "door": f"Door of {name}", "set": f"{name} described", "floors": f"{one.get('count')} floors", "scale": f"{one.get('w')} m long"}
        return words[one["do"]] + (f" and {len(does) - 1} more" if len(does) > 1 else "")

    def go(self, tenant_id: str, role: str, actor_tenant: str, plan_id: str, version: int, to: int) -> Dict[str, Any]:
        """Undo, redo, or any other version."""
        plan = self._now(tenant_id, role, actor_tenant, plan_id, version)
        if f"{plan_id}:{to}" not in self.store.building_plan_versions:
            raise ValueError("This version is not there any more.")
        self._show_version(plan, to)
        return self.show(tenant_id, plan_id)

    def again(self, tenant_id: str, role: str, actor_tenant: str, email: Optional[str], plan_id: str, version: int, spec: Dict[str, Any]) -> Dict[str, Any]:
        """Draw it again from a changed list of rooms. What was moved by hand is only in the older version then."""
        plan = self._now(tenant_id, role, actor_tenant, plan_id, version)
        wishes, notes = complete(check_spec({"name": plan["name"], **spec}))
        self._keep(plan, geometry.generate(wishes), "Drawn again from the list of rooms", email)
        plan.update(spec=wishes, notes=notes)
        return self.show(tenant_id, plan_id)

    def delete(self, tenant_id: str, role: str, actor_tenant: str, plan_id: str) -> Dict[str, Any]:
        """The plan only. Rooms that were published stay in the campus."""
        self._need(role, actor_tenant, tenant_id)
        plan = self._plan(tenant_id, plan_id)
        for v in self._versions(plan):
            del self.store.building_plan_versions[f"{plan_id}:{v['number']}"]
        for p in self._pictures(plan):
            del self.store.building_plan_pictures[f"{plan_id}:{p['floor']}"]
        del self.store.building_plans[plan_id]
        return {"deleted": plan["name"]}

    # ---- into the campus ----
    def publish(self, tenant_id: str, role: str, actor_tenant: str, email: Optional[str], plan_id: str, version: int, compared: bool = False) -> Dict[str, Any]:
        """The building with its floors and rooms, as they are on the screen. Rooms that are there already are updated, none is deleted."""
        plan = self._now(tenant_id, role, actor_tenant, plan_id, version)
        if plan.get("drawing") and not compared:
            raise ConflictError("This plan was read from a drawing by a program, which makes mistakes. Compare it with the drawing first, and say that you did.")
        layout = self._version(plan)["layout"]
        if layout.get("size_guessed"):
            raise ConflictError("The size of this building was only guessed. Set its real length under the plan first. If the length there is right already, press Set it.")
        wrong = [p["text"] for p in geometry.problems(layout) if p["wrong"]]
        if wrong:
            raise ConflictError(f"This plan cannot be published yet: {' '.join(wrong[:3])}{f' And {len(wrong) - 3} more.' if len(wrong) > 3 else ''}")
        building = self.store.buildings.get(plan["building_id"] or "")
        if building is None:  # a new one, and its name has to be free
            self.store.check_building_name_is_free(tenant_id, plan["name"])
        lowest = (plan["spec"] or {}).get("lowest") or plan.get("lowest", 1)
        codes = {s["space_id"]: s["code"] for s in self.store.spaces.values() if building and s["building_id"] == building["building_id"]}
        kept = plan.get("spaces") or {}
        rooms, parts, used = [], [p for p in layout["parts"] if p["kind"] in KINDS], set()
        for p in parts:
            known = p.get("space_id") or kept.get(p["id"])
            if known in used:  # a floor that was copied before copies became rooms of their own
                known = None
            used.add(known or "")
            rooms.append({
                "code": codes.get(known) or p["code"], "name": p["name"] if p["name"] != geometry.TITLES[p["kind"]] else f"{p['name']} {p['code']}", "type": p.get("type") if p.get("type") not in KINDS and p.get("type") else p["kind"],
                "floor_number": p["floor"] + lowest - 1, "capacity": max(1, p["seats"]), "exam_grade": p["kind"] == "exam_hall", "has_projector": KINDS[p["kind"]].teaches,
                "rect": {"x": round(p["x"] * 20 + 40), "y": round(p["y"] * 20 + 40), "w": round(p["w"] * 20), "h": round(p["d"] * 20)}, "custom_dimensions": {"w": p["w"], "d": p["d"], "h": layout["storey"]}})
        twice = [code for code, times in Counter(r["code"] for r in rooms).items() if times > 1]
        if twice:
            raise ConflictError(f"Two rooms would have the code {twice[0]}. Give one of them another code first.")
        done = self.spatial.publish_spatial_layout(role, actor_tenant, tenant_id, {"building": {"name": building["name"] if building else plan["name"], "floors_count": layout["floors"] + lowest - 1}, "rooms": rooms}, source_type="BUILDING_PLAN", source_prompt=plan["text"])
        new = building is None
        building = self.store.buildings[done["building"]["building_id"]]
        if new:
            building["kind"] = kind_for([p["kind"] for p in parts if not KINDS[p["kind"]].area])
        width, depth = geometry.outline(layout)
        building.update(plan_id=plan_id, dimensions={"w": width, "d": depth, "storey": layout["storey"]})
        here = {(s["code"], s.get("number")): s for s in self.store.spaces.values() if s["building_id"] == building["building_id"]}
        spaces = {}
        for p, r in zip(parts, rooms, strict=True):
            space = next((s for (code, number), s in here.items() if r["code"] in (code, number)), None)
            if space:
                spaces[p["id"]] = space["space_id"]
                if p.get("department"):
                    space["department"] = p["department"]
        left = sorted(s["code"] for s in here.values() if s["space_id"] not in spaces.values())
        if plan.get("drawing"):
            plan["compared_by"] = email
        plan.update(building_id=building["building_id"], spaces=spaces, status="PUBLISHED", published_version=plan["version"], published_at=iso_now(), published_by=email)
        self.ways.keep(building, layout, spaces, lowest, plan["published_at"])
        self.store.emit_event(tenant_id, "BUILDING_PLAN_PUBLISHED", {"name": plan["name"], "rooms": len(rooms)})
        return {"building_id": building["building_id"], "created": done["spaces_created"], "updated": done["spaces_updated"], "remarks": done["remarks"], "not_in_plan": left}

    # ---- files ----
    def as_file(self, tenant_id: str, plan_id: str, kind: str, floor: int = 1) -> Tuple[str, str, str]:
        """(content, media type, file name)"""
        plan = self._plan(tenant_id, plan_id)
        layout = self._version(plan)["layout"]
        name = re.sub(r"[^A-Za-z0-9]+", "_", plan["name"]).strip("_") or "plan"
        if kind == "svg":
            if not 1 <= floor <= layout["floors"]:
                raise ValueError("There is no such floor in this plan.")
            return geometry.as_svg(layout, floor, plan["name"]), "image/svg+xml", f"{name}_floor_{floor}.svg"
        if kind == "dxf":
            return geometry.as_dxf(layout, plan["name"]), "application/dxf", f"{name}.dxf"
        if kind == "gltf":
            return geometry.as_gltf(layout, plan["name"]), "model/gltf+json", f"{name}.gltf"
        clean = {**layout, "parts": [{k: v for k, v in p.items() if k not in ("space_id", "type", "seen", "asked", "unsure")} for p in layout["parts"]]}
        clean.pop("pictures", None)
        return json.dumps({"format": "omnispace-plan-1", "name": plan["name"], "note": NOT_CERTIFIED, "layout": clean}, indent=1, ensure_ascii=False), "application/json", f"{name}.json"



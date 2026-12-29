"""
Plans of buildings that do not exist yet, or are to be changed: from a description to a plan on the screen, by hand from there, and
then into the campus. backend/plan_words.py reads the description, backend/plan_geometry.py draws and checks.

Every change makes a new version, so undo, redo and going back are only another number. A plan with something wrong in it can be
kept, but not published. Publishing writes the rooms into the campus the same way as every other plan does
(SpatialAIEngine.publish_spatial_layout), so codes, floors and rights follow one set of rules.
"""

from __future__ import annotations

import json
import math
import re
import uuid
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

from backend import plan_geometry as geometry
from backend.amenities import kind_for
from backend.core import ConflictError, OmniSpaceStore, iso_now
from backend.local_llm import LocalModelError
from backend.plan_geometry import KINDS, NOT_CERTIFIED, Layout
from backend.plan_words import check_spec, complete, read_words
from backend.prompts import DESIGN
from backend.spatial_ai import _scrub_training_pii
from backend.way_inside import Ways

MOST_PLANS, MOST_VERSIONS, MOST_TEXT = 30, 60, 4000


class BuildingPlans:
    def __init__(self, store: OmniSpaceStore, spatial: Any, models: Any) -> None:
        self.store, self.spatial, self.models = store, spatial, models
        self.ways = Ways(store)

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
        return {"plans": sorted(plans, key=lambda p: p["changed_at"], reverse=True), "note": NOT_CERTIFIED,
                "kinds": [{"kind": k, "title": v.title, "per_seat": v.per_seat, "teaches": v.teaches} for k, v in KINDS.items()], "others": {**geometry.WALKS, **geometry.SHAFTS}}

    def show(self, tenant_id: str, plan_id: str) -> Dict[str, Any]:
        plan = self._plan(tenant_id, plan_id)
        layout, versions = self._version(plan)["layout"], self._versions(plan)
        width, depth = geometry.outline(layout)
        return {**plan, "layout": layout, "problems": geometry.problems(layout), "size": {"w": width, "d": depth}, "holds": geometry.capacity(layout), "note": NOT_CERTIFIED,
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
                    return check_spec(json.loads(found.group(0)) if found else None), model.name
                except (LocalModelError, ValueError, KeyError, TypeError):
                    continue
        return None, ""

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
        words = {"add": f"{name} added", "remove": f"{name} removed", "place": f"{name} moved or resized", "door": f"Door of {name}", "set": f"{name} described", "floors": f"{one.get('count')} floors"}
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
        del self.store.building_plans[plan_id]
        return {"deleted": plan["name"]}

    # ---- into the campus ----
    def publish(self, tenant_id: str, role: str, actor_tenant: str, email: Optional[str], plan_id: str, version: int) -> Dict[str, Any]:
        """The building with its floors and rooms, as they are on the screen. Rooms that are there already are updated, none is deleted."""
        plan = self._now(tenant_id, role, actor_tenant, plan_id, version)
        layout = self._version(plan)["layout"]
        wrong = [p["text"] for p in geometry.problems(layout) if p["wrong"]]
        if wrong:
            raise ConflictError(f"This plan cannot be published yet: {' '.join(wrong[:3])}{f' And {len(wrong) - 3} more.' if len(wrong) > 3 else ''}")
        building = self.store.buildings.get(plan["building_id"] or "")
        if building is None:  # a new one, and its name has to be free
            self.store.check_building_name_is_free(tenant_id, plan["name"])
        lowest = (plan["spec"] or {}).get("lowest", 1)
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
        clean = {**layout, "parts": [{k: v for k, v in p.items() if k not in ("space_id", "type")} for p in layout["parts"]]}
        return json.dumps({"format": "omnispace-plan-1", "name": plan["name"], "note": NOT_CERTIFIED, "layout": clean}, indent=1, ensure_ascii=False), "application/json", f"{name}.json"



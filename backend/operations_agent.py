"""
The operations agent: it looks at the coming week, finds what will go wrong, works out how to put it right, and either proposes
that or does it, whichever the institution has chosen.

Each run goes the same way: look (the detectors below), plan (which class goes to which room, worked out together by a solver),
act (only kinds of problems that the institution allows, at most MOST_AT_ONCE of them), check that the problem is really gone and
take the step back if it is not, and write down what was done. Everything it can do is one of two steps, moving a class to a
free room and reporting equipment for service, both through the same code as the buttons. No language model decides anything here.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from backend import extra_rights
from backend.core import (
    HARD_EXCLUDED_SPACE_TYPES,
    OPEN_TICKET_STATES,
    ROLE_PERMISSIONS,
    ConflictError,
    OmniSpaceStore,
    PermissionDeniedError,
    campus_when,
    class_title,
    iso_now,
    parse_iso,
    takes_classes,
    utc_now,
)

OFF, SUGGEST, ACT = "OFF", "SUGGEST", "ACT"
KINDS = {
    "CLOSED_ROOM": "A class in a room that is closed",
    "TWO_CLASSES": "Two classes in one room at the same time",
    "TOO_SMALL": "A class with more people than seats",
    "SERVICE_DUE": "Equipment that needs a service",
}
AHEAD = timedelta(days=7)
NOTICE = timedelta(hours=2)  # by itself it moves no class that starts sooner: people are on their way
MOST_AT_ONCE = 10
KEPT = timedelta(days=60)
EXAM = 80  # priority from which a class counts as an exam: those are only ever proposed
WAITING, NEEDS_YOU = "WAITING", "NEEDS_YOU"  # NEEDS_YOU: it found no way
Problem = Dict[str, Any]
NEEDED = {"MOVE": ("manage_timetable", "book_rooms", "move_classes"), "SERVICE": ("manage_repairs",)}  # rights the admin may have taken away


class OperationsAgent:
    def __init__(self, store: OmniSpaceStore, scheduler: Any, equipment: Any) -> None:
        self.store = store
        self.scheduler = scheduler
        self.equipment = equipment
        self.tell: Callable[..., Any] = lambda *_a, **_k: None  # (tenant_id, event, title, message, only_to=())
        self.teachers_of: Callable[[str], Callable[[Dict[str, Any]], List[str]]] = lambda _tenant: lambda _ev: []

    # ------------------------------------------------------------------
    # What people see and decide
    # ------------------------------------------------------------------
    @staticmethod
    def _may(role: str) -> None:
        if not ROLE_PERMISSIONS.get(role, {}).get("manage_hierarchy"):
            raise PermissionDeniedError("Only the facility manager and admins can see and decide this.")

    def _may_do(self, role: str, *steps: str) -> None:
        """What somebody may not do with their own hands they cannot have done by the agent either."""
        self._may(role)
        for step in steps:
            for right in NEEDED.get(step, ()):
                extra_rights.role_for(right, role)  # raises if it is switched off for this person

    def settings(self, tenant_id: str) -> Dict[str, Any]:
        saved = self.store.agent_settings.get(tenant_id) or {}
        return {"mode": saved.get("mode", SUGGEST), "by_itself": list(saved.get("by_itself", [])), "last_run": saved.get("last_run")}

    def change_settings(self, tenant_id: str, role: str, mode: str, by_itself: Sequence[str]) -> Dict[str, Any]:
        self._may(role)
        self.store._assert_tenant(tenant_id)
        if mode not in (OFF, SUGGEST, ACT):
            raise ValueError("Choose off, suggest, or act.")
        if set(by_itself) - set(KINDS):
            raise ValueError("The agent does not know one of these kinds of problems.")
        if mode == ACT and not by_itself:
            raise ValueError("Choose at least one kind of problem that it may solve by itself.")
        if mode == ACT:
            self._may_do(role, *({"SERVICE" if kind == "SERVICE_DUE" else "MOVE" for kind in by_itself}))
        self.store.agent_settings[tenant_id] = {**self.settings(tenant_id), "tenant_id": tenant_id, "mode": mode, "by_itself": sorted(set(by_itself))}
        return self.settings(tenant_id)

    def _of(self, tenant_id: str) -> List[Dict[str, Any]]:
        return [p for p in self.store.agent_proposals.values() if p["tenant_id"] == tenant_id]

    def overview(self, tenant_id: str, role: str) -> Dict[str, Any]:
        self._may(role)
        self.store._assert_tenant(tenant_id)
        mine = sorted(self._of(tenant_id), key=lambda p: p["made_at"], reverse=True)
        open_ones = [p for p in mine if p["status"] in (WAITING, NEEDS_YOU)]
        return {
            "settings": self.settings(tenant_id), "kinds": KINDS,
            "open": sorted(open_ones, key=lambda p: (p.get("starts") or "9", p["made_at"])),
            "past": [{**p, "may_undo": self._undo_problem(p) is None} for p in mine if p["status"] not in (WAITING, NEEDS_YOU, "GONE")][:50],
        }

    def in_words(self, tenant_id: str, role: str) -> str:
        """For the assistant."""
        open_ones = self.overview(tenant_id, role)["open"]
        return "\n".join(f"{p['title']} {p['plan']}" for p in open_ones[:8]) or "The operations agent sees no problem in the coming week."

    def approve(self, tenant_id: str, role: str, who: Optional[str], proposal_id: str) -> Dict[str, Any]:
        self._may(role)
        p = self.store.get_by_tenant(self.store.agent_proposals, tenant_id, proposal_id)
        if p["status"] != WAITING:
            raise ConflictError("This is not waiting for an answer any more.")
        self._may_do(role, p["step"]["do"])
        self._do(p, who or role)
        return p

    def decline(self, tenant_id: str, role: str, who: Optional[str], proposal_id: str) -> Dict[str, Any]:
        """It is not proposed again."""
        self._may(role)
        p = self.store.get_by_tenant(self.store.agent_proposals, tenant_id, proposal_id)
        if p["status"] not in (WAITING, NEEDS_YOU):
            raise ConflictError("This is not waiting for an answer any more.")
        p.update(status="DECLINED", by=who or role, done_at=iso_now())
        return p

    def undo(self, tenant_id: str, role: str, who: Optional[str], proposal_id: str) -> Dict[str, Any]:
        self._may(role)
        p = self.store.get_by_tenant(self.store.agent_proposals, tenant_id, proposal_id)
        problem = self._undo_problem(p)
        if problem:
            raise ConflictError(problem)
        self._may_do(role, "MOVE")
        self._put_back(p)
        p.update(status="UNDONE", undone_by=who or role, undone_at=iso_now())
        self._tell_teacher(p, back=True)
        return p

    def _undo_problem(self, p: Dict[str, Any]) -> Optional[str]:
        step = p.get("step") or {}
        if p["status"] != "DONE" or step.get("do") != "MOVE":
            return "Only a class that was moved can go back."
        ev = self.store.schedules.get(step["event_id"])
        if not ev or ev["status"] != "ACTIVE" or ev["space_id"] != step["to"] or ev["start_time"] != p["starts"]:
            return "This class was changed since then."
        if parse_iso(ev["start_time"]) <= utc_now():
            return "This class has already begun."
        if step["from"] not in self.store.spaces:
            return "The old room does not exist any more."
        there = [o for o in self._at(ev["tenant_id"], step["from"], parse_iso(ev["start_time"]), parse_iso(ev["end_time"])) if o["event_id"] != ev["event_id"]]
        # Two classes that were in one room before may be there again. Anybody who came later may not be pushed aside.
        return "Another class is in the old room now." if {o["event_id"] for o in there} - set(step.get("shared_with", [])) else None

    # ------------------------------------------------------------------
    # One run
    # ------------------------------------------------------------------
    def run(self, tenant_id: str) -> Dict[str, Any]:
        self.store._assert_tenant(tenant_id)
        settings = self.settings(tenant_id)
        if settings["mode"] == OFF:
            return {"found": 0, "new": 0, "done": 0}
        problems = {p["key"]: p for p in self.look(tenant_id)}
        known = {p["key"]: p for p in sorted(self._of(tenant_id), key=lambda p: p["made_at"])}
        for p in self._of(tenant_id):
            if p["status"] in (WAITING, NEEDS_YOU) and p["key"] not in problems:
                p.update(status="GONE", done_at=iso_now())
            elif p["status"] not in (WAITING, NEEDS_YOU) and p["made_at"] < (utc_now() - KEPT).isoformat():
                del self.store.agent_proposals[p["proposal_id"]]
        # What was declined, taken back or did not work is left to people.
        wanted = [p for key, p in problems.items() if key not in known or known[key]["status"] in (WAITING, NEEDS_YOU, "GONE", "DONE")]
        planned = self.plan(tenant_id, wanted)
        new, done = [], []
        for problem, step, plan in planned:
            old = known.get(problem["key"])
            waited = bool(old and old["status"] in (WAITING, NEEDS_YOU))
            if old and waited and self._same_step(old["step"], step):
                p = old
                p.update(plan=plan, title=problem["title"], starts=problem.get("starts"), exam=problem.get("exam", False))
            else:
                if old and waited:  # another room than the one somebody may be looking at right now: their yes must not count for it
                    del self.store.agent_proposals[old["proposal_id"]]
                p = {
                    "proposal_id": f"op-{uuid.uuid4().hex[:10]}", "tenant_id": tenant_id, "kind": problem["kind"], "key": problem["key"], "title": problem["title"],
                    "starts": problem.get("starts"), "exam": problem.get("exam", False), "step": step, "plan": plan, "status": WAITING if step else NEEDS_YOU, "made_at": iso_now()}
                self.store.agent_proposals[p["proposal_id"]] = p
                if not waited:  # people have been told about this problem already
                    new.append(p)
            if step and settings["mode"] == ACT and self._may_act(p, settings["by_itself"]) and len(done) < MOST_AT_ONCE:
                try:
                    self._do(p, "")
                    done.append(p)
                except ConflictError as exc:  # something came in between: it is looked at again in the next run
                    p["plan"] = str(exc)
        self.store.agent_settings[tenant_id] = {**settings, "tenant_id": tenant_id, "last_run": iso_now()}
        waiting = [p for p in new if p["status"] in (WAITING, NEEDS_YOU)]
        if done or waiting:
            lines = [f"Done: {p['title']} {p['checked']}" for p in done] + [f"{'Your decision' if p['step'] else 'Needs you'}: {p['title']} {p['plan']}" for p in waiting]
            self.tell(tenant_id, "AGENT_REPORT", "What the operations agent found", "\n".join(lines[:15]))
        return {"found": len(problems), "new": len(new), "done": len(done)}

    @staticmethod
    def _same_step(one: Optional[Dict[str, Any]], other: Optional[Dict[str, Any]]) -> bool:
        return all((one or {}).get(k) == (other or {}).get(k) for k in ("do", "event_id", "asset_id", "from", "to"))

    @staticmethod
    def _may_act(p: Dict[str, Any], by_itself: Sequence[str]) -> bool:
        soon = p["starts"] and parse_iso(p["starts"]) < utc_now() + NOTICE
        return p["kind"] in by_itself and not p["exam"] and not soon

    # -- look ----------------------------------------------------------
    def _coming(self, tenant_id: str) -> List[Dict[str, Any]]:
        """The classes of the coming week, and those that are on now."""
        now = utc_now()
        by_room = self.store.classes_by_room(tenant_id, now, now + AHEAD)
        found = [ev for classes in by_room.values() for ev in classes]
        return sorted(found, key=lambda ev: (parse_iso(ev["start_time"]), ev["event_id"]))

    def _at(self, tenant_id: str, space_id: str, start: datetime, end: datetime) -> List[Dict[str, Any]]:
        return self.store.classes_by_room(tenant_id, start, end).get(space_id, [])

    def look(self, tenant_id: str) -> List[Problem]:
        """Everything that will go wrong. A class has at most one problem here: moving it once solves all of them."""
        org, spaces = self.store.organizations[tenant_id], self.store.spaces
        closed = self.store.closed_rooms(tenant_id)
        found: Dict[str, Problem] = {}

        def add(kind: str, ev: Dict[str, Any], why: str) -> None:
            exam = ev.get("priority_weight", 50) >= EXAM
            found.setdefault(ev["event_id"], {
                "kind": kind, "key": f"{kind}:{ev['event_id']}:{ev['space_id']}:{ev['start_time']}", "event": ev, "starts": ev["start_time"], "exam": exam,
                "title": f"{class_title(ev)}, {campus_when(ev['start_time'], ev['end_time'], org)}: {why}"})

        coming, now = self._coming(tenant_id), utc_now()
        in_room: Dict[str, List[Dict[str, Any]]] = {}
        for ev in coming:
            room = spaces[ev["space_id"]]
            if parse_iso(ev["start_time"]) <= now:  # nobody moves a class that is on, but the next one cannot have its room
                in_room.setdefault(ev["space_id"], []).append(ev)
                continue
            if ev["space_id"] in closed:
                add("CLOSED_ROOM", ev, f"{room['code']} is closed.")
            for other in in_room.get(ev["space_id"], []):
                if parse_iso(other["end_time"]) > parse_iso(ev["start_time"]):
                    # The less important one goes; of two alike, the one that starts later.
                    goes, stays = (other, ev) if other.get("priority_weight", 50) < ev.get("priority_weight", 50) and parse_iso(other["start_time"]) > now else (ev, other)
                    add("TWO_CLASSES", goes, f"{class_title(stays)} is in {room['code']} too.")
            in_room.setdefault(ev["space_id"], []).append(ev)
            if (ev.get("attendee_count") or 0) > room["capacity"]:
                add("TOO_SMALL", ev, f"{ev['attendee_count']} people, but {room['code']} has {room['capacity']} seats.")
        reported = {w.get("asset_id") for w in self.store.work_orders.values() if w["tenant_id"] == tenant_id and w["status"] in OPEN_TICKET_STATES}
        for asset in self.store.assets.values():
            if asset["tenant_id"] == tenant_id and asset["health_status"] in ("WARNING", "CRITICAL") and asset["asset_id"] not in reported and asset["space_id"] in spaces:
                used = asset["cumulative_runtime_hrs"] - asset.get("last_serviced_runtime_hrs", 0.0)
                found[asset["asset_id"]] = {
                    "kind": "SERVICE_DUE", "key": f"SERVICE_DUE:{asset['asset_id']}:{asset.get('last_serviced_runtime_hrs', 0.0)}", "asset": asset,
                    "title": f"{asset['name']} in {spaces[asset['space_id']]['code']}: {used:g} of {asset['maintenance_threshold_hrs']:g} hours until its service are used up."}
        return list(found.values())

    # -- plan ----------------------------------------------------------
    def plan(self, tenant_id: str, problems: List[Problem]) -> List[Tuple[Problem, Optional[Dict[str, Any]], str]]:
        """What to do about each problem, or in words why there is no way."""
        planned: List[Tuple[Problem, Optional[Dict[str, Any]], str]] = []
        moving = [p for p in problems if "event" in p]
        rooms = self._choose_rooms(tenant_id, moving)
        for p in problems:
            if "asset" in p:
                planned.append((p, {"do": "SERVICE", "asset_id": p["asset"]["asset_id"]}, "Report it to the repair team."))
                continue
            ev, room = p["event"], rooms.get(p["event"]["event_id"])
            if room is None:
                planned.append((p, None, self._why_no_room(tenant_id, ev)))
                continue
            old = self.store.spaces[ev["space_id"]]
            near = "in the same building" if room["building_id"] == old["building_id"] else f"in {room['building_name']}"
            planned.append((p, {"do": "MOVE", "event_id": ev["event_id"], "from": ev["space_id"], "to": room["space_id"]},
                            f"Move it to {room['code']}, {near}, {room['capacity']} seats, free the whole time."))
        return planned

    def _fits(self, tenant_id: str, ev: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Rooms that this class could go to, whoever is in them."""
        old = self.store.spaces[ev["space_id"]]
        closed = self.store.closed_rooms(tenant_id)
        seats = ev.get("attendee_count") or old["capacity"]
        special = old["type"] in HARD_EXCLUDED_SPACE_TYPES
        return [
            sp for sp in self.store.get_enriched_spaces(tenant_id)
            if sp["space_id"] != ev["space_id"] and sp["space_id"] not in closed and sp["capacity"] >= seats
            and (sp["type"] == old["type"] if special else takes_classes(sp))  # a chemistry lab only for a chemistry lab
            and (sp.get("has_projector") or not old.get("has_projector")) and (sp.get("exam_grade") or ev.get("priority_weight", 50) < EXAM)
        ]

    def _choose_rooms(self, tenant_id: str, moving: List[Problem]) -> Dict[str, Dict[str, Any]]:
        """
        A free room for as many of these classes as possible, all of them considered together, so that one does not take the only
        room that fits another. Then: the same building, the same kind of room, and few empty seats.
        """
        if not moving:
            return {}
        from ortools.sat.python import cp_model  # takes a moment to load, and only this and the exam planner need it

        model = cp_model.CpModel()
        choice: Dict[Tuple[str, str], Any] = {}
        rooms: Dict[str, Dict[str, Any]] = {}
        cost = []
        times = {p["event"]["event_id"]: (parse_iso(p["event"]["start_time"]), parse_iso(p["event"]["end_time"])) for p in moving}
        for p in moving:
            ev = p["event"]
            start, end = times[ev["event_id"]]
            taken = self.store.classes_by_room(tenant_id, start, end)
            old, seats = self.store.spaces[ev["space_id"]], ev.get("attendee_count") or 0
            free = [sp for sp in self._fits(tenant_id, ev) if sp["space_id"] not in taken]
            for sp in sorted(free, key=lambda sp: (sp["building_id"] != old["building_id"], sp["capacity"], sp["code"]))[:40]:
                rooms[sp["space_id"]] = sp
                chosen = choice[ev["event_id"], sp["space_id"]] = model.new_bool_var("")
                walk = self.scheduler.get_walk_time(tenant_id, old["building_id"], sp["building_id"])
                away = 0 if sp["building_id"] == old["building_id"] else 200 + 10 * (walk if walk is not None else 15)
                cost.append(chosen * (away + (0 if sp["type"] == old["type"] else 150) + min(300, sp["capacity"] - seats) - 100_000 * (1 + ev.get("priority_weight", 50) // 10)))
            model.add_at_most_one(choice[e, r] for e, r in choice if e == ev["event_id"])
        ids = list(times)
        for n, one in enumerate(ids):
            for other in ids[n + 1:]:
                if times[one][0] < times[other][1] and times[other][0] < times[one][1]:
                    for room in rooms:
                        if (one, room) in choice and (other, room) in choice:
                            model.add_at_most_one(choice[one, room], choice[other, room])
        model.minimize(sum(cost))
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds, solver.parameters.num_workers, solver.parameters.random_seed = 3, 1, 1
        if solver.solve(model) not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return {}
        return {e: rooms[r] for (e, r), chosen in choice.items() if solver.value(chosen)}

    def _why_no_room(self, tenant_id: str, ev: Dict[str, Any]) -> str:
        fits = self._fits(tenant_id, ev)
        seats = ev.get("attendee_count") or self.store.spaces[ev["space_id"]]["capacity"]
        if not fits:
            return f"No other room fits: it needs {seats} seats and the same equipment. Split the class or find a room outside."
        return f"{len(fits)} other room{'s fit' if len(fits) > 1 else ' fits'}, but none is free the whole time. Another time would work better."

    # -- act and check -------------------------------------------------
    def _do(self, p: Dict[str, Any], who: str) -> None:
        """Carries it out if everything is still as it was when it was planned, and checks what came of it."""
        problem = next((q for q in self.look(p["tenant_id"]) if q["key"] == p["key"]), None)
        if problem is None:
            raise ConflictError("This has been solved already.")
        p["exam"] = problem.get("exam", False)
        if not who and p["exam"]:
            raise ConflictError("This is an exam now. The agent never moves one by itself.")
        step = p["step"]
        if step["do"] == "SERVICE":
            asset = self.store.assets[step["asset_id"]]
            made = self.equipment.create_work_order(p["tenant_id"], "FACILITY_MANAGER", asset["space_id"], f"{asset['name']} is due for a service.", asset_id=asset["asset_id"], closes_room=False)
            step["ticket_id"] = made["ticket_id"]
        else:
            ev, new = self.store.schedules[step["event_id"]], self.store.spaces.get(step["to"])
            start, end = parse_iso(ev["start_time"]), parse_iso(ev["end_time"])
            if new is None or new["space_id"] not in {sp["space_id"] for sp in self._fits(p["tenant_id"], ev)} or self._at(p["tenant_id"], new["space_id"], start, end):
                raise ConflictError("The new room is not free any more. The agent looks for another one.")
            step["shared_with"] = [o["event_id"] for o in self._at(p["tenant_id"], step["from"], start, end) if o["event_id"] != ev["event_id"]]
            step["before"] = {k: ev.get(k) for k in ("space_id", "buffer_mins", "planned_space_id", "relocated_from", "moved_at")}
            self.scheduler._move(p["tenant_id"], ev, self.store.spaces[step["from"]], new, ev.get("buffer_mins", 10))
        ids = {step.get("event_id"), step.get("asset_id")} - {None}
        left = [q for q in self.look(p["tenant_id"]) if (q.get("event", {}).get("event_id") or q.get("asset", {}).get("asset_id")) in ids]
        if left:
            if step["do"] == "MOVE":
                self._put_back(p)
            p.update(status="FAILED", by=who, done_at=iso_now(), checked=f"It did not help, so nothing was changed: {left[0]['title']}")
            return
        p.update(status="DONE", by=who, done_at=iso_now(), checked=f"Reported as {step['ticket_id']}." if step["do"] == "SERVICE" else f"Now in {self.store.spaces[step['to']]['code']}, checked.")
        self._tell_teacher(p)

    def _put_back(self, p: Dict[str, Any]) -> None:
        ev, step = self.store.schedules[p["step"]["event_id"]], p["step"]
        for field, value in step["before"].items():
            if value is None:
                ev.pop(field, None)
            else:
                ev[field] = value
        self.store.emit_event(p["tenant_id"], "SCHEDULE_MOVED", {
            "space_id": ev["space_id"], "course": class_title(ev), "room": self.store.spaces[ev["space_id"]]["code"], "moved_from": self.store.spaces[step["to"]]["code"]})

    def _tell_teacher(self, p: Dict[str, Any], back: bool = False) -> None:
        if p["step"]["do"] != "MOVE" or p["status"] == "FAILED":
            return
        ev = self.store.schedules[p["step"]["event_id"]]
        teachers = [t for t in self.teachers_of(p["tenant_id"])(ev) if "@" in t]
        if teachers:
            when = campus_when(ev["start_time"], ev["end_time"], self.store.organizations[p["tenant_id"]])
            code = self.store.spaces[ev["space_id"]]["code"]
            self.tell(p["tenant_id"], "CLASS_MOVED", f"{class_title(ev)} is {'back' if back else 'now'} in {code}", f"{class_title(ev)}, {when}, is {'back' if back else 'now'} in {code}. Please tell your students.", only_to=teachers)


def run_all(agent: OperationsAgent, persistence: Any, institutions: Sequence[str]) -> Dict[str, Any]:
    """The regular job. An institution where nothing is wrong and nothing waits is only read."""
    done = 0
    for tenant_id in institutions:
        if agent.settings(tenant_id)["mode"] == OFF:
            continue
        with persistence.looking(agent.store, tenant_id):
            something = agent.look(tenant_id) or any(p["status"] in (WAITING, NEEDS_YOU) for p in agent._of(tenant_id))
        if something:
            with persistence.change(agent.store, tenant_id):
                done += agent.run(tenant_id)["done"]
    return {"done": done, "at": datetime.now(timezone.utc).isoformat()}

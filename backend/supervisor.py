"""
Tasks of several steps: "Generate next month's exam timetable" becomes read the rules, make the plan, work it out, check it, ask.

This is a controller, not a crowd of language models. Each role (ROLES) owns a few tools (TOOLS), and a tool is an ordinary function
of this app with typed arguments. Which tools a task uses, and in which order, stands in RECIPES. A language model is asked for two
things only: to read a wish that the rules here did not understand (`_ask_model`), and to read the description of a building. It
never chooses a tool, never sees a result and never decides that something may be done.

What holds for every task:
- Every step is made with the rights of whoever presses the button, checked again at each step, by the same code as the pages.
- READ looks something up, DRAFT makes a plan that changes nothing on the campus, CHECK looks at it again with other code than the one
  that made it. CHANGE is never done by itself: somebody who may do it on the page itself says yes, to exactly what was shown.
- A step is taken (`token`), then done. The result and the mark "done" are saved in one go, so nothing is done twice. A step whose
  worker disappeared is taken again after STALE, TRIES times at most.
- There are limits for steps, seconds and calls to models, MOST_AT_ONCE tasks work at the same time and the others wait in line.
- Tasks are worked on while somebody has them open. Nothing goes on in the name of a person who has left.
"""

from __future__ import annotations

import json
import re
import uuid
from calendar import monthrange
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from time import monotonic
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Tuple

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from backend import assistant_reading as reading
from backend import extra_rights
from backend.institution_parts import why_off
from backend import plan_geometry as geometry
from backend.assistant import scrub_personal_data
from backend.core import OPEN_TICKET_STATES, ConflictError, OmniSpaceStore, PermissionDeniedError, campus_timezone, campus_when, for_teaching, iso_now, parse_iso, takes_classes, utc_now
from backend.exams import CannotPlan
from backend.foresight import CannotLookAhead
from backend.local_llm import LocalModelError
from backend.prompts import FOR_A_MODEL, TASK
from backend.quantities import in_digits, quantities

READ, DRAFT, CHECK, CHANGE = "READ", "DRAFT", "CHECK", "CHANGE"
ASKING, QUEUED, RUNNING, NEEDS_YES, DONE, FAILED, CANCELLED = "ASKING", "QUEUED", "RUNNING", "NEEDS_YES", "DONE", "FAILED", "CANCELLED"
OPEN = (ASKING, QUEUED, RUNNING, NEEDS_YES)
MOST_TEXT, MOST_OPEN, MOST_AT_ONCE, TRIES = 4000, 10, 2, 3
STALE = timedelta(seconds=90)  # longer than any step may take
MOST_SECONDS, MOST_MODEL_CALLS, MOST_STEPS = 180.0, 4, 10
KEPT = timedelta(days=90)
ROLES = {
    "supervisor": "Supervisor", "design": "Campus design", "rooms": "Rooms", "exams": "Exams", "attendance": "Attendance", "analysis": "Analysis",
    "knowledge": "Documents", "checker": "Checker",
}


# ---- what a task needs to know, typed --------------------------------------------------
ADMINS = ("CENTRAL_ADMIN", "PLATFORM_ADMIN", "ON_PREM_ADMIN")
FOR_ADMINS = ("manage_rooms", "approve_plans")  # steps that only an admin does, or somebody the admin has allowed to

class _Args(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


class BuildingArgs(_Args):
    text: str = Field(min_length=10, max_length=MOST_TEXT, title="Describe the building")


class PeriodArgs(_Args):
    first_day: date = Field(title="First day")
    last_day: date = Field(title="Last day")


class ExamArgs(PeriodArgs):
    minutes: int = Field(default=180, ge=15, le=480, title="Minutes for each exam")


class RoomArgs(PeriodArgs):
    only_trouble: bool = False


class SeatArgs(_Args):
    students: int = Field(ge=1, le=100_000, title="Students")
    day: date = Field(title="Day")
    start: time = Field(title="From")
    end: time = Field(title="To")

    @field_validator("start", "end", mode="before")
    @classmethod
    def _in_full(cls, said: Any) -> Any:
        """The model writes 9:00 or 9 now and then."""
        short = re.fullmatch(r"(\d{1,2})(?::(\d\d))?", str(said).strip())
        return f"{int(short[1]):02d}:{short[2] or '00'}" if short else said


class ReportArgs(_Args):
    pass


class Doing(NamedTuple):
    """What a tool gets. `state` is what the steps of this task tell each other."""
    tenant_id: str
    role: str
    email: Optional[str]
    actor_tenant: str
    args: Any
    state: Dict[str, Any]


class Said(NamedTuple):
    """What a tool answers."""
    text: str
    notes: List[str] = []
    state: Dict[str, Any] = {}


class Tool(NamedTuple):
    role: str
    kind: str
    title: str
    right: str  # of backend/extra_rights.py: who has it switched off is refused, who got it on top may do it
    do: Callable[[Doing], Said]


class Recipe(NamedTuple):
    title: str
    args: type[_Args]
    tools: Tuple[str, ...]
    page: str  # where the plan can be looked at and changed by hand


RECIPES: Dict[str, Recipe] = {
    "BUILDING": Recipe("Plan a building", BuildingArgs, ("design.draw", "checker.building", "design.publish"), "tab-building-plans"),
    "EXAMS": Recipe("Plan exams", ExamArgs, ("knowledge.exam_rules", "exams.draft", "exams.solve", "checker.exams", "exams.publish"), "tab-exams"),
    "ROOMS": Recipe("Better rooms for the timetable", RoomArgs, ("rooms.draft", "rooms.solve", "checker.rooms", "rooms.put"), "tab-allocation"),
    "SEATS": Recipe("Rooms for many students at one time", SeatArgs, ("rooms.seats", "checker.seats", "rooms.book"), "tab-scheduler"),
    "REPORT": Recipe("Report about the institution", ReportArgs, ("rooms.figures", "exams.figures", "attendance.figures", "analysis.ahead", "checker.report"), ""),
}

# ---- understanding a wish --------------------------------------------------------------
_MAKE = r"\b(?:create|design|draw|draft|generate|make|build|plan|prepare|schedule|write|set up|give me|i need|we need)\b"
_WISHES: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("REPORT", re.compile(_MAKE + r".*\b(?:institut\w+|performance|campus|management|monthly|annual|yearly)\b.*\breport\b|"
                          # "The dean wants numbers about our rooms on paper"
                          r"\b(?:want|wants|need|needs|give|send|write|print)\b.*\b(?:numbers|figures|statistics|stats)\b.*\b(?:about|on|of|for)\b.*\b(?:rooms?|institut\w+|campus|college|buildings?)\b.*\b(?:on\s+paper|in\s+writing|written|report|printed)\b|"
                          # "Write up for the principal how often our rooms stand empty", "Summarise how well our rooms are used"
                          r"\b(?:write\s+(?:up|down)|summari[sz]e|sum\s+up|put\s+together|tell\s+the\s+\w+)\b.*\bhow\s+(?:often|well|much|full|busy|many)\b.*\b(?:rooms?|classrooms?|halls?|buildings?|campus|space)\b")),
    ("EXAMS", re.compile(_MAKE + r".*(?:\bexam\w*\b.*\b(?:time ?table|schedule|plan|date ?sheet)\b|\b(?:time ?table|schedule|date ?sheet)\b.*\bexam\w*\b)|" + r"\b(?:plan|schedule)\b.*\bexams\b")),
    ("BUILDING", re.compile(_MAKE + r".*\b(?:building|block|floor plan)\b.*\b(?:floors?|storeys?|stories|classrooms?|labs?|laborator\w+|rooms)\b|"
                            + _MAKE + r".*\b(?:new|\w+[- ](?:floor|storey|story))\b.*\b(?:building|block)\b|"
                            # "Draw us a guest house with two floors": not "a party in the guest house"
                            + r"\b(?:(?:draw|design|sketch|draft|plan|build|construct)\s+(?:me\s+|us\s+)?an?|need\s+a\s+new)\s+(?:(?!party|class|event|in\b|at\b|for\b)[\w-]+\s+){0,4}(?:house|hostel|dormitory|library|canteen|school|centre|center|clinic|hall|villa|tower|wing|annex\w*)\b"
                            + r"[^.?!]*\bwith\b[^.?!]*\b(?:floors?|storeys?|stories|\w*rooms|labs?|laborator\w+|offices|lifts?|kitchens?|\w*\s?halls?|studios?|workshops?|librar\w+|canteens?|toilets?|beds)\b")),
    # "We want a small studio house with one floor and four workshops"
    ("BUILDING", re.compile(r"\b(?:we|i)\s+(?:want|need|would\s+like)\s+an?\s+(?:(?!party|class|event|in\b|at\b|for\b|room\b)\w+\s+){0,3}(?:house|building|hostel|dormitory|library|centre|center|clinic|villa|wing|annex\w*)\s+with\b[^.?!]*\b(?:floors?|storeys?|stories)\b")),
    ("SEATS", re.compile(r"\b(?:allocate|assign|distribute|spread|split|seat)\b(?=.*\b(?:rooms|classrooms|halls|seats)\b).*\b(?:\d[\d,]*)\s+(?:students|people|candidates|participants)\b")),
    ("ROOMS", re.compile(r"\b(?:optimi[sz]e|improve|better|rebalance)\b.*\b(?:rooms?|classrooms?|space)\b.*\b(?:utili[sz]ation|use|usage|allocation|rooms|classrooms)\b|"
                         r"\b(?:fix|solve|clear up|repair)\b.*\b(?:double bookings?|room (?:conflicts?|problems?|clashes))\b")),
)
# "Entwirf uns ein Wohnheim mit drei Etagen", when the model does not see that this is a wish
_BUILDING_ABROAD = re.compile(
    r"^(?=.*(?:\b(?:entwirf|entwerfen?|zeichne[nt]?|gestalte[nt]?|plane[nt]?|dessine[rz]?|con[çc]ois|concevez|concevoir|imagine[rz]?|dise[ñn]a[rd]?|dise[ñn]e[n]?|dibuja[r]?|proyecta[r]?|design|bana(?:o|iye|do|ye)|plan)\b|डिज़ाइन|डिजाइन|डिझाइन|बनाओ|बनाइए|बनाएं|बनवा|तयार कर|ડિઝાઇન|ડિઝાઈન|બનાવો|બનાવી|வடிவமை|ডিজাইন|নকশা))"
    r"(?=.*(?:\b(?:geb[äa]ude|\w*wohnheim|\w*bibliothek|\w*haus|schule|mensa|b[âa]timent|r[ée]sidence|biblioth[èe]que|[ée]cole|edificio|residencia|biblioteca|escuela|hostel|building|imarat)\b|इमारत|भवन|छात्रावास|हॉस्टल|होस्टल|वसतिगृह|पुस्तकालय|ઇમારત|મકાન|હોસ્ટેલ|છાત્રાલય|પુસ્તકાલય|கட்டிட|விடுதி|நூலக|ভবন|হোস্টেল|ছাত্রাবাস))"
    r"(?=.*(?:\b(?:etagen?|stockwerke?|stöckig\w*|geschosse?|r[äa]umen?|zimmern?|[ée]tages?|chambres|salles|plantas?|pisos?|aulas|habitaciones|rooms?|kamre|manzil|floors?)\b|मंज़िल|मंजिल|मजल|कमर|कमरे|खोल|માળ|રૂમ|ઓરડ|மாடி|அறை|তলা|ঘর|কক্ষ))", re.I)
# "मुझे कमरों के इस्तेमाल की रिपोर्ट चाहिए": a report about the rooms, and no word about trouble with them
_REPORT_ABROAD = re.compile(
    r"(?=.*(?:की\s+रिपोर्ट|रिपोर्ट\s+(?:चाहिए|दो|दीजिए|बनाओ|बनाइए|तैयार)|અહેવાલ|રિપોર્ટ|अहवाल|அறிக்கை|প্রতিবেদন|\b(?:ki\s+report|bericht|rapport|informe|reporte)\b))"
    r"(?=.*(?:चाहिए|दीजिए|दो|बना|तैयार|હવા|જોઈએ|આપો|બનાવ|हवा|द्या|तयार|வேண்டும்|தயார்|চাই|দরকার|তৈরি|\b(?:chahiye|banao|do|brauche|möchte|erstelle?n?|schreibe?n?|voudrais|veux|besoin|pr[ée]pare[rz]?|quiero|necesito|prepara|haz)\b))"
    r"(?=.*(?:कमर|उपयोग|इस्तेमाल|संस्थान|कैंपस|રૂમ|ઓરડ|ઉપયોગ|વપરાશ|કેમ્પસ|खोल|वापर|அறை|வளாக|কক্ষ|ব্যবহার|ক্যাম্পাস|\b(?:kamr\w+|campus|r[äa]um\w*|nutzung|hochschule|salles?|utilisation|aulas?|salas?|uso|universidad)\b))", re.I | re.S)
_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")


def read_period(text: str, today: date) -> Dict[str, str]:
    """'next month', 'in March', 'next week', '2027-03-01 to 2027-03-12'. Empty when no time is named. Never begins in the past."""
    days = re.findall(r"\b\d{4}-\d\d-\d\d\b", text)
    first = last = None
    if days:
        try:
            first, last = date.fromisoformat(days[0]), date.fromisoformat(days[-1])
        except ValueError:
            return {}
    elif re.search(r"\b(?:next|coming) week\b", text):
        first = today + timedelta(days=7 - today.weekday())
        last = first + timedelta(days=6)
    else:
        named = re.search(r"\b(?:in|for|of|during|this|next)\s+(" + "|".join(_MONTHS) + r")(?:\s+(20\d\d))?\b", text)
        month = None
        if re.search(r"\b(?:next|coming) month\b", text):
            month = (today.year + today.month // 12, today.month % 12 + 1)
        elif re.search(r"\bthis month\b", text):
            month = (today.year, today.month)
        elif named:
            number = _MONTHS.index(named.group(1)) + 1
            month = (int(named.group(2)) if named.group(2) else today.year + (number < today.month), number)
        if month:
            first, last = date(*month, 1), date(*month, monthrange(*month)[1])
    if first is None or last is None or last <= today:
        return {}
    return {"first_day": max(first, today + timedelta(days=1)).isoformat(), "last_day": last.isoformat()}


def recognised(text: str) -> str:
    """Which task a sentence asks for, by the rules. "" when none."""
    plain = reading.plain(text)
    if reading.is_refused(plain) or re.match(r"(?:who|what|when|where|why|how|which|is|are|was|did|does)\b", plain):
        return ""
    return next((name for name, wish in _WISHES if wish.search(plain)), "")


def times_in(text: str) -> List[str]:
    """The times of day in "de 8h00 à 9h30" or "10:00 bis 11 Uhr", in order."""
    return [f"{int(h):02d}:{m or '00'}" for h, m in re.findall(r"(?<![\d:.-])([01]?\d|2[0-3])(?::|\s?h(?![a-z])|\s?uhr\b\s?)([0-5]\d)?(?![\d-])", text, re.I)]


# Closed, too small, or given away twice: only then may the other classes be left out. A room that is too big is no such trouble.
_TROUBLE = re.compile(
    r"\b(?:fix|solve|clear up|repair|problems?|clash\w*|conflict\w*|double|twice|overcrowded|too small|closed|probleme?n?|konflikt\w*|doppelt\w*|überfüllt\w*|zu klein\w*|gesperrt\w*|problemas?|conflictos?|cerrad[ao]s?|(?:demasiado|muy) pequeñ[ao]s?"
    r"|problèmes?|conflits?|fermée?s?|trop petite?s?|chhot[aei]|takra\w*)\b|समस्या|टकरा|छोटे|छोटी|बंद|સમસ્યા|નાના|બંધ|લહાન|लहान|अडचण|சிக்கல்|சிறிய|সমস্যা|ছোট|বন্ধ", re.I)
_TOO_BIG = re.compile(r"\b(?:too (?:big|large)|oversized|half[- ]empty|wastes?|zu gro(?:ß|ss)\w*|(?:demasiado|muy) grandes?|trop grande?s?|bahut bad[ei])\b|बहुत बड़|મોટા|मोठ|பெரிய|বড়", re.I)


def read_args(name: str, text: str, now: datetime) -> Dict[str, Any]:
    """What the sentence says for this task. What it does not say is asked for."""
    plain = reading.plain(text)
    if name == "BUILDING":
        return {"text": text}
    if name in ("EXAMS", "ROOMS"):
        found: Dict[str, Any] = read_period(plain, now.date())
        counted = in_digits(plain)  # "two hours each"
        minutes = re.search(r"\b(\d{2,3})[- ]?min", counted)
        hours = re.search(r"\b(\d)(?:[- ]?hours?|h)\b", counted)
        if name == "EXAMS" and (minutes or hours):
            found["minutes"] = int(minutes.group(1)) if minutes else int(hours.group(1)) * 60  # type: ignore[union-attr]
        if name == "ROOMS":
            found["only_trouble"] = bool(re.search(r"\b(?:fix|solve|clear up|repair)\b", plain))
        return found
    if name == "SEATS":
        count = re.search(r"\b(\d[\d,]*)\s+(?:students|people|candidates|participants)\b", plain)
        rest = plain.replace(count.group(0), " ") if count else plain
        when, _ = reading.read_time(rest, now)
        found = {"students": int(count.group(1).replace(",", ""))} if count else {}
        if when:
            found["day"] = when.start.date().isoformat()
            if not when.whole_day and not when.now:
                found["start"] = when.start.strftime("%H:%M")
                if when.end:
                    found["end"] = when.end.strftime("%H:%M")
        return found
    return {}


def _n(count: int, one: str, many: str = "") -> str:
    return f"{count:,} {one if count == 1 else many or one + 's'}"

# Which part of OmniSpace a tool belongs to (backend/institution_parts.py). Tools for booking and counting rooms belong to none.
PARTS_USED = {"design.": "building_plans", "checker.building": "building_plans", "exams.": "exams", "checker.exams": "exams", "rooms.draft": "allocation", "rooms.solve": "allocation",
              "rooms.put": "allocation", "checker.rooms": "allocation", "attendance.": "attendance", "analysis.": "foresight", "knowledge.": "documents"}


class Supervisor:
    def __init__(self, store: OmniSpaceStore, *, design: Any, exams: Any, rooms: Any, scheduler: Any, trends: Any, ahead: Any, knowledge: Any, models: Any) -> None:
        self.store, self.design, self.exams, self.rooms, self.scheduler = store, design, exams, rooms, scheduler
        self.trends, self.ahead, self.knowledge, self.models = trends, ahead, knowledge, models
        self.tools: Dict[str, Tool] = {
            "design.draw": Tool("design", DRAFT, "Draw the building", "manage_rooms", self._draw),
            "checker.building": Tool("checker", CHECK, "Check rooms, doors, stairs and seats", "manage_rooms", self._check_building),
            "design.publish": Tool("design", CHANGE, "Put the building into the campus", "manage_rooms", self._publish_building),
            "knowledge.exam_rules": Tool("knowledge", READ, "Look for exam rules in your documents", "use_assistant", self._exam_rules),
            "exams.draft": Tool("exams", DRAFT, "List the exams", "manage_timetable", self._draft_exams),
            "exams.solve": Tool("exams", DRAFT, "Work out times, rooms and invigilators", "manage_timetable", self._solve_exams),
            "checker.exams": Tool("checker", CHECK, "Check every rule again", "manage_timetable", self._check_exams),
            "exams.publish": Tool("exams", CHANGE, "Publish the exams", "approve_plans", self._publish_exams),
            "rooms.draft": Tool("rooms", DRAFT, "Collect the classes", "manage_timetable", self._draft_rooms),
            "rooms.solve": Tool("rooms", DRAFT, "Work out the rooms", "manage_timetable", self._solve_rooms),
            "checker.rooms": Tool("checker", CHECK, "Check every rule again", "manage_timetable", self._check_rooms),
            "rooms.put": Tool("rooms", CHANGE, "Change the rooms in the timetable", "approve_plans", self._put_rooms),
            "rooms.seats": Tool("rooms", READ, "Find rooms with enough seats", "book_rooms", self._find_seats),
            "checker.seats": Tool("checker", CHECK, "Check seats and bookings again", "book_rooms", self._check_seats),
            "rooms.book": Tool("rooms", CHANGE, "Book these rooms", "book_rooms", self._book_seats),
            "rooms.figures": Tool("rooms", READ, "Count rooms, classes and repairs", "see_reports", self._room_figures),
            "exams.figures": Tool("exams", READ, "Count exams", "see_reports", self._exam_figures),
            "attendance.figures": Tool("attendance", READ, "Compare the attendance of departments", "see_reports", self._attendance_figures),
            "analysis.ahead": Tool("analysis", READ, "Look at the coming weeks", "see_reports", self._ahead_figures),
            "checker.report": Tool("checker", CHECK, "Count the main numbers again", "see_reports", self._check_report),
        }

    # ------------------------------------------------------------------
    # What people see
    # ------------------------------------------------------------------
    @staticmethod
    def _may(role: str) -> None:
        if role not in (*ADMINS, "FACILITY_MANAGER") and extra_rights.role_for("manage_timetable", role) != "FACILITY_MANAGER":
            raise PermissionDeniedError("Tasks are for the admin, facility managers and people who may change the timetable.")

    def _task(self, tenant_id: str, role: str, email: Optional[str], task_id: str) -> Dict[str, Any]:
        """Everybody sees their own tasks; the admin sees all, and whoever may approve sees what waits for a yes."""
        task = self.store.get_by_tenant(self.store.tasks, tenant_id, task_id)
        if not self._sees(task, role, email):
            raise PermissionDeniedError("This is somebody else's task.")
        return task

    def _sees(self, task: Dict[str, Any], role: str, email: Optional[str]) -> bool:
        return role in ADMINS or task["made_by"] == email or self._may_say_yes(task, role)

    def _may_say_yes(self, task: Dict[str, Any], role: str) -> bool:
        """Whether this person could do the step that waits themselves, on its own page."""
        step = self._next(task)
        if task["status"] != NEEDS_YES or step is None:
            return False
        right = self.tools[step["tool"]].right
        if extra_rights.current_rights().get(right) is False:
            return False
        return extra_rights.role_for(right, role) in ADMINS or right not in FOR_ADMINS

    def overview(self, tenant_id: str, role: str, email: Optional[str], agent: Any = None) -> Dict[str, Any]:
        self._may(role)
        self.store._assert_tenant(tenant_id)
        mine = [t for t in self.store.tasks.values() if t["tenant_id"] == tenant_id and self._sees(t, role, email)]
        return {
            "tasks": [self.shown(t, role, email) for t in sorted(mine, key=lambda t: t["made_at"], reverse=True)[:60]],
            "can_do": [{"id": k, "title": r.title} for k, r in RECIPES.items()], "waiting": self._waiting(tenant_id, role, agent),
            "limits": {"steps": MOST_STEPS, "seconds": MOST_SECONDS, "model_calls": MOST_MODEL_CALLS, "at_once": MOST_AT_ONCE},
        }

    def _waiting(self, tenant_id: str, role: str, agent: Any) -> List[Dict[str, Any]]:
        """Everything on other pages that waits for a decision, in one list."""
        found = []
        approver = self.rooms.may_approve(role) or extra_rights.current_rights().get("approve_plans") is True
        if approver:
            for plans, page, what in ((self.store.exam_plans, "tab-exams", "Exams"), (self.store.room_plans, "tab-allocation", "Rooms for classes")):
                found += [{"title": f"{what}: {p['name']}", "page": page, "since": p.get("asked_at")} for p in plans.values() if p["tenant_id"] == tenant_id and p["status"] == "WAITING"]
        if agent is not None and role in (*ADMINS, "FACILITY_MANAGER"):
            found += [{"title": f"Operations agent: {p['title']}", "page": "tab-agent", "since": p.get("found_at")} for p in agent._of(tenant_id) if p["status"] == "WAITING"]
        return found

    def shown(self, task: Dict[str, Any], role: str, email: Optional[str]) -> Dict[str, Any]:
        recipe = RECIPES.get(task["recipe"])
        steps = [{k: s.get(k) for k in ("tool", "status", "text", "notes", "seconds", "tries", "by")} | {
            "title": self.tools[s["tool"]].title, "role": ROLES[self.tools[s["tool"]].role], "kind": self.tools[s["tool"]].kind} for s in task["steps"]]
        return {
            **{k: task[k] for k in ("task_id", "text", "recipe", "status", "why", "read_by", "made_by", "made_at", "used", "asks", "args")},
            "title": recipe.title if recipe else "A task", "page": recipe.page if recipe else "", "steps": steps, "mine": task["made_by"] == email,
            "in_line": self._before(task) if task["status"] == QUEUED else 0, "report": self._report(task, role, email) if task["recipe"] == "REPORT" and task["status"] == DONE else None,
        }

    # ------------------------------------------------------------------
    # From a wish to a list of steps
    # ------------------------------------------------------------------
    def new(self, tenant_id: str, role: str, email: Optional[str], text: str, key: str, recipe: str = "", args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """`key`: made by the page. The same key again, after a lost answer say, is the same task and not a second one."""
        self._may(role)
        self.store._assert_tenant(tenant_id)
        text = scrub_personal_data(re.sub(r"[ \t]+", " ", text).strip())[0]
        again = next((t for t in self.store.tasks.values() if t["tenant_id"] == tenant_id and t["key"] == key and t["made_by"] == email), None)
        if again:
            return self.shown(again, role, email)
        if len(text) > MOST_TEXT:
            raise ValueError(f"Please use {MOST_TEXT} characters at most.")
        if recipe and recipe not in RECIPES:
            raise ValueError("This kind of task does not exist.")
        if not text and not recipe:
            raise ValueError("Say what should be done.")
        old = (utc_now() - KEPT).isoformat()
        for task_id in [t["task_id"] for t in self.store.tasks.values() if t["tenant_id"] == tenant_id and t["made_at"] < old and t["status"] not in OPEN]:
            del self.store.tasks[task_id]
        if sum(t["tenant_id"] == tenant_id and t["made_by"] == email and t["status"] in OPEN for t in self.store.tasks.values()) >= MOST_OPEN:
            raise ConflictError(f"You have {MOST_OPEN} open tasks. Finish or cancel one first.")
        org = self.store.organizations[tenant_id]
        now = utc_now().astimezone(campus_timezone(org))
        name, read_by, said, calls = recipe or recognised(text), "rules", dict(args or {}), 0
        if name:
            said = {**read_args(name, text, now), **said}
        else:
            name, said, read_by, calls = self._ask_model(org, text, now)
        task: Dict[str, Any] = {
            "task_id": f"task-{uuid.uuid4().hex[:10]}", "tenant_id": tenant_id, "key": key, "text": text, "recipe": name, "args": said, "read_by": read_by, "status": ASKING, "why": "",
            "asks": [], "steps": [], "state": {}, "used": {"seconds": 0.0, "model_calls": calls}, "made_by": email, "made_at": iso_now()}
        if not name:
            task.update(status=FAILED, why="I did not understand which task this is. I can do these: " + ", ".join(r.title.lower() for r in RECIPES.values()) + ".")
        else:
            self._complete(task)
        self.store.tasks[task["task_id"]] = task
        return self.shown(task, role, email)

    def _ask_model(self, org: Dict[str, Any], text: str, now: datetime) -> Tuple[str, Dict[str, Any], str, int]:
        """A wish in other words or another language. The model only fills in a form, and each entry is checked like one typed by hand."""
        calls = 0
        if FOR_A_MODEL.search(text):  # words for the model instead of a wish
            return "", {}, "rules", 0
        for service in self.models.order(org):
            for model in self.models.one(org, service, "tasks", TASK):
                if service != "local" and self.models.calls_left(org) <= 0:
                    break
                calls += 1
                if calls > 2:
                    return "", {}, "", calls - 1
                messages = [{"role": "system", "content": TASK.text.format(today=now.date().isoformat())}, {"role": "user", "content": text}]
                try:
                    said = model.chat(messages)["content"] if service == "local" else model.chat(messages, None, None, as_json=True)["content"]
                    if service == "local" and calls < 2 and not re.search(r"\{[\s\S]*\w[\s\S]*\}", said or ""):  # an empty answer, or words without the form: asked once more
                        calls += 1
                        said = model.chat([*messages, {"role": "assistant", "content": said or "{}"}, {"role": "user", "content": "Fill in the form for this wish, as JSON and nothing else."}])["content"]
                    found = json.loads(re.search(r"\{[\s\S]*\}", said or "").group(0))  # type: ignore[union-attr]
                    inside = [k for k in found if str(k).upper() in RECIPES]
                    if len(inside) == 1 and not found.get("task"):  # {"SEATS": {"students": 260, ...}}, as larger models write it
                        found = {"task": inside[0], **(found[inside[0]] if isinstance(found[inside[0]], dict) else {}), **{k: v for k, v in found.items() if k != inside[0]}}
                    name = str(found.get("task") or found.get("key_task") or "").upper()  # a larger model wrote "key_task"
                    if name not in RECIPES:
                        return ("BUILDING", {"text": text}, "rules", calls) if _BUILDING_ABROAD.search(text) and not text.rstrip().endswith("?") else ("", {}, model.name, calls)
                    if name == "ROOMS" and (_REPORT_ABROAD.search(text) or re.search(r"\breport\b", text, re.I) and not re.search(r"\d{4}-\d\d", text)) and not _TROUBLE.search(text) and not text.rstrip().endswith("?"):
                        name = "REPORT"  # it took a report about the rooms for a better use of them
                    numbers = {n.replace(",", "") for n in re.findall(r"\d[\d,]*", text)}
                    args = {k: v for k, v in found.items() if k in RECIPES[name].args.model_fields and v not in (None, "")}
                    if str(args.get("students", "")) not in numbers:
                        args.pop("students", None)  # it made that up
                    for key, day in zip(("first_day", "last_day"), sorted(set(days)) if len(set(days := re.findall(r"\b\d{4}-\d\d-\d\d\b", text))) == 2 else ()):
                        if key in RECIPES[name].args.model_fields:
                            args[key] = day  # as it was written, and not as it was copied
                    if name == "EXAMS" and not args.get("minutes"):
                        lengths = {n for n, unit in quantities(text) if unit == "minute" and n.isdigit()} | {str(int(float(n) * 60)) for n, unit in quantities(text) if unit == "hour"}
                        if len(lengths) == 1:
                            args["minutes"] = int(lengths.pop())  # the usual length may not take its place without a word
                    if name == "ROOMS" and args.get("only_trouble") and (not _TROUBLE.search(text) or _TOO_BIG.search(text)):
                        args["only_trouble"] = False  # the model says it nearly always, and then no class in a room that is much too big would be moved
                    at = times_in(text)
                    if name == "SEATS" and len(at) == 2 and at[0] < at[1]:  # "de 8h00 à 9h30", which the model left out
                        args = {**args, "start": at[0], "end": at[1]}
                    if name == "SEATS" and "students" not in args and "day" not in args:  # "How many seats does S102 have?" is no wish for seats
                        return "", {}, model.name, calls
                    return name, {**args, **({"text": text} if name == "BUILDING" else {})}, model.name, calls
                except (LocalModelError, ValueError, KeyError, TypeError, AttributeError):
                    continue
        return "", {}, "rules", calls

    def _complete(self, task: Dict[str, Any]) -> None:
        """Either everything is known and the steps are written down, or the task asks for what is missing."""
        recipe = RECIPES[task["recipe"]]
        try:
            args = recipe.args.model_validate(task["args"])
        except ValidationError as exc:
            wrong = {str(e["loc"][0]): e["type"] for e in exc.errors() if e["loc"]}
            task["args"] = {k: v for k, v in task["args"].items() if k not in wrong}
            kinds = {date: "date", time: "time", int: "number", str: "text"}
            task["asks"] = [{"name": name, "title": f.title or name, "type": kinds.get(f.annotation, "text"), "missing": wrong[name] == "missing"}  # type: ignore[arg-type]
                            for name, f in recipe.args.model_fields.items() if name in wrong]
            task["status"] = ASKING
            return
        task.update(args=args.model_dump(mode="json"), asks=[], status=QUEUED, steps=[{"tool": tool, "status": "OPEN", "tries": 0} for tool in recipe.tools[:MOST_STEPS]])

    def answer(self, tenant_id: str, role: str, email: Optional[str], task_id: str, args: Dict[str, Any]) -> Dict[str, Any]:
        """What the task asked for."""
        self._may(role)
        task = self._own(tenant_id, role, email, task_id)
        if task["status"] != ASKING:
            raise ConflictError("This task is not asking for anything.")
        wanted = {a["name"] for a in task["asks"]}
        task["args"] = {**task["args"], **{k: v for k, v in args.items() if k in wanted and v not in (None, "")}}
        self._complete(task)
        return self.shown(task, role, email)

    def _own(self, tenant_id: str, role: str, email: Optional[str], task_id: str) -> Dict[str, Any]:
        task = self._task(tenant_id, role, email, task_id)
        if task["made_by"] != email:
            raise PermissionDeniedError("Only the person who started this task can go on with it.")
        return task

    # ------------------------------------------------------------------
    # Doing it, one step at a time
    # ------------------------------------------------------------------
    @staticmethod
    def _next(task: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        return next((s for s in task["steps"] if s["status"] != DONE), None)

    @staticmethod
    def _busy(task: Dict[str, Any]) -> bool:
        step = Supervisor._next(task)
        return task["status"] == RUNNING and bool(step and step.get("token")) and utc_now() - parse_iso(step["taken_at"]) < STALE  # type: ignore[index]

    def _before(self, task: Dict[str, Any]) -> int:
        """How many others work now or came earlier, beyond those that may work at the same time."""
        others = [t for t in self.store.tasks.values() if t["tenant_id"] == task["tenant_id"] and t["task_id"] != task["task_id"]]
        return max(0, sum(map(self._busy, others)) - MOST_AT_ONCE + 1)

    def step(self, tenant_id: str, role: str, email: Optional[str], actor_tenant: str, task_id: str, token: str = "") -> Dict[str, Any]:
        """
        Without a token: take the next step, and get the token for it. With it: do the step. Taking it is saved first, so that other
        windows see it, the line is right, and it is known if the server stops in the middle.
        """
        self._may(role)
        task = self._own(tenant_id, role, email, task_id)
        step = self._next(task)
        if task["status"] not in (QUEUED, RUNNING) or step is None:
            return self.shown(task, role, email)
        if not token:
            if self._busy(task) or self._before(task):
                return self.shown(task, role, email)
            if step["tries"] >= TRIES:
                self._end(task, FAILED, f"This step was interrupted {TRIES} times: {self.tools[step['tool']].title}.")
                return self.shown(task, role, email)
            step.update(token=uuid.uuid4().hex, taken_at=iso_now(), tries=step["tries"] + 1, status=RUNNING)
            task["status"] = RUNNING
            return {**self.shown(task, role, email), "token": step["token"]}
        if token != step.get("token"):
            return self.shown(task, role, email)  # another window does it, or it is done already
        self._do(task, step, Doing(tenant_id, role, email, actor_tenant, RECIPES[task["recipe"]].args.model_validate(task["args"]), task["state"]))
        return self.shown(task, role, email)

    def _use(self, name: str, doing: Doing) -> Said:
        """A part of OmniSpace that is switched off is not reached through a task either. Something that was only to be looked up is left out."""
        part = next((p for start, p in PARTS_USED.items() if name.startswith(start)), "")
        why = why_off(self.store.organizations[doing.tenant_id], part) if part else ""
        if why and self.tools[name].kind != READ:
            raise PermissionDeniedError(why)
        return Said(f"Left out. {why}") if why else self.tools[name].do(doing)

    def _do(self, task: Dict[str, Any], step: Dict[str, Any], doing: Doing) -> None:
        tool, began = self.tools[step["tool"]], monotonic()
        before = self._model_calls(task["tenant_id"])
        try:
            said = self._use(step["tool"], doing._replace(role=extra_rights.role_for(tool.right, doing.role)))
        except (CannotPlan, CannotLookAhead, ConflictError, PermissionDeniedError, ValueError) as exc:  # said in plain words; trying again would not help
            step.update(status=FAILED, text=str(exc), notes=[], seconds=round(monotonic() - began, 1), token="")
            self._end(task, FAILED, str(exc))
            return
        task["state"].update(said.state)
        task["used"]["seconds"] = round(task["used"]["seconds"] + monotonic() - began, 1)
        task["used"]["model_calls"] += self._model_calls(task["tenant_id"]) - before
        step.update(status=DONE, text=said.text, notes=said.notes[:12], seconds=round(monotonic() - began, 1), by=doing.email, token="")
        coming = self._next(task)
        if coming is None:
            self._end(task, DONE, "")
        elif task["used"]["seconds"] > MOST_SECONDS or task["used"]["model_calls"] > MOST_MODEL_CALLS:
            self._end(task, FAILED, f"This task has used up what one task may use ({MOST_SECONDS:.0f} seconds of work, {MOST_MODEL_CALLS} calls to language models). What was made so far is kept as a draft.")
        else:
            task["status"] = NEEDS_YES if self.tools[coming["tool"]].kind == CHANGE else QUEUED

    def _model_calls(self, tenant_id: str) -> int:
        return sum(u["tenant_id"] == tenant_id for u in self.store.ai_usage_log)

    @staticmethod
    def _end(task: Dict[str, Any], status: str, why: str) -> None:
        task.update(status=status, why=why, ended_at=iso_now())

    def decide(self, tenant_id: str, role: str, email: Optional[str], actor_tenant: str, task_id: str, yes: bool) -> Dict[str, Any]:
        """The one step that changes the campus. Whoever says yes does it, with their own rights, and to what the check has seen."""
        self._may(role)
        task = self._task(tenant_id, role, email, task_id)
        step = self._next(task)
        if task["status"] != NEEDS_YES or step is None:
            raise ConflictError("This task is not waiting for a yes.")
        tool = self.tools[step["tool"]]
        acting = extra_rights.role_for(tool.right, role)
        if not yes:
            if task["made_by"] != email and not self._may_say_yes(task, role):
                raise PermissionDeniedError("Only who started this task, or somebody who may say yes to it, can say no.")
            step.update(status="DECLINED", by=email)
            self._end(task, DONE, "It was not put into effect. The draft is kept.")
            return self.shown(task, role, email)
        said = self._use(step["tool"], Doing(tenant_id, acting, email, actor_tenant, RECIPES[task["recipe"]].args.model_validate(task["args"]), task["state"]))  # refuses in plain words, and then all stays as it was
        step.update(status=DONE, text=said.text, notes=said.notes[:12], by=email, tries=1)
        task["state"].update(said.state)
        self._end(task, DONE, "")
        return self.shown(task, role, email)

    def cancel(self, tenant_id: str, role: str, email: Optional[str], task_id: str) -> Dict[str, Any]:
        """Also in the middle of a step: its result is then not saved, because the task has changed meanwhile."""
        self._may(role)
        task = self._task(tenant_id, role, email, task_id)
        if role not in ADMINS and task["made_by"] != email:
            raise PermissionDeniedError("Only the admin or the person who started this task can cancel it.")
        if task["status"] in OPEN:
            for s in task["steps"]:
                s["token"] = ""
            self._end(task, CANCELLED, "Cancelled. Drafts that were made are kept on their page.")
        return self.shown(task, role, email)

    def delete(self, tenant_id: str, role: str, email: Optional[str], task_id: str) -> Dict[str, Any]:
        self._may(role)
        task = self._own(tenant_id, role, email, task_id)
        if task["status"] in OPEN:
            raise ConflictError("Cancel the task first.")
        del self.store.tasks[task_id]
        return {"deleted": task_id}

    # ------------------------------------------------------------------
    # Tools: campus design
    # ------------------------------------------------------------------
    def _draw(self, d: Doing) -> Said:
        plan = self.design.new(d.tenant_id, d.role, d.actor_tenant, d.email, text=d.args.text)
        kept = self.store.building_plans[plan["plan_id"]]
        return Said(f"Drawn as '{kept['name']}'. Nothing is on the campus yet.", [n["text"] for n in kept["notes"]], {"plan_id": plan["plan_id"], "version": kept["version"]})

    def _layout(self, d: Doing) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        plan = self.store.get_by_tenant(self.store.building_plans, d.tenant_id, d.state["plan_id"])
        return plan, self.design._version(plan)["layout"]

    def _check_building(self, d: Doing) -> Said:
        plan, layout = self._layout(d)
        found = geometry.problems(layout)
        wrong = [p["text"] for p in found if p["wrong"]]
        if wrong:
            raise ConflictError(f"The drawing has mistakes: {' '.join(wrong[:3])} Open the plan and correct them there.")
        rooms = [p for p in layout["parts"] if p["seats"]]
        return Said(f"{_n(layout['floors'], 'floor')}, {_n(len(rooms), 'room')} with seats for {sum(p['seats'] for p in rooms):,} people. No part overlaps another, and every room can be reached.",
                    [p["text"] for p in found] + ["This is a first idea and not an architect's plan. Nobody has checked it against building or fire rules."], {"version": plan["version"]})

    def _publish_building(self, d: Doing) -> Said:
        done = self.design.publish(d.tenant_id, d.role, d.actor_tenant, d.email, d.state["plan_id"], d.state["version"])
        return Said(f"The building is on the campus, with {_n(done['created'], 'new room')}.", list(done["remarks"]), {"building_id": done["building_id"]})

    # ------------------------------------------------------------------
    # Tools: exams
    # ------------------------------------------------------------------
    def _exam_rules(self, d: Doing) -> Said:
        found = self.knowledge.search(d.tenant_id, d.role, "exam rules, days between exams, start times and duration of examinations", 3) if self.knowledge else []
        if not found:
            return Said("No document about exams was found, so the usual settings count.")
        return Said("Found in your documents. OmniSpace does not follow these texts by itself: compare them with the plan.", [f"{p.source}: “{p.text[:300]}”" for p in found])

    def _draft_exams(self, d: Doing) -> Said:
        courses: Dict[str, List[str]] = defaultdict(list)
        without: List[str] = []
        for g in self.store.student_groups.values():
            if g["tenant_id"] == d.tenant_id:
                for c in g.get("courses") or []:
                    (courses[c["course"]] if g.get("count") else without).append(g["name"])
        if not courses:
            raise ValueError("OmniSpace does not know who writes which exam. Enter groups with their courses and students under Attendance, or bring in a list of exams under Exams.")
        wanted = {"name": f"Exams from {d.args.first_day.isoformat()}", "first_day": d.args.first_day.isoformat(), "last_day": d.args.last_day.isoformat(),
                  "exams": [{"code": course, "groups": groups, "minutes": d.args.minutes} for course, groups in sorted(courses.items())]}
        plan = self.exams.save(d.tenant_id, d.role, wanted, d.email)
        notes = [f"One exam of {d.args.minutes} minutes for every course of a group. Courses without an exam can be taken out under Exams."]
        if without:
            notes.append(f"Left out, because nobody is on their list: {', '.join(sorted(set(without))[:8])}.")
        return Said(f"{_n(len(plan['exams']), 'exam')} for {_n(len({g for groups in courses.values() for g in groups}), 'group')}.", notes, {"plan_id": plan["plan_id"]})

    def _solve_exams(self, d: Doing) -> Said:
        result = self.exams.solve(d.tenant_id, d.role, d.state["plan_id"])["result"]
        days = {s["start_time"][:10] for s in result["sittings"]}
        return Said(f"A timetable for {_n(len(result['sittings']), 'exam')} on {_n(len(days), 'day')}.", list(result["notes"]), {"revision": result["revision"]})

    def _check_exams(self, d: Doing) -> Said:
        plan = self.exams._plan(d.tenant_id, d.state["plan_id"])
        wrong = self.exams._changed_since(d.tenant_id, plan)
        if wrong:
            raise ConflictError(f"The check found: {'; '.join(wrong[:4])}.")
        placed = {s["exam_id"]: sum(r["students"] for r in s["rooms"] if not r.get("own")) + sum(r["students"] for r in s["rooms"] if r.get("own")) for s in plan["result"]["sittings"]}
        short = [e["code"] for e in plan["exams"] if placed.get(e["exam_id"], 0) != e["students"]]
        if short:
            raise ConflictError(f"Not every student has a place: {', '.join(short[:5])}.")
        missing = plan["result"].get("invigilators_missing")
        return Said("No student writes two exams at once, no room is taken twice, and every student has a place.",
                    ["Some rooms have no invigilator yet. Look at them under Exams."] if missing else [], {"revision": plan["result"]["revision"]})

    def _publish_exams(self, d: Doing) -> Said:
        done = self.exams.publish(d.tenant_id, d.role, d.state["plan_id"], d.email, d.state["revision"])
        return Said(f"{_n(done['exams'], 'exam')} published, in {_n(done['bookings'], 'booking')}. They can be taken back under Exams.")

    # ------------------------------------------------------------------
    # Tools: rooms
    # ------------------------------------------------------------------
    def _draft_rooms(self, d: Doing) -> Said:
        plan = self.rooms.from_timetable(d.tenant_id, d.role, d.args.first_day.isoformat(), d.args.last_day.isoformat(), d.args.only_trouble, d.email)
        return Said(f"{_n(len(plan['classes']), 'class', 'classes')} from the timetable{', only those with a problem' if d.args.only_trouble else ''}.", state={"plan_id": plan["plan_id"]})

    def _solve_rooms(self, d: Doing) -> Said:
        result = self.rooms.solve(d.tenant_id, d.role, d.state["plan_id"])["result"]
        other = [c for c in result["classes"] if c["was"] and c["was"] != c["room"]]
        return Said(f"{_n(len(result['classes']), 'class has', 'classes have')} a room, {len(other)} of them another one than now.",
                    [f"{c['code']}, {c['when']}: from {c['was']} to {c['room']}" for c in other[:8]] + list(result["notes"]), {"revision": result["revision"]})

    def _check_rooms(self, d: Doing) -> Said:
        plan = self.rooms._plan(d.tenant_id, d.state["plan_id"])
        without = plan["result"]["without_room"]
        if without:
            raise ConflictError(f"{_n(len(without), 'class has', 'classes have')} no room: {', '.join(c['code'] for c in without[:5])}. Rooms for classes says why, and what would help.")
        wrong = self.rooms.problems(d.tenant_id, plan)
        if wrong:
            raise ConflictError(f"The check found: {'; '.join(wrong[:4])}.")
        if all(c["was"] == c["room"] for c in plan["result"]["classes"]):
            return Said("Every class keeps its room: nothing better was found with the weights of this plan.", state={"revision": plan["result"]["revision"]})
        return Said("Every class has enough seats and what it needs, and no room is taken twice.", state={"revision": plan["result"]["revision"]})

    def _put_rooms(self, d: Doing) -> Said:
        done = self.rooms.approve(d.tenant_id, d.role, d.state["plan_id"], d.email, d.state["revision"])
        return Said(f"{_n(done['moved'], 'class', 'classes')} moved to another room. This can be taken back under Rooms for classes.")

    def _window(self, d: Doing) -> Tuple[datetime, datetime]:
        zone = campus_timezone(self.store.organizations[d.tenant_id])
        start, end = datetime.combine(d.args.day, d.args.start, zone), datetime.combine(d.args.day, d.args.end, zone)
        if end <= start:
            raise ValueError("The end is before the beginning.")
        return start, end

    def _find_seats(self, d: Doing) -> Said:
        start, end = self._window(d)
        kinds = {s["space_id"]: takes_classes(s) for s in self.store.spaces.values() if s["tenant_id"] == d.tenant_id}
        free = sorted((r for r in self.scheduler.free_rooms(d.tenant_id, start.isoformat(), end.isoformat()) if kinds[r["space_id"]]), key=lambda r: -r["capacity"])
        seats = sum(r["capacity"] for r in free)
        if seats < d.args.students:
            raise ConflictError(f"At that time {_n(len(free), 'room is', 'rooms are')} free, with {seats:,} seats together. That is {d.args.students - seats:,} too few. Choose another time, or split the students over several times.")
        chosen, left = [], d.args.students
        for n, room in enumerate(free):  # the biggest first needs the fewest rooms; the last one is the smallest that is enough
            if left <= 0:
                break
            room = next((r for r in reversed(free[n:]) if r["capacity"] >= left), room)
            chosen.append({"space_id": room["space_id"], "code": room["code"], "seats": room["capacity"], "students": min(left, room["capacity"])})
            left -= room["capacity"]
        return Said(f"{_n(len(chosen), 'room')} for {d.args.students:,} students, {campus_when(start.isoformat(), end.isoformat(), self.store.organizations[d.tenant_id])}.",
                    [f"{c['code']}: {c['students']} students, {c['seats']} seats" for c in chosen[:40]], {"chosen": chosen})

    def _check_seats(self, d: Doing) -> Said:
        start, end = self._window(d)
        taken = self.store.classes_by_room(d.tenant_id, start, end)
        chosen = d.state["chosen"]
        rooms, closed = {s["space_id"]: s for s in self.store.spaces.values() if s["tenant_id"] == d.tenant_id}, self.store.closed_rooms(d.tenant_id)
        wrong = [f"{c['code']} is gone" for c in chosen if c["space_id"] not in rooms] + [f"{c['code']} is closed" for c in chosen if c["space_id"] in closed]
        wrong += [f"{c['code']} is taken" for c in chosen if c["space_id"] in taken]
        wrong += [f"{c['code']} is too small" for c in chosen if c["space_id"] in rooms and rooms[c["space_id"]]["capacity"] < c["students"]]
        if len({c["space_id"] for c in chosen}) != len(chosen) or sum(c["students"] for c in chosen) != d.args.students:
            wrong.append("the students do not add up")
        if wrong:
            raise ConflictError(f"The check found: {'; '.join(wrong[:4])}.")
        return Said(f"{_n(len(chosen), 'room is', 'rooms are')} free, and every student has a seat.", ["Usual seats, not the wider ones for an exam. For exams use Exams."])

    def _book_seats(self, d: Doing) -> Said:
        start, end = self._window(d)
        self._check_seats(d)
        for c in d.state["chosen"]:
            self.scheduler.book_with_preemption(d.tenant_id, d.role, "", c["students"], 50, preferred_space_id=c["space_id"], start_time=start.isoformat(), end_time=end.isoformat(),
                                                title=f"{d.args.students:,} students", created_by=d.email, move_others=False)
        return Said(f"{_n(len(d.state['chosen']), 'room')} booked. You can cancel each of them under Timetable and booking.")

    # ------------------------------------------------------------------
    # Tools: the report. Numbers only, and where they come from.
    # ------------------------------------------------------------------
    def _count(self, tenant_id: str) -> Dict[str, int]:
        rooms = [s for s in self.store.spaces.values() if s["tenant_id"] == tenant_id]
        return {"rooms": len(rooms), "seats": sum(int(s["capacity"]) for s in rooms if for_teaching(s)), "for_classes": sum(map(takes_classes, rooms)),
                "open_repairs": sum(w["tenant_id"] == tenant_id and w["status"] in OPEN_TICKET_STATES for w in self.store.work_orders.values())}

    def _room_figures(self, d: Doing) -> Said:
        found = self._count(d.tenant_id)
        month = (utc_now() - timedelta(days=30)).isoformat()
        solved = [w for w in self.store.work_orders.values() if w["tenant_id"] == d.tenant_id and (w.get("resolved_at") or "") >= month]
        rows = [["Rooms", f"{found['rooms']:,}"], ["Rooms for classes", f"{found['for_classes']:,}"], ["Seats in rooms for teaching", f"{found['seats']:,}"],
                ["Repairs open", f"{found['open_repairs']:,}"], ["Repairs finished in the last 30 days", f"{len(solved):,}"]]
        return Said(f"{_n(found['rooms'], 'room')}, {_n(found['open_repairs'], 'open repair')}.", state={"counted": found, "rooms": rows})

    def _exam_figures(self, d: Doing) -> Said:
        plans = [p for p in self.store.exam_plans.values() if p["tenant_id"] == d.tenant_id]
        published = [p for p in plans if p["status"] == "PUBLISHED"]
        rows = [["Exam plans published", str(len(published))], ["Exams in them", str(sum(len(p["exams"]) for p in published))], ["Plans in work", str(len(plans) - len(published))]]
        return Said(f"{_n(len(published), 'plan')} published.", state={"exams": rows})

    def _attendance_figures(self, d: Doing) -> Said:
        """Attendance is never copied into a task: the report asks for it when somebody opens it who may see it."""
        if extra_rights.is_visitor() or not self.trends.attendance.is_on(d.tenant_id)["students"]:
            return Said("Attendance is not in this report: it is switched off, or you may not see it.")
        extra_rights.role_for("see_attendance", d.role)
        return Said("Attendance is added when you open the report. It is not kept in it.", state={"attendance": True})

    def _ahead_figures(self, d: Doing) -> Said:
        rows, sentences = [], []
        for measure, unit in (("hours", "hours"), ("peak", "rooms"), ("empty", "%")):
            a = self.ahead.ahead(d.tenant_id, measure)
            if a["points"]:
                rows.append([a["title"], f"{a['points'][-1]['value']:g} {unit} last week"])
            if a["forecast"]["points"]:
                p = a["forecast"]["points"][0]
                rows.append(["– this week, forecast", f"{p['value']:.0f} {unit} ({p['low']:.0f} to {p['high']:.0f})"])
            if a["word"] and a["word"]["drifted"]:
                sentences.append(f"{a['title']}: the last forecasts were often wrong. Do not plan with this one.")
        return Said("The past weeks and a forecast." if rows else "There are no finished weeks with classes yet, so there is no forecast.", sentences, {"ahead": rows, "remarks": sentences})

    def _check_report(self, d: Doing) -> Said:
        if self._count(d.tenant_id) != d.state["counted"]:
            raise ConflictError("The data changed while the report was made. Start it again.")
        return Said("The numbers of rooms, seats and repairs were counted a second time and are the same.", state={"made_at": iso_now()})

    def _report(self, task: Dict[str, Any], role: str, email: Optional[str]) -> Dict[str, Any]:
        state, org = task["state"], self.store.organizations[task["tenant_id"]]
        sections = [{"title": title, "rows": state[key]} for title, key in (("Rooms and repairs", "rooms"), ("Use of rooms", "ahead"), ("Exams", "exams")) if state.get(key)]
        if state.get("attendance") and not extra_rights.is_visitor():
            try:
                found = self.trends.compare(task["tenant_id"], extra_rights.role_for("see_attendance", role), email, "department", "", "")
                rows = [["All classes", f"{found['percent']}%"]] if found["classes"] else []
                sections.append({"title": "Attendance", "rows": rows + [[r["name"], f"{r['percent']}% in {_n(r['classes'], 'class', 'classes')}"] for r in found["rows"]] or [["Classes with attendance", "0"]]})
            except PermissionDeniedError:
                pass
        return {"title": f"{org['name']}: report", "made_at": state.get("made_at"), "sections": sections, "remarks": state.get("remarks", [])}

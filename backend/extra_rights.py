"""
Rights that an institution's admin can add to a basic role, or take away from it, for one person or with an extra role
(People and permissions). Everything about them is in RIGHTS: what they are called, who has them anyway, and which requests they
are about. Nothing else in the program decides about them.

How it works: every request goes through deps._authorize() or deps._resolve_actor(). There `role_at()` looks whether the request is
about one of these rights. If it is forbidden for this person, the request is refused. If it is allowed although the basic role has
not got it, this one request is made with the smallest basic role that has it. The assistant does many things with one request, so
it asks `role_for()` itself before each of them.

Never touched by any of this: the admin of the institution (somebody must be able to undo it), the platform's own team, door
tablets and sensors. Keys, settings and backups are for the admin alone, whatever anybody is allowed. Who may make extra roles
("make_roles") can put into them only what they may do themselves: see backend/in_charge.py.
"""

from __future__ import annotations

from contextvars import ContextVar
from typing import Any, Dict, List, Mapping, NamedTuple, Optional, Tuple

from backend.core import PermissionDeniedError

MEMBER, TEACHER, MANAGER, ADMIN = "STANDARD_USER", "INSTRUCTOR", "FACILITY_MANAGER", "CENTRAL_ADMIN"
CLASS_REPRESENTATIVE = "CLASS_REPRESENTATIVE"  # a student who takes attendance for their own group, see backend/attendance.py
BASIC_ROLES = (MEMBER, TEACHER, MANAGER)
ROLE_NAMES = {MEMBER: "student or member", TEACHER: "teacher", MANAGER: "facility manager"}


class Right(NamedTuple):
    key: str
    category: str
    label: str
    description: str
    basic: Dict[str, str]  # which basic roles have it anyway: "YES", or "PART" with what the description says
    acts_as: Dict[str, str]  # with which role a request is made for somebody who got it on top
    routes: Tuple[str, ...]


def _raised(*roles: str, to: str) -> Dict[str, str]:
    return dict.fromkeys(roles, to)


ORG, SLA, GATE = "/api/v1/governance/org/{target_tenant_id}", "/api/v1/sla/{target_tenant_id}", "/api/v1/gatepasses/{target_tenant_id}"
CAMPUS, SPATIAL, ATT = "/api/v1/campus/{target_tenant_id}", "/api/v1/spatial/{target_tenant_id}", "/api/v1/attendance/{target_tenant_id}"
WORK, EXAMS = "/api/v1/org-workspace/{target_tenant_id}", "/api/v1/exams/{target_tenant_id}"
YEAR = "/api/v1/year/{target_tenant_id}"
DESIGNS = "/api/v1/building-plans/{target_tenant_id}"
ARCHITECT = "/api/v1/architect/{target_tenant_id}"
INSIDE = "/api/v1/interiors/{target_tenant_id}"
ROOMS = "/api/v1/room-plans/{target_tenant_id}"
KNOWS = "/api/v1/knowledge/{target_tenant_id}"

RIGHTS: Tuple[Right, ...] = (
    Right(
        "book_rooms", "Rooms and timetable", "Book rooms", "Book a free room, and ask a colleague for theirs.",
        {TEACHER: "YES", MANAGER: "YES"}, _raised(MEMBER, to=TEACHER),
        ("POST /api/v1/scheduler/book", "POST /api/v1/scheduler/ask-for-room")),
    Right(
        "move_classes", "Rooms and timetable", "Give an exam a room that is taken", "The class that is in the room moves to another one. For exams and board meetings.",
        {}, _raised(MEMBER, TEACHER, MANAGER, to=ADMIN),
        ("POST /api/v1/scheduler/book", "POST /api/v1/scheduler/ask-for-room")),
    Right(
        "manage_timetable", "Rooms and timetable", "Change the timetable", "Read in a timetable, cancel classes of others, look after the year calendar and the days without classes, plan exams, give out rooms. Teachers can read in a calendar file anyway.",
        {TEACHER: "PART", MANAGER: "YES"}, _raised(MEMBER, TEACHER, to=MANAGER),
        ("POST /api/v1/etl/sanitize-csv", "POST /api/v1/connectors/calendar/ics-import", "POST /api/v1/scheduler/days-off",
         "DELETE /api/v1/scheduler/days-off/{day_id}", "PUT /api/v1/scheduler/day-plan", "GET /api/v1/scheduler/teachers", "POST /api/v1/scheduler/teachers",
         "PUT /api/v1/scheduler/subjects/colour",
         "DELETE /api/v1/scheduler/events/{event_id}",
         f"PUT {YEAR}", f"POST {YEAR}/entries", f"PUT {YEAR}/entries/{{day_id}}", f"DELETE {YEAR}/entries/{{day_id}}", f"POST {YEAR}/take",
         f"GET {EXAMS}", f"GET {EXAMS}/plans/{{plan_id}}/plan.csv", f"POST {EXAMS}/read-file", f"POST {EXAMS}/plans", f"PUT {EXAMS}/plans/{{plan_id}}",
         f"DELETE {EXAMS}/plans/{{plan_id}}", f"POST {EXAMS}/plans/{{plan_id}}/solve", f"POST {EXAMS}/plans/{{plan_id}}/copy", f"POST {EXAMS}/plans/{{plan_id}}/ask-approval", f"POST {EXAMS}/plans/{{plan_id}}/send-back",
         f"GET {ROOMS}", f"POST {ROOMS}/read-file", f"POST {ROOMS}/from-timetable", f"POST {ROOMS}/plans", f"PUT {ROOMS}/plans/{{plan_id}}", f"DELETE {ROOMS}/plans/{{plan_id}}",
         f"POST {ROOMS}/plans/{{plan_id}}/solve", f"GET {ROOMS}/plans/{{plan_id}}/classes/{{class_id}}/rooms", f"POST {ROOMS}/plans/{{plan_id}}/classes/{{class_id}}/room",
         f"POST {ROOMS}/plans/{{plan_id}}/ask-approval", f"POST {ROOMS}/plans/{{plan_id}}/send-back")),
    Right(
        "approve_plans", "Rooms and timetable", "Approve plans", "Say yes or no to a plan for exams or for the rooms of many classes, and take it back again.",
        {}, _raised(MEMBER, TEACHER, MANAGER, to=ADMIN),
        (f"GET {ROOMS}", f"GET {ROOMS}/plans/{{plan_id}}/classes/{{class_id}}/rooms", f"POST {ROOMS}/plans/{{plan_id}}/approve", f"POST {ROOMS}/plans/{{plan_id}}/send-back",
         f"POST {ROOMS}/plans/{{plan_id}}/withdraw", f"GET {EXAMS}", f"GET {EXAMS}/plans/{{plan_id}}/plan.csv", f"POST {EXAMS}/plans/{{plan_id}}/publish",
         f"POST {EXAMS}/plans/{{plan_id}}/send-back", f"POST {EXAMS}/plans/{{plan_id}}/withdraw")),
    Right(
        "report_faults", "Buildings and repairs", "Report a fault", "Say that something in a room is broken.",
        {MEMBER: "YES", TEACHER: "YES", MANAGER: "YES"}, {},
        ("POST /api/v1/work-orders/report",)),
    Right(
        "manage_repairs", "Buildings and repairs", "Look after repairs", "Take on and finish repairs, close a room for one, look after equipment and shifts.",
        {MANAGER: "YES"}, _raised(MEMBER, TEACHER, to=MANAGER),
        ("POST /api/v1/work-orders", "POST /api/v1/work-orders/{ticket_id}/resolve", "POST /api/v1/assets", "POST /api/v1/assets/{asset_id}/serviced",
         "DELETE /api/v1/assets/{asset_id}", "POST /api/v1/assets/runtime-tick", f"POST {SLA}/work-orders", f"POST {SLA}/work-orders/{{ticket_id}}/acknowledge",
         f"POST {SLA}/watchdog", f"GET {SLA}/roster", f"POST {SLA}/roster", f"DELETE {SLA}/roster/{{shift_id}}", f"PUT {SLA}/policy")),
    Right(
        "manage_rooms", "Buildings and repairs", "Change buildings and rooms", "Add, change and remove buildings and rooms, and choose what happens to empty ones. Facility managers can do a part of it anyway.",
        {MANAGER: "PART"}, _raised(MEMBER, TEACHER, MANAGER, to=ADMIN),
        ("PATCH /api/v1/buildings/{building_id}/mode", "PUT /api/v1/buildings/empty-rooms", "PUT /api/v1/buildings/{building_id}/walking-times",
         "POST /api/v1/hierarchy/zones/{zone_id}/status", "POST /api/v1/hierarchy/buildings/{building_id}/status", "POST /api/v1/grid-builder/spaces", f"POST {CAMPUS}/disciplines", f"POST {CAMPUS}/coes",
         f"POST {CAMPUS}/areas", f"POST {CAMPUS}/buildings", f"PATCH {CAMPUS}/buildings/{{building_id}}", f"DELETE {CAMPUS}/buildings/{{building_id}}",
         f"POST {SPATIAL}/units", f"PATCH {SPATIAL}/units/{{space_id}}", f"DELETE {SPATIAL}/units/{{space_id}}", f"POST {SPATIAL}/generate-from-prompt",
         f"POST {SPATIAL}/extract-blueprint", f"POST {SPATIAL}/publish",
         f"GET {DESIGNS}", f"POST {DESIGNS}", f"GET {DESIGNS}/{{plan_id}}", f"GET {DESIGNS}/{{plan_id}}/plan.{{kind}}", f"POST {DESIGNS}/drawing", f"GET {DESIGNS}/{{plan_id}}/drawing.jpg", f"DELETE {DESIGNS}/{{plan_id}}",
         *(f"POST {DESIGNS}/{{plan_id}}/{what}" for what in ("change", "go", "again", "names", "publish")),
         f"GET {ARCHITECT}", f"POST {ARCHITECT}", f"GET {ARCHITECT}/{{project_id}}", f"DELETE {ARCHITECT}/{{project_id}}", f"GET {ARCHITECT}/{{project_id}}/sheets/{{sheet_id}}", f"GET {ARCHITECT}/{{project_id}}/files/{{file_id}}",
         f"PUT {ARCHITECT}/{{project_id}}/files/{{file_id}}/pieces/{{number}}", *(f"POST {ARCHITECT}/{{project_id}}/{what}" for what in ("drawings", "change", "files", "files/{file_id}/done")))),
    Right(
        "decorate_buildings", "Buildings and repairs", "Change how buildings look in 3D", "Put the logo, pictures, videos, texts and furniture into a building in 3D, and set what happens when people use them.",
        {}, _raised(MEMBER, TEACHER, MANAGER, to=ADMIN),
        (f"GET {INSIDE}/lists", f"PUT {INSIDE}/buildings/{{building_id}}", f"GET {INSIDE}/buildings/{{building_id}}/earlier", f"POST {INSIDE}/buildings/{{building_id}}/wish",
         f"GET {INSIDE}/files", f"POST {INSIDE}/files", f"DELETE {INSIDE}/files/{{file_id}}")),
    Right(
        "ask_visitors", "Visitors", "Ask for visitor passes", "Ask for a pass for a guest.",
        {TEACHER: "YES", MANAGER: "YES"}, _raised(MEMBER, to=TEACHER),
        (f"POST {GATE}", f"GET {GATE}")),
    Right(
        "manage_visitors", "Visitors", "Decide about visitors", "Approve and take back passes, check visitors in and out at the gate.",
        {MANAGER: "YES"}, _raised(MEMBER, TEACHER, to=MANAGER),
        (f"GET {GATE}", f"POST {GATE}/{{pass_id}}/approve", f"POST {GATE}/{{pass_id}}/revoke", f"POST {GATE}/scan", f"GET {GATE}/{{pass_id}}/qr.png",
         f"POST {GATE}/telemetry")),
    Right(
        "take_attendance", "Attendance", "Take attendance", "Teachers can do it for their own classes anyway, and with this for every class. A student can do it with this for their own "
        "group, on the same day, as long as the teacher has not. They see the names in their group then.",
        {TEACHER: "PART"}, {MEMBER: CLASS_REPRESENTATIVE, TEACHER: ADMIN, MANAGER: ADMIN},
        (f"GET {ATT}/today", f"GET {ATT}/classes/{{event_id}}", f"PUT {ATT}/classes/{{event_id}}", f"GET {ATT}/classes/{{event_id}}/code", f"PUT {ATT}/classes/{{event_id}}/code",
         f"GET {ATT}/requests", f"POST {ATT}/requests/{{request_id}}")),
    Right(
        "see_attendance", "Attendance", "See the attendance of all groups", "The percentages and the register of every group. Teachers see their own groups anyway.",
        {TEACHER: "PART"}, _raised(MEMBER, TEACHER, MANAGER, to=ADMIN),
        (f"GET {ATT}/reports", f"GET {ATT}/groups/{{group_id}}/report", f"GET {ATT}/groups/{{group_id}}/insights", f"GET {ATT}/groups/{{group_id}}/report.csv", f"GET {ATT}/groups/{{group_id}}/register.csv",
         f"GET {ATT}/compare", f"GET {ATT}/compare.csv", f"GET {ATT}/over-time", f"GET {ATT}/over-time.csv")),
    Right(
        "student_lists", "Attendance", "Look after the lists of students", "Make groups, bring in lists of students and correct them.",
        {}, _raised(MEMBER, TEACHER, MANAGER, to=ADMIN),
        (f"GET {ATT}/groups", f"POST {ATT}/groups", f"PUT {ATT}/groups/{{group_id}}", f"DELETE {ATT}/groups/{{group_id}}", f"POST {ATT}/students",
         f"GET {ATT}/groups/{{group_id}}/students", f"POST {ATT}/groups/{{group_id}}/student")),
    Right(
        "manage_people", "People", "Invite and remove people", "Only students, members and teachers, and nobody who may do more than they. Who invites somebody is in charge of them.",
        {}, _raised(MEMBER, TEACHER, MANAGER, to=ADMIN),
        (f"GET {ORG}/workspace", f"POST {ORG}/members", f"PATCH {ORG}/members/{{member_id}}", f"DELETE {ORG}/members/{{member_id}}")),
    Right(
        "make_roles", "People", "Make roles for their people", "Make extra roles and give them to the people in their charge. A role can hold only what they may do themselves.",
        {}, _raised(MEMBER, TEACHER, MANAGER, to=ADMIN),
        (f"GET {ORG}/custom-roles", f"POST {ORG}/custom-roles", f"PATCH {ORG}/custom-roles/{{role_id}}", f"DELETE {ORG}/custom-roles/{{role_id}}", f"POST {ORG}/custom-roles/{{role_id}}/duplicate",
         f"PATCH {ORG}/custom-roles/{{role_id}}/status", f"PUT {ORG}/custom-roles/{{role_id}}/people", f"GET {ORG}/custom-roles/{{role_id}}/preview", f"PUT {ORG}/members/{{member_id}}/custom-roles", f"GET {ORG}/members/{{member_id}}/permission-evaluation")),
    Right(
        "see_reports", "Reports and more", "See reports and older records", "The report on empty rooms, advice about unused rooms, how many rooms will be needed, and older bookings, repairs and visitors.",
        {MANAGER: "YES"}, _raised(MEMBER, TEACHER, to=MANAGER),
        ("GET /api/v1/foresight/{target_tenant_id}", "POST /api/v1/foresight/{target_tenant_id}/what-if", "GET /api/v1/pilot/audit-report", "POST /api/v1/pilot/spot-check", "POST /api/v1/telemetry/evaluate-ghosts", "GET /api/v1/analytics/right-sizing", "POST /api/v1/analytics/space-hoarding",
         "GET /api/v1/records/{target_tenant_id}/older", "GET /api/v1/records/{target_tenant_id}/older.csv", "GET /api/v1/records/{target_tenant_id}/keep")),
    Right(
        "add_material", "Reports and more", "Add tasks and reading materials", "What everybody finds under Our institution, and the documents that the assistant answers from.",
        {TEACHER: "YES", MANAGER: "YES"}, _raised(MEMBER, to=TEACHER),
        (f"POST {WORK}/materials", f"POST {WORK}/tasks", f"PATCH {WORK}/tasks/{{task_id}}", f"POST {KNOWS}", f"DELETE {KNOWS}/{{doc_id}}")),
    Right(
        "use_assistant", "Reports and more", "Use the assistant", "Ask questions and give instructions by typing or speaking.",
        {MEMBER: "YES", TEACHER: "YES", MANAGER: "YES"}, {},
        ("POST /api/v1/copilot/chat", "POST /api/v1/voice/{target_tenant_id}/command", "POST /api/v1/voice/{target_tenant_id}/transcribe",
         "POST /api/v1/voice/{target_tenant_id}/speak")),
)
BY_KEY: Dict[str, Right] = {r.key: r for r in RIGHTS}
AT_ROUTE: Dict[str, List[Right]] = {}  # the one that allows more first: "give an exam a room that is taken" before "book rooms"
for _right in reversed(RIGHTS):
    for _route in _right.routes:
        AT_ROUTE.setdefault(_route, []).append(_right)

# Requests that do several things: they ask role_for() for each of them.
ASKS_ITSELF = {"GET /api/v1/state", "POST /api/v1/telemetry/qr-action", "POST /api/v1/connectors/qr-scan", "POST /api/v1/kiosk/{target_tenant_id}/{space_id}/voice",
               "PUT /api/v1/agent/{target_tenant_id}/settings", "POST /api/v1/agent/{target_tenant_id}/proposals/{proposal_id}/{decision}",
               *(f"{method} /api/v1/tasks/{{target_tenant_id}}{rest}" for method, rest in (
                   ("GET", ""), ("POST", ""), ("POST", "/{task_id}/answer"), ("POST", "/{task_id}/step"), ("POST", "/{task_id}/{decision}"), ("DELETE", "/{task_id}")))}
# What people booked themselves they can always cancel, and everybody sees the exams that are published
NEVER_REFUSED = {"DELETE /api/v1/scheduler/events/{event_id}", f"GET {EXAMS}"}

# Until 27 December 2026 there were fourteen other names on this list, and none of them did anything. What an admin had forbidden
# with them stays forbidden. What they had allowed is not taken over: nobody should get a right that they never had.
OLD_NAMES = {
    "add_new_info": "add_material", "approve_reject_requests": "manage_visitors", "manage_assigned_tasks": "add_material",
    "manage_assigned_classes_depts": "manage_timetable", "view_attendance_records": "see_attendance", "manage_attendance": "take_attendance",
    "manage_exam_activities": "move_classes", "access_reports_analytics": "see_reports", "invite_manage_members": "manage_people",
    "view_specific_info": "", "edit_existing_info": "", "delete_info": "", "view_exam_records": "", "communicate_selected_members": "",
}


def current(settings: Mapping[str, Any]) -> Dict[str, str]:
    """ALLOW and DENY as they were saved, by the names of today."""
    now = {key: value for key, value in settings.items() if key in BY_KEY and value in ("ALLOW", "DENY")}
    for old, value in settings.items():
        if value == "DENY" and OLD_NAMES.get(old):
            now.setdefault(OLD_NAMES[old], "DENY")
    return now


def current_keys(keys: List[str]) -> List[str]:
    """The same for a list of forbidden rights."""
    return list(current(dict.fromkeys(keys, "DENY")))


# ---- one request -----------------------------------------------------------------------
class Asking(NamedTuple):
    rights: Mapping[str, bool] = {}  # only what differs from the basic role
    raised: bool = False  # this request is made with more than the basic role
    email: str = ""


_asking: ContextVar[Asking] = ContextVar("extra_rights", default=Asking())  # noqa: B039 (never changed, only replaced)


# Somebody of the platform's team, whom the institution's admin has let in for a while. They act with the role of the admin.
_visitor: ContextVar[bool] = ContextVar("visitor", default=False)


def note_visitor(is_one: bool) -> None:
    _visitor.set(is_one)


def is_visitor() -> bool:
    return _visitor.get()


def refusal(right: Right) -> PermissionDeniedError:
    return PermissionDeniedError(f"The admin of your institution has switched this off for you: {right.label}.")


def role_at(route: str, role: str, rights: Mapping[str, bool], email: str = "") -> str:
    """The role this request is made with. Remembers it for role_for() and is_raised()."""
    _asking.set(Asking(rights, False, email))
    about = AT_ROUTE.get(route, []) if rights else []
    less = role
    for right in about:
        said = rights.get(right.key)
        if said and right.basic.get(role) != "YES":
            acting = right.acts_as.get(role, role)
            _asking.set(Asking(rights, acting != role, email))
            return acting
        if said is not False and role in right.basic:
            return less
        if role in right.basic:
            less = TEACHER  # without this one a facility manager can do what a teacher can: ask for a pass, cancel their own booking
    refused = [r for r in about if rights.get(r.key) is False]
    if refused and route not in NEVER_REFUSED:
        raise refusal(refused[-1])
    return less


def role_for(key: str, role: str) -> str:
    """The role for one of the things that can be done with this request, for the assistant and for the scanner."""
    right, allowed = BY_KEY[key], _asking.get().rights.get(key)
    if allowed is False:
        raise refusal(right)
    return right.acts_as.get(role, role) if allowed and right.basic.get(role) != "YES" else role


def current_rights() -> Dict[str, bool]:
    return dict(_asking.get().rights)


def is_raised() -> bool:
    """Somebody helps the admin who is not an admin: they get less to see and may change less."""
    return _asking.get().raised


def helper() -> Optional[str]:
    """The address of somebody who does a part of the admin's work with this request, None for the admin. What they may hand on is limited."""
    asking = _asking.get()
    return asking.email if asking.raised else None

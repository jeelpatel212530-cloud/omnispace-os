"""The year calendar of an institution, and the animations for festivals, seasons and events. The rules are in backend/year.py and backend/festive.py."""

from __future__ import annotations

from typing import Annotated, Any, Dict, List, Optional, Union

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from pydantic import Field

from backend.core import ROLE_PERMISSIONS
from backend.deps import ORG_ADMIN_ROLES, _authorize, _authorize_kiosk, _handle_err, festive, require_access, year
from backend.layout import PLATFORM
from backend.routers.body import Body
from backend.routers.health import _require_platform_session

router = APIRouter(tags=["calendar and animations"], dependencies=[Depends(require_access)])
YEAR, SHOW = "/api/v1/year/{target_tenant_id}", "/api/v1/animations/{target_tenant_id}"
SITE = "/api/v1/site-animations"  # the sign-in page, for the platform owner


class PatternReq(Body):
    year_begins: int = 1
    rest_days: List[int] = Field(default_factory=list, max_length=7)
    rest_some: Dict[str, List[int]] = Field(default_factory=dict, max_length=7)


class EntryReq(Body):
    kind: str = Field(default="event", max_length=20)
    name: str = Field(max_length=200)
    first_day: str = Field(max_length=20)
    last_day: str = Field(default="", max_length=20)
    start: str = Field(default="", max_length=5)
    end: str = Field(default="", max_length=5)
    place: str = Field(default="", max_length=300)


class TakeItem(Body):
    key: str = Field(max_length=40)
    year: int
    kind: str = Field(max_length=20)
    animate: bool = False


class TakeReq(Body):
    items: List[TakeItem] = Field(max_length=60)


class RunReq(Body):
    scene: str = Field(default="", max_length=20)
    own: str = Field(default="", max_length=20)
    entry: str = Field(default="", max_length=20)
    before: int = 0
    after: int = 0
    first_day: str = Field(default="", max_length=20)
    last_day: str = Field(default="", max_length=20)
    yearly: bool = False
    words: str = Field(default="", max_length=300)
    colours: List[str] = Field(default_factory=list, max_length=6)
    strip: bool = False
    behind: bool = False
    doors: bool = False
    opening: bool = True  # over the whole page for a few seconds, once a day on each device
    nights: str = Field(default="", max_length=10)
    on: bool = True


class SwitchReq(Body):
    on: bool


class OwnReq(Body):
    name: str = Field(max_length=200)
    sky: List[str] = Field(default_factory=list, max_length=2)
    colours: List[str] = Field(default_factory=list, max_length=6)
    shapes: List[str] = Field(default_factory=list, max_length=6)
    pictures: List[Union[int, Annotated[str, Field(max_length=60_000)]]] = Field(default_factory=list, max_length=4)  # a number: the picture that was there before
    edge: str = Field(default="none", max_length=20)
    move: str = Field(default="fall", max_length=20)
    amount: str = Field(default="some", max_length=20)
    size: str = Field(default="middle", max_length=20)


# ---- the year -------------------------------------------------------------------------------------------------------------------
@router.get(YEAR)
def get_year(target_tenant_id: str, request: Request, year_of: int = Query(0, alias="year")) -> Dict[str, Any]:
    """The year calendar: days without classes, extra working days, weekly days off and events."""
    try:
        _, role = _authorize(request, target_tenant_id)
        return year.shown(target_tenant_id, year_of, bool(ROLE_PERMISSIONS.get(role, {}).get("manage_hierarchy")))
    except Exception as exc:
        _handle_err(exc)


@router.put(YEAR)
def set_pattern(target_tenant_id: str, req: PatternReq, request: Request) -> Dict[str, Any]:
    """In which month the year begins, and the days of the week without classes."""
    try:
        _, role = _authorize(request, target_tenant_id)
        return year.pattern(target_tenant_id, role, req.year_begins, req.rest_days, req.rest_some)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{YEAR}/entries")
def add_entry(target_tenant_id: str, req: EntryReq, request: Request) -> Dict[str, Any]:
    """A holiday, a vacation, an extra working day or an event."""
    try:
        _, role = _authorize(request, target_tenant_id)
        return year.add(target_tenant_id, role, req.model_dump())
    except Exception as exc:
        _handle_err(exc)


@router.put(f"{YEAR}/entries/{{day_id}}")
def change_entry(target_tenant_id: str, day_id: str, req: EntryReq, request: Request) -> Dict[str, Any]:
    try:
        _, role = _authorize(request, target_tenant_id)
        return year.change(target_tenant_id, role, day_id, req.model_dump())
    except Exception as exc:
        _handle_err(exc)


@router.delete(f"{YEAR}/entries/{{day_id}}")
def remove_entry(target_tenant_id: str, day_id: str, request: Request) -> Dict[str, Any]:
    try:
        _, role = _authorize(request, target_tenant_id)
        return year.remove(target_tenant_id, role, day_id)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{YEAR}/take")
def take_days(target_tenant_id: str, req: TakeReq, request: Request) -> Dict[str, Any]:
    """Festivals and holidays from the list with checked dates, many at once."""
    try:
        _, role = _authorize(request, target_tenant_id)
        return year.take(target_tenant_id, role, [i.model_dump() for i in req.items], role in ORG_ADMIN_ROLES)
    except Exception as exc:
        _handle_err(exc)


# ---- animations -------------------------------------------------------------------------------------------------------------------
@router.get(SHOW)
def get_shown(target_tenant_id: str, request: Request) -> Dict[str, Any]:
    """What is on now and in the next days. Each device draws it itself."""
    try:
        _authorize(request, target_tenant_id)
        return festive.shown(target_tenant_id)
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/kiosk/{target_tenant_id}/{space_id}/animations")
def get_shown_at_door(target_tenant_id: str, space_id: str, request: Request) -> Dict[str, Any]:
    """The same for the tablet at a door, with what an own animation needs."""
    try:
        _authorize_kiosk(request, target_tenant_id, space_id)
        found = festive.shown(target_tenant_id, doors=True)
        return {**found, "own": {r["own"]: festive.own(target_tenant_id, r["own"]) for r in found["runs"] if r["own"]}}
    except Exception as exc:
        _handle_err(exc)


def _who(request: Request, tenant_id: Optional[str]) -> str:
    """Whose animations somebody is about to change, if they may: the admin those of the institution, the platform owner those of the sign-in page."""
    if tenant_id is None:
        _require_platform_session(request, owner=True)
        return PLATFORM
    _authorize(request, tenant_id, ORG_ADMIN_ROLES)
    return tenant_id


def _addresses(base: str) -> None:
    """The same addresses for an institution and for the sign-in page."""
    named = "{target_tenant_id}" in base

    def whose(request: Request) -> str:
        return _who(request, str(request.path_params["target_tenant_id"]) if named else None)

    def everything(request: Request) -> Dict[str, Any]:
        """For whoever decides: all animations with their days, the own ones, and ideas for the coming year with the source of each date."""
        try:
            return festive.everything(whose(request))
        except Exception as exc:
            _handle_err(exc)

    def add_run(req: RunReq, request: Request) -> Dict[str, Any]:
        """An animation for some days, or one that follows an entry of the year calendar."""
        try:
            return festive.save(whose(request), req.model_dump())
        except Exception as exc:
            _handle_err(exc)

    def change_run(run_id: str, req: RunReq, request: Request) -> Dict[str, Any]:
        try:
            return festive.save(whose(request), req.model_dump(), run_id)
        except Exception as exc:
            _handle_err(exc)

    def switch_run(run_id: str, req: SwitchReq, request: Request) -> Dict[str, Any]:
        """Off and on again, without losing what was chosen."""
        try:
            festive.switch(whose(request), run_id, req.on)
            return {"on": req.on}
        except Exception as exc:
            _handle_err(exc)

    def remove_run(run_id: str, request: Request) -> Dict[str, Any]:
        try:
            festive.remove(whose(request), run_id)
            return {"removed": run_id}
        except Exception as exc:
            _handle_err(exc)

    def add_own(req: OwnReq, request: Request) -> Dict[str, Any]:
        """An animation of one's own: choices from lists, colours, words and small pictures."""
        try:
            return festive.save_own(whose(request), req.model_dump())
        except Exception as exc:
            _handle_err(exc)

    def change_own(own_id: str, req: OwnReq, request: Request) -> Dict[str, Any]:
        try:
            return festive.save_own(whose(request), req.model_dump(), own_id)
        except Exception as exc:
            _handle_err(exc)

    def remove_own(own_id: str, request: Request) -> Dict[str, Any]:
        try:
            return {"runs": festive.remove_own(whose(request), own_id)}
        except Exception as exc:
            _handle_err(exc)

    suffix = "" if named else "_site"
    for method, rest, does in (("GET", "/all", everything), ("POST", "/runs", add_run), ("PUT", "/runs/{run_id}", change_run), ("PATCH", "/runs/{run_id}", switch_run), ("DELETE", "/runs/{run_id}", remove_run),
                               ("POST", "/own", add_own), ("PUT", "/own/{own_id}", change_own), ("DELETE", "/own/{own_id}", remove_own)):
        router.add_api_route(base + rest, does, methods=[method], name=does.__name__ + suffix)


_addresses(SHOW)
_addresses(SITE)


@router.get(f"{SHOW}/own/{{own_id}}")
def get_own(target_tenant_id: str, own_id: str, request: Request) -> JSONResponse:
    """One own animation with its pictures. Its address holds when it was changed, so a device keeps it and asks only once."""
    try:
        _authorize(request, target_tenant_id)
        return JSONResponse(festive.own(target_tenant_id, own_id), headers={"Cache-Control": "private, max-age=2592000, immutable"})
    except Exception as exc:
        _handle_err(exc)

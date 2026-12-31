"""
What an institution puts into its buildings in 3D itself: logo, pictures, notices, screens with a video, stands, furniture, the colours of walls
and floors, how each single part looks (backend/interior_looks.py), names and tags, and what happens when somebody comes in, comes near something or uses it.

All of it is data from the fixed lists in this file, checked here whoever sends it: the editor on the page, or the assistant (backend/interior_words.py).
There is no field for code, HTML or a style. What is not on a list is refused with a sentence that says what is wrong. The page draws it
with frontend/building_own.js, building_rules.js and building_play.js, and each action does only what that person may do anyway.
"""

from __future__ import annotations

import json
import re
from copy import deepcopy
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple
from urllib.parse import urlsplit

from backend.core import ConflictError, OmniSpaceStore, PermissionDeniedError, iso_now
from backend.extra_rights import ADMIN, role_for
from backend.institution_parts import look
from backend.interior_looks import checked_looks, lists, repaint
from backend.local_llm import LocalModelError
from backend.own_files import OwnFiles
from backend.own_tags import checked_tags
from backend.spatial_ai import _scrub_training_pii
from backend.way_inside import Ways

MOST_ITEMS, MOST_RULES, MOST_ACTIONS, MOST_BYTES, KEPT = 150, 100, 6, 150_000, 5

THINGS = {  # furniture that can be added: the names of frontend/building_furniture.js and building_fine.js
    "sofa": "Sofa", "low_table": "Low table", "chair": "Chair", "office_chair": "Office chair", "stool": "Stool", "bench": "Bench", "round_table": "Round table", "reading_table": "Reading table", "canteen_table": "Canteen table",
    "study_desk": "Desk", "office_desk": "Office desk", "computer_desk": "Desk with a computer", "shelf": "Book shelf", "counter": "Counter", "reception": "Reception desk", "lectern": "Lectern", "plant": "Plant", "planter": "Plant box",
    "wardrobe": "Wardrobe", "bed": "Bed", "treadmill": "Treadmill", "bin": "Bin",
}
SURFACES = {"terrazzo": "Terrazzo", "tiles": "Tiles", "small_tiles": "Small tiles", "wood": "Wood", "carpet": "Blue carpet", "red_carpet": "Red carpet", "vinyl": "Vinyl", "rubber": "Rubber", "court": "Sports floor"}
KINDS = {"logo": "Logo", "picture": "Picture", "screen": "Screen", "text": "Notice", "stand": "Stand with a poster or text", "thing": "Furniture"}
SHOWS = {"video": "A video", "pictures": "Pictures, one after the other", "text": "A text", "room": "What is on in this room now", "logo": "The logo"}
EVENTS = {"start": "Somebody steps into the building", "enter": "Somebody comes into a room", "leave": "Somebody leaves a room", "near": "Somebody comes near a thing", "touch": "Somebody uses a thing"}
ACTIONS = {
    "text": "Show a text", "picture": "Show a picture", "video": "Show a video", "play": "Play a screen on the wall", "stop": "Stop a screen on the wall", "sound": "Play a sound",
    "light": "Switch the lights of a room", "door": "Open or close the door of a room", "room": "Show a room, with booking and reporting a fault", "page": "Open a page of OmniSpace",
    "way": "Show the way to a room", "walk": "Walk to a room", "link": "Offer a web address",
}
PAGES = {"timetable": "Timetable and booking", "book": "Book this room", "fault": "Report a fault", "rooms": "All rooms", "map": "Find your way", "assistant": "The assistant", "institution": "Our institution"}
USED = {  # what is in the rooms anyway and can be used: kinds and names of frontend/building_live.js
    "door": "Doors", "light": "Light switches", "board": "Boards and screens in rooms", "notices": "Notice boards", "food": "Menus", "counter": "Counters", "reception": "Reception desks", "shelf": "Book shelves", "computer_desk": "Computers", "lab_bench": "Laboratory benches",
    "treadmill": "Treadmills", "basket": "Baskets", "clock": "Clocks", "extinguisher": "Fire extinguishers", "lift": "Lifts",
}
_COLOUR, _ID = re.compile(r"#[0-9a-f]{6}"), re.compile(r"[A-Za-z0-9_-]{1,24}")


# ---- small checks, each says what is wrong ----------------------------------------------------------------------------------
def _text(value: Any, what: str, most: int, lines: bool = False) -> str:
    text = str(value or "").replace("\x00", "")
    text = "\n".join(re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()).strip() if lines else " ".join(text.split())
    if len(text) > most:
        raise ValueError(f"{what} is too long: at most {most} letters.")
    return text


def _number(value: Any, what: str, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:  # not-a-number fails here too
        raise ValueError(f"{what} is a number from {low:g} to {high:g}.")
    return round(float(value), 2)


def _one_of(value: Any, what: str, known: Iterable[str]) -> str:
    known = list(known)
    if value not in known:
        raise ValueError(f"{what}: '{str(value)[:40]}' is not on the list. Possible are {', '.join(known)}.")
    return str(value)


def _colour(value: Any, what: str) -> str:
    text = str(value).strip().lower()
    if not _COLOUR.fullmatch(text):
        raise ValueError(f"{what}: write the colour like #2563eb.")
    return text


def _id(value: Any, what: str) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError(f"{what} has no proper name.")
    return value


def web_address(value: Any) -> str:
    """An https address of the institution's own. Nothing with a name and password in it, and no other kind of address."""
    text = str(value or "").strip()
    try:
        parts = urlsplit(text)
        host = parts.hostname or ""
        ok = parts.scheme == "https" and "." in host and not parts.username and not parts.password and parts.port in (None, 443) or (parts.scheme == "https" and bool(host) and not parts.username and not parts.password)
    except ValueError:
        ok = False
    if not ok or len(text) > 500 or re.search(r"[\s<>\"'\\]", text):
        raise ValueError("A web address must begin with https:// and have no spaces.")
    return text


class _Checker:
    """One interior. `files` are the files of this institution, by their id: nobody can name another's."""

    def __init__(self, files: Mapping[str, Dict[str, Any]]) -> None:
        self.files = files
        self.items: Dict[str, Dict[str, Any]] = {}

    def file(self, value: Any, kind: str, what: str) -> str:
        found = self.files.get(value) if isinstance(value, str) else None
        if not found:
            raise ValueError(f"{what}: this file is not there any more. Choose another one.")
        if found["kind"] != kind:
            raise ValueError(f"{what}: '{found['name']}' is a {found['kind']}, and a {kind} belongs here.")
        return str(value)

    # ---- things ---------------------------------------------------------------------------------------------------------
    def item(self, given: Mapping[str, Any]) -> Dict[str, Any]:
        kind = _one_of(given.get("kind"), "What it is", KINDS)
        name = _text(given.get("name"), "The name", 60)
        what = name or KINDS[kind]
        item: Dict[str, Any] = {"id": _id(given.get("id"), what), "kind": kind}
        if item["id"] in self.items:
            raise ValueError(f"'{what}' is there twice.")
        if name:
            item["name"] = name
        if tags := checked_tags(given.get("tags") or ()):
            item["tags"] = tags
        if given.get("spot") == "entrance" and kind in ("logo", "text"):
            item["spot"] = "entrance"
        else:
            item["part"] = _id(given.get("part"), f"The room of '{what}'")
            if kind in ("stand", "thing"):
                item.update(x=_number(given.get("x"), f"The place of '{what}'", 0, 500), y=_number(given.get("y"), f"The place of '{what}'", 0, 500), turn=_number(given.get("turn", 0), f"The direction of '{what}'", -360, 360) % 360)
            else:
                if given.get("side"):
                    item["side"] = _one_of(given["side"], f"The wall of '{what}'", "NESW")
                if given.get("at") is not None:
                    item["at"] = _number(given["at"], f"The place of '{what}'", 0, 500)
                item["high"] = _number(given.get("high", 1.7), f"The height of '{what}'", 0.3, 6)
        if kind not in ("stand", "thing"):
            item["wide"] = _number(given.get("wide", 1.2), f"The width of '{what}'", 0.2, 8)
        if given.get("color"):
            item["color"] = _colour(given["color"], what)
        getattr(self, f"_{kind}")(item, given, what)
        self.items[item["id"]] = item
        return item

    def _words(self, item: Dict[str, Any], given: Mapping[str, Any], what: str, needed: bool = True) -> None:
        title, text = _text(given.get("title"), f"The title of '{what}'", 80), _text(given.get("text"), f"The text of '{what}'", 600, lines=True)
        if needed and not title and not text:
            raise ValueError(f"Write something for '{what}'.")
        item.update({k: v for k, v in (("title", title), ("text", text)) if v})

    def _logo(self, item: Dict[str, Any], given: Mapping[str, Any], what: str) -> None:
        item["plate"] = _one_of(given.get("plate") or "white", f"The ground of '{what}'", ("white", "colour", "none"))

    def _text(self, item: Dict[str, Any], given: Mapping[str, Any], what: str) -> None:
        self._words(item, given, what)

    def _picture(self, item: Dict[str, Any], given: Mapping[str, Any], what: str) -> None:
        item["file"] = self.file(given.get("file"), "picture", what)
        if given.get("frame"):
            item["frame"] = _one_of(given["frame"], f"The frame of '{what}'", ("wood", "black", "white", "none"))
        self._words(item, {"text": given.get("text")}, what, needed=False)

    def _stand(self, item: Dict[str, Any], given: Mapping[str, Any], what: str) -> None:
        if given.get("file"):
            item["file"] = self.file(given["file"], "picture", what)
        self._words(item, given, what, needed=not given.get("file"))

    def _thing(self, item: Dict[str, Any], given: Mapping[str, Any], what: str) -> None:
        item["thing"] = _one_of(given.get("thing"), "The furniture", THINGS)
        if given.get("size") is not None:
            item["size"] = _number(given["size"], f"The size of '{what}'", 0.2, 5)
        item.update(repaint(given, f"'{what}'"))
        self._words(item, {"text": given.get("text")}, what, needed=False)

    def _screen(self, item: Dict[str, Any], given: Mapping[str, Any], what: str) -> None:
        shows = item["shows"] = _one_of(given.get("shows"), f"What '{what}' shows", SHOWS)
        if shows == "video":
            if given.get("url"):
                item["url"] = web_address(given["url"])
            else:
                item["file"] = self.file(given.get("file"), "video", what)
                item["auto"] = given.get("auto") is not False  # it plays without sound when somebody comes in
            if given.get("poster"):
                item["poster"] = self.file(given["poster"], "picture", what)
            self._words(item, {"text": given.get("text")}, what, needed=False)
        elif shows == "pictures":
            files = given.get("files") or ([given["file"]] if given.get("file") else [])
            if not isinstance(files, list) or not 1 <= len(files) <= 12:
                raise ValueError(f"'{what}' shows between 1 and 12 pictures.")
            item.update(files=[self.file(f, "picture", what) for f in files], seconds=_number(given.get("seconds", 8), f"The seconds for each picture of '{what}'", 3, 120))
        elif shows == "text":
            self._words(item, given, what)

    # ---- rules ------------------------------------------------------------------------------------------------------------
    def target(self, value: Any) -> str:
        """'room:p12', 'kind:library', 'tag:quiet', 'floor:2', 'item:i3', 'thing:counter' or 'building'."""
        if value in (None, "", "building"):
            return "building"
        kind, _, name = str(value).partition(":")
        if kind == "item" and name in self.items:
            return f"item:{name}"
        if kind == "thing" and name in USED:
            return f"thing:{name}"
        if kind == "floor" and name.isdigit() and 1 <= int(name) <= 100:
            return f"floor:{int(name)}"
        if kind == "tag" and (tags := checked_tags([name])):
            return f"tag:{tags[0]}"
        if kind == "room" and _ID.fullmatch(name) or kind == "kind" and re.fullmatch(r"[a-z_]{2,30}", name):
            return f"{kind}:{name}"
        raise ValueError("A rule is about a thing that is not there any more. Choose another one." if kind == "item" else f"'{str(value)[:40]}' is nothing that a rule can be about.")

    def rule(self, given: Mapping[str, Any], known: Iterable[str]) -> Dict[str, Any]:
        name = _text(given.get("name"), "The name of a rule", 60)
        rule: Dict[str, Any] = {"id": _id(given.get("id"), "A rule")}
        if rule["id"] in known:
            raise ValueError("Two rules have the same number.")
        what = f"The rule '{name}'" if name else "A rule"
        when = given.get("when") if isinstance(given.get("when"), Mapping) else {}
        does = _one_of(when.get("does"), f"{what}, when", EVENTS)  # type: ignore[union-attr]
        rule["when"] = {"does": does, "what": "building" if does == "start" else self.target(when.get("what"))}  # type: ignore[union-attr]
        kind = rule["when"]["what"].partition(":")[0]
        if does == "near" and kind != "item":
            raise ValueError(f"{what}: somebody comes near a thing of yours. Choose which one.")
        if does == "touch" and kind not in ("item", "thing"):
            raise ValueError(f"{what}: choose the thing that somebody uses.")
        if does in ("enter", "leave") and kind in ("item", "thing"):
            raise ValueError(f"{what}: somebody comes into or leaves a room, a floor or the building. Choose one.")
        if does == "near" and when.get("within"):  # type: ignore[union-attr]
            rule["when"]["within"] = _number(when["within"], f"{what}: the metres", 1, 8)  # type: ignore[index]
        then = given.get("then")
        if not isinstance(then, list) or not 1 <= len(then) <= MOST_ACTIONS:
            raise ValueError(f"{what} needs between 1 and {MOST_ACTIONS} things to do.")
        rule["then"] = [self.action(a if isinstance(a, Mapping) else {}, what) for a in then]
        rule.update({k: v for k, v in (("name", name), ("once", bool(given.get("once"))), ("off", bool(given.get("off")))) if v})
        return rule

    def action(self, given: Mapping[str, Any], what: str) -> Dict[str, Any]:
        do = _one_of(given.get("do"), f"{what}, then", ACTIONS)
        action: Dict[str, Any] = {"do": do}
        if do == "text":
            self._words(action, given, what)
        elif do in ("picture", "sound"):
            action["file"] = self.file(given.get("file"), do, what)
        elif do == "video":
            action.update({"url": web_address(given["url"])} if given.get("url") else {"file": self.file(given.get("file"), "video", what)})
        elif do in ("play", "stop"):
            screen = self.items.get(str(given.get("item")))
            if not screen or screen.get("shows") != "video":
                raise ValueError(f"{what}: choose a screen of yours that shows a video.")
            action["item"] = screen["id"]
        elif do in ("way", "walk"):
            action["part"] = _id(given.get("part"), f"{what}: the room")
        elif do in ("light", "door", "room"):
            if given.get("part"):
                action["part"] = _id(given["part"], f"{what}: the room")
            if do != "room":
                action["on"] = given.get("on") is not False
        elif do == "page":
            action["page"] = _one_of(given.get("page"), f"{what}: the page", PAGES)
        elif do == "link":
            action["url"] = web_address(given.get("url"))
        if do in ("picture", "video", "link") and given.get("text"):
            action["text"] = _text(given["text"], what, 200)
        return action


def checked(given: Mapping[str, Any], files: Mapping[str, Dict[str, Any]]) -> Dict[str, Any]:
    """The interior with nothing in it but what is known and allowed. Raises for the first thing that cannot be."""
    if len(json.dumps(given)) > MOST_BYTES:
        raise ValueError("This is too much for one building. Take some things out, please.")
    check = _Checker(files)

    def listed(name: str, most: int, called: str) -> List[Mapping[str, Any]]:
        found = given.get(name) or []
        if not isinstance(found, list) or len(found) > most:
            raise ValueError(f"At most {most} {called} in one building.")
        return [f if isinstance(f, Mapping) else {} for f in found]

    def by_part(found: Any, make: Callable[[Any], Any]) -> Dict[str, Any]:
        made = {_id(part, "A room"): make(value) for part, value in (found if isinstance(found, Mapping) else {}).items()}
        return {part: value for part, value in made.items() if value}

    def finish(value: Any) -> Dict[str, Any]:
        value = value if isinstance(value, Mapping) else {}
        room = {k: _colour(value[k], "The wall") for k in ("wall", "lower") if value.get(k)}
        if value.get("floor"):
            room["floor"] = _one_of(value["floor"], "The floor", SURFACES)
        return {**room, **({"empty": True} if value.get("empty") else {})}

    said = given.get("settings") if isinstance(given.get("settings"), Mapping) else {}
    settings: Dict[str, Any] = {
        "doors": _one_of(said.get("doors") or "near", "The doors", ("near", "touch", "open")),  # type: ignore[union-attr]
        "speed": _one_of(said.get("speed") or "normal", "How fast one walks", ("slow", "normal", "fast")),  # type: ignore[union-attr]
        "welcome": _text(said.get("welcome"), "The welcome", 400, lines=True),  # type: ignore[union-attr]
        "names": by_part(said.get("names"), lambda v: _text(v, "The name of a room", 60)),  # type: ignore[union-attr]
        "tags": by_part(said.get("tags"), lambda v: checked_tags(v if isinstance(v, list) else ())),  # type: ignore[union-attr]
    }
    if said.get("start"):  # type: ignore[union-attr]
        settings["start"] = _id(said["start"], "Where the tour begins")  # type: ignore[index]
    outside = given.get("outside") if isinstance(given.get("outside"), Mapping) else {}
    front = {"wall": _colour(outside["wall"], "The outside")} if outside.get("wall") else {}  # type: ignore[union-attr,index]
    if outside.get("bricks"):  # type: ignore[union-attr]
        front["bricks"] = _one_of(outside["bricks"], "The bricks", ("all", "some", "none"))  # type: ignore[index]
    items = [check.item(i) for i in listed("items", MOST_ITEMS, "things")]
    rules: Dict[str, Dict[str, Any]] = {}
    for one in listed("rules", MOST_RULES, "rules"):
        rule = check.rule(one, rules)
        rules[rule["id"]] = rule
    looks = checked_looks(given.get("looks"))
    return {"settings": settings, "rooms": by_part(given.get("rooms"), finish), "outside": front, "items": items, "rules": list(rules.values()), **({"looks": looks} if looks else {})}


EMPTY: Dict[str, Any] = checked({}, {})


def _file_fields(content: Any) -> Iterable[Tuple[Any, Any]]:
    """Yield the container and key of each media reference, leaving text and item names alone."""
    if isinstance(content, dict):
        for key, value in content.items():
            if key in ("file", "poster") and isinstance(value, str):
                yield content, key
            elif key == "files" and isinstance(value, list):
                for index in range(len(value)):
                    yield value, index
            else:
                yield from _file_fields(value)
    elif isinstance(content, list):
        for item in content:
            yield from _file_fields(item)


def files_in(content: Any) -> List[str]:
    """The ids of all files that are used in it, wherever they stand."""
    return [container[key] for container, key in _file_fields(content)]


def catalogue() -> Dict[str, Any]:
    """The lists for the editor, so that they stand in one place only."""
    return {"things": THINGS, "surfaces": SURFACES, "kinds": KINDS, "shows": SHOWS, "events": EVENTS, "actions": ACTIONS, "pages": PAGES, "used": USED, "looks": lists()}


class Interiors:
    def __init__(self, store: OmniSpaceStore, files: OwnFiles, ways: Ways, models: Any = None) -> None:
        self.store, self.files, self.ways, self.models = store, files, ways, models

    def _kept(self, tenant_id: str, building_id: str) -> Dict[str, Any]:
        self.store.get_by_tenant(self.store.buildings, tenant_id, building_id)  # raises for a building of another institution
        return self.store.interiors.get(building_id) or {"version": 0, "content": EMPTY, "before": []}

    def _files(self, tenant_id: str) -> Dict[str, Dict[str, Any]]:
        return {f["file_id"]: f for f in self.store.own_files.values() if f["tenant_id"] == tenant_id}

    def show(self, tenant_id: str, building_id: str) -> Dict[str, Any]:
        """For everybody of the institution: what they see. With the size and kind of each file, and nothing about who made it."""
        kept, known = self._kept(tenant_id, building_id), self._files(tenant_id)
        org, building = self.store.organizations[tenant_id], self.store.buildings[building_id]
        return {"building_id": building_id, "version": kept["version"], "saved_at": kept.get("saved_at"), "name": org["name"], "look": look(self.store, tenant_id), "building": {"name": building["name"], "tags": building.get("labels") or []},
                **kept["content"], "files": {f: {k: known[f].get(k) for k in ("name", "kind", "w", "h", "seconds")} for f in sorted(set(files_in(kept["content"]))) if f in known}}

    def save(self, tenant_id: str, building_id: str, content: Mapping[str, Any], version: int) -> Dict[str, Any]:
        kept = self._kept(tenant_id, building_id)
        if version != kept["version"]:
            raise ConflictError("Somebody else has changed this building in 3D meanwhile. Open it again, then make your change once more.")
        new = checked(content, self._files(tenant_id))
        if new == kept["content"]:
            return self.show(tenant_id, building_id)
        before = [{"version": kept["version"], "saved_at": kept.get("saved_at"), "content": kept["content"]}, *kept["before"]][:KEPT]
        self.store.interiors[building_id] = {"building_id": building_id, "tenant_id": tenant_id, "version": version + 1, "saved_at": iso_now(), "content": new, "before": before}
        return self.show(tenant_id, building_id)

    def history(self, tenant_id: str, building_id: str) -> List[Dict[str, Any]]:
        return [{"version": b["version"], "saved_at": b["saved_at"], "things": len(b["content"]["items"]), "rules": len(b["content"]["rules"])} for b in self._kept(tenant_id, building_id)["before"]]

    def earlier(self, tenant_id: str, building_id: str, version: int) -> Dict[str, Any]:
        """An earlier state as a draft. What used a file that was deleted since is left out."""
        found = next((b for b in self._kept(tenant_id, building_id)["before"] if b["version"] == version), None)
        if not found:
            raise ValueError("This earlier state is not kept any more.")
        return without_lost_files(found["content"], self._files(tenant_id))

    def wish(self, tenant_id: str, building_id: str, text: str, content: Mapping[str, Any], here: str = "") -> Dict[str, Any]:
        """A draft as somebody wishes it in their own words (backend/interior_words.py). Nothing is saved."""
        from backend.interior_words import WISH, wish  # it uses the lists of this file

        self._kept(tenant_id, building_id)
        org = self.store._assert_tenant(tenant_id)

        def ask(question: str) -> Tuple[Optional[Dict[str, Any]], str]:
            for service in self.models.order(org) if self.models else ():
                for model in self.models.one(org, service, "a building in 3D", WISH):
                    if service != "local" and self.models.calls_left(org) <= 0:
                        break
                    messages = [{"role": "system", "content": WISH.text}, {"role": "user", "content": question if service == "local" else _scrub_training_pii(question)}]
                    try:
                        said = model.chat(messages)["content"] if service == "local" else model.chat(messages, None, None, as_json=True)["content"]
                        found = re.search(r"\{[\s\S]*\}", said or "")
                        if found and isinstance(answer := json.loads(found.group(0)), dict):
                            return answer, model.name
                    except (LocalModelError, ValueError, KeyError, TypeError):
                        continue
            return None, ""

        return wish(text, without_lost_files(checked(content, self._files(tenant_id)), self._files(tenant_id)), self.parts(tenant_id, building_id), self._files(tenant_id), here, bool(look(self.store, tenant_id)["logo"]), ask)

    def for_the_assistant(self, tenant_id: str, text: str, role: str) -> Any:
        """Whether a sentence to the assistant is about how a building looks, and what to answer then."""
        from backend.interior_words import for_the_assistant

        there = [{"building_id": b["building_id"], "name": b["name"]} for b in self.store.buildings.values() if b.get("tenant_id") == tenant_id and (b["building_id"] in self.store.building_models or b.get("plan_id"))]
        try:
            may = role_for("decorate_buildings", role) == ADMIN
        except PermissionDeniedError:
            may = False
        return for_the_assistant(there, text, may)

    def uses(self, tenant_id: str, file_id: str) -> List[str]:
        """The names of the buildings in which a file is seen."""
        return [self.store.buildings[i["building_id"]]["name"] for i in self.store.interiors.values()
                if i["tenant_id"] == tenant_id and file_id in files_in(i["content"]) and i["building_id"] in self.store.buildings]

    def go_along(self, building_id: str, start: str, goal: str) -> None:
        """The building moves to another branch (backend/branches.py): what was put into it goes too, with its files. A file that another building of the old branch needs is copied."""
        kept = self.store.interiors.get(building_id)
        if not kept:
            return
        known = self._files(start)
        # A move includes the retained versions. Guest access above still uses only the current content.
        files = sorted(set(files_in(kept)) & set(known))
        elsewhere = {f for i in self.store.interiors.values() if i["tenant_id"] == start and i["building_id"] != building_id for f in files_in(i)}
        try:
            self.files.check_room(goal, sum(known[f]["bytes"] for f in files), len(files), sum(known[f]["bytes"] for f in files if f in elsewhere))
        except ValueError as exc:
            raise ConflictError(f"The pictures, videos and sounds of this building do not fit there. {exc}") from exc
        moved = deepcopy(kept)
        ids = {f: self.files.hand_over(f, start, goal, f in elsewhere) for f in files}
        for container, key in _file_fields(moved):
            container[key] = ids.get(container[key], container[key])
        self.store.interiors[building_id] = {**moved, "tenant_id": goal}

    def parts(self, tenant_id: str, building_id: str) -> List[Dict[str, Any]]:
        """The rooms of the published plan with the names of today. Empty if there is none."""
        model: Optional[Dict[str, Any]] = self.ways.model(tenant_id, building_id)["model"]
        return model["parts"] if model else []


def without_lost_files(content: Dict[str, Any], files: Mapping[str, Any]) -> Dict[str, Any]:
    there = [i for i in content["items"] if all(f in files for f in files_in(i))]
    ids = {i["id"] for i in there}
    rules = [{**r, "then": then} for r in content["rules"] if (r["when"]["what"].partition(":")[0] != "item" or r["when"]["what"][5:] in ids)
             and (then := [a for a in r["then"] if all(f in files for f in files_in(a)) and a.get("item", "") in (ids | {""})])]
    return {**content, "items": there, "rules": rules}

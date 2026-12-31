"""
Every single part of a building in 3D that an institution can change, and by how much: one window, every lamp of a floor, all doors of the building,
the grass outside. The list for the editor (frontend/building_parts.js) and the check of what it sends are the same table in this file.

What OmniSpace makes up itself (furniture, windows, lamps, colours, what stands outside) can get another size and another place. Rooms, walls, doors
and stairs are from the plan: finding the way and booking rely on them, so here they only get another look. Their size is changed in the plan.
One change is {"what": "window", "where": "floor:2", "set": {"wide": 2.4}}. Nothing in it is a program: only numbers, colours and names from these lists.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, Tuple

MOST_LOOKS, MOST_COLOURS = 400, 40

THINGS_THERE = {  # everything that stands or hangs in and around a building: the names of building_furniture.js and building_fine.js
    "chair": "Blue chair", "red_chair": "Red chair", "green_chair": "Green chair", "dark_chair": "Dark chair", "office_chair": "Office chair", "stool": "Stool", "desk_for_two": "Desk for two", "exam_desk": "Exam desk",
    "computer_desk": "Desk with a computer", "lecture_seat": "Lecture seat", "cinema_seat": "Cinema seat", "teacher_desk": "Teacher's desk", "office_desk": "Office desk", "lab_bench": "Lab bench", "lab_cupboard": "Lab cupboard",
    "shelf": "Book shelf", "round_table": "Round table", "reading_table": "Reading table", "canteen_table": "Canteen table", "counter": "Counter", "bed": "Bed", "double_bed": "Double bed", "wardrobe": "Wardrobe",
    "study_desk": "Desk", "sofa": "Sofa", "low_table": "Low table", "plant": "Plant", "bench": "Bench", "treadmill": "Treadmill", "weights": "Weights", "store_shelf": "Store shelf", "electric_box": "Electric box",
    "server_rack": "Server rack", "toilet": "Toilet", "basin": "Basin", "reception": "Reception desk", "lectern": "Lectern", "basket": "Basket", "clock": "Clock", "fan": "Fan", "air_conditioner": "Air conditioner",
    "switches": "Light switches", "extinguisher": "Fire extinguisher", "bin": "Bin", "exit_sign": "Exit sign", "tree": "Tree", "bush": "Bush", "shrub": "Shrub", "flowers": "Flowers", "grass_tuft": "Tuft of grass",
    "planter": "Plant box", "park_bench": "Park bench", "lamp": "Lamp post", "cycle_stand": "Cycle stand", "outdoor_unit": "Cooling unit on the wall", "water_tank": "Water tank", "roof_vent": "Roof vent", "solar_panel": "Solar panel",
}
ALSO = {"shelf_2": "Book shelf with other books", "shelf_3": "Book shelf with more books", "tree_2": "Slim tree", "tree_3": "Low, wide tree"}  # only as another kind of the same thing
SEATS = ("chair", "red_chair", "green_chair", "dark_chair", "office_chair", "stool", "lecture_seat", "cinema_seat")
TABLES = ("desk_for_two", "exam_desk", "computer_desk", "teacher_desk", "office_desk", "study_desk", "round_table", "reading_table", "canteen_table", "low_table", "lab_bench", "counter", "reception")
STORES = ("shelf", "shelf_2", "shelf_3", "store_shelf", "wardrobe", "lab_cupboard", "server_rack")
SOFT = ("sofa", "bench", "bed", "double_bed", "park_bench")
GREEN = ("tree", "tree_2", "tree_3", "shrub", "flowers", "grass_tuft", "plant", "planter")
GROUPS = (SEATS, TABLES, STORES, SOFT, GREEN)  # one can become another one of its group

INNER = {"paint": "Paint", "plaster": "Plaster", "tiles": "Tiles", "panels": "Wooden panels", "planks": "Planks", "brick": "Bricks", "stone": "Stone", "marble": "Marble", "concrete": "Concrete", "stripes": "Stripes", "metal": "Metal", "mirror": "Mirror"}
OUTER = {k: INNER[k] for k in ("plaster", "brick", "stone", "concrete", "marble", "panels", "tiles", "metal", "stripes")}
UNDER = {"terrazzo": "Terrazzo", "tiles": "Tiles", "small_tiles": "Small tiles", "wood": "Wood", "carpet": "Blue carpet", "red_carpet": "Red carpet", "vinyl": "Vinyl", "rubber": "Rubber", "court": "Sports floor", "marble": "Marble", "stone": "Stone",
         "concrete": "Concrete", "paving": "Paving", "sand": "Sand", "gravel": "Gravel", "grass": "Grass", "stripes": "Stripes", "paint": "One colour"}
ABOVE = {"paint": "Paint", "boards": "Ceiling tiles", "panels": "Wooden panels", "planks": "Planks", "concrete": "Concrete", "metal": "Metal", "mirror": "Mirror", "stripes": "Stripes"}
GROUND = {"grass": "Grass", "paving": "Paving", "gravel": "Gravel", "sand": "Sand", "soil": "Soil", "stone": "Stone", "concrete": "Concrete", "marble": "Marble", "planks": "Planks"}
TOP = {"concrete": "Concrete", "gravel": "Gravel", "grass": "Grass", "paving": "Paving", "metal": "Metal", "planks": "Planks", "sand": "Sand"}
STUFF = {"wood": "Wood", "metal": "Metal", "chrome": "Chrome", "gloss": "Shiny", "matt": "Matt", "cloth": "Cloth", "glass": "Glass", "marble": "Marble", "stone": "Stone", "concrete": "Concrete", "panels": "Panels", "brick": "Bricks"}
MADE_OF = {"wood": "Wood", "steel": "Metal", "metal": "Metal", "gloss": "Shiny parts", "things": "Matt parts", "cloth": "Cloth", "glass": "Glass", "mirror": "Mirror", "concrete": "Concrete", "paint": "Painted parts", "leaves": "Leaves",
           "foliage": "Leaves", "lamp": "Light", "screen": "What glows", "panels": "Panels"}  # as the drawing calls its materials


NAMES = {  # what a colour is on, where the material alone does not say it: as it stands in building_3d.js and building_live.js
    "window": {"39424d": "Frame", "bfe0ec": "Glass", "e9e5dc": "Sill outside", "e8e2d6": "Sill inside", "f0ece4": "Sunshade"},
    "door": {"c08a58": "Door", "9c6c42": "Panels of the door", "39424d": "Frame", "b9b2a6": "Threshold", "b4babf": "Plate at the foot", "c7ccd1": "Handle", "93a3b0": "Door", "59636f": "Frame of the glass", "bfe0ec": "Glass"},
    "entrance": {"39424d": "Frame", "b9b2a6": "Threshold", "a9d3e2": "Glass", "f0ece4": "Canopy"}, "liftdoor": {"c3cad0": "Door", "59636f": "Edge of the door", "39424d": "Frame", "b9b2a6": "Threshold"},
    "stairs": {"eae6de": "Steps", "39424d": "Rail"}, "cabin": {"4b5259": "Floor", "98a2aa": "Walls", "e9eef2": "Mirror", "d5dbe0": "Rails", "e8eaec": "Ceiling", "fffbef": "Light", "2a3038": "Panel with buttons", "ffe9b0": "Buttons", "8fd0ff": "Display"},
    "pipe": {"c9c2b4": "Pipe", "8b8f94": "Holders"}, "nameplate": {"39424d": "Plate"},
}


def _n(label: str, low: float, high: float, start: float, step: float = 0.05, unit: str = "m") -> Dict[str, Any]:
    return {"is": "number", "label": label, "low": low, "high": high, "start": start, "step": step, "unit": unit}


def _c(label: str, start: str) -> Dict[str, Any]:
    return {"is": "colour", "label": label, "start": start}


def _o(label: str, options: Mapping[str, str], usual: str = "As before") -> Dict[str, Any]:
    return {"is": "choice", "label": label, "options": dict(options), "usual": usual}


GONE = {"is": "gone", "label": "Take it away"}
COLOURS, STUFFS = {"is": "colors", "label": "Colours"}, {"is": "skins", "label": "Materials"}
WHOLE = {"is": "choice", "label": "Material", "usual": "As before", "options": STUFF}  # of the whole thing: its largest part, frontend/building_looks.js finds it
SCALE = _n("Size of the pattern", 0.25, 4, 1, 0.05, "×")
_MOVES = {"dx": _n("Along the plan", -30, 30, 0), "dy": _n("Across the plan", -30, 30, 0), "up": _n("Higher or lower", -5, 10, 0)}
_SIZES = {"size": _n("Size", 0.2, 5, 1, 0.05, "×"), "wide": _n("Only wider", 0.2, 5, 1, 0.05, "×"), "high": _n("Only higher", 0.2, 5, 1, 0.05, "×"), "deep": _n("Only deeper", 0.2, 5, 1, 0.05, "×")}
_HANGS = {"size": _n("Size", 0.3, 4, 1, 0.05, "×"), "dx": _n("Along the wall", -10, 10, 0), "up": _n("Higher or lower", -2, 3, 0)}

PARTS: Dict[str, Dict[str, Any]] = {  # `plan`: its size and place are in the plan
    "wall": {"label": "Wall", "group": "Room", "plan": "Where a wall stands comes from the plan.",
             "set": {"color": _c("Colour", "#f3eee4"), "surface": _o("Material", INNER), "lower": _c("Colour of the lower part", "#d8c9ae"), "lower_surface": _o("Material of the lower part", INNER), "edge": _n("How high the lower part goes", 0, 4, 1.05), "scale": SCALE}},
    "floor": {"label": "Floor", "group": "Room", "set": {"surface": _o("Material", UNDER), "color": _c("Colour", "#ffffff"), "scale": SCALE}},
    "ceiling": {"label": "Ceiling", "group": "Room", "set": {"color": _c("Colour", "#f4f1ea"), "surface": _o("Material", ABOVE), "scale": SCALE}},
    "skirting": {"label": "Skirting board", "group": "Room", "set": {"color": _c("Colour", "#8b7a66"), "high": _n("Height", 0.02, 1, 0.1, 0.01), "surface": _o("Material", {k: INNER[k] for k in ("paint", "planks", "marble", "stone", "metal")}), "gone": GONE}},
    "lamp": {"label": "Lamp", "group": "Room", "set": {"as": _o("Kind", {"panel": "Flat panel", "round": "Round", "tube": "Tube", "pendant": "Hanging lamp", "spots": "Four spots"}), "color": _c("Colour of the light", "#fffbef"),
             "bright": _n("How bright", 0, 2, 1, 0.05, "×"), "size": _n("Size", 0.3, 3, 1, 0.05, "×"), "dx": _n("Along the plan", -10, 10, 0), "dy": _n("Across the plan", -10, 10, 0), "gone": GONE}},
    "window": {"label": "Window", "group": "Room", "set": {"size": _n("Size", 0.3, 3, 1, 0.05, "×"), "wide": _n("Width", 0.3, 9, 1.8), "high": _n("Height", 0.2, 3.6, 1.35), "low": _n("Where it begins above the floor", 0, 2.6, 0.95), "dx": _n("Along the wall", -8, 8, 0), "panes": _n("Panes side by side", 1, 12, 2, 1, ""),
               "shade": {"is": "flag", "label": "Sunshade over it, outside"}, "color": _c("Colour of the frame", "#39424d"), "colors": COLOURS, "skins": STUFFS, "gone": GONE}},
    "curtain": {"label": "Curtain", "group": "Room", "set": {"color": _c("Colour", "#c7b48c"), "shut": _n("How far it is closed", 0, 1, 0, 0.05, "×"), "gone": GONE}},
    "door": {"label": "Door", "group": "Room", "plan": "How wide a door is and where it is comes from the plan.", "set": {"as": _o("Kind", {"room": "With panels", "plain": "Plain", "glass": "Glass", "stairs": "With a small window"}), "color": _c("Colour", "#c08a58"), "surface": WHOLE, "colors": COLOURS, "skins": STUFFS}},
    "entrance": {"label": "Entrance", "group": "Room", "plan": "Its size and place come from the plan.", "set": {"color": _c("Colour", "#39424d"), "surface": WHOLE, "colors": COLOURS, "skins": STUFFS}},
    "liftdoor": {"label": "Door of the lift", "group": "Room", "plan": "Its size and place come from the plan.", "set": {"color": _c("Colour", "#c3cad0"), "surface": WHOLE, "colors": COLOURS, "skins": STUFFS}},
    "cabin": {"label": "Inside of the lift", "group": "Room", "set": {"color": _c("Colour", "#98a2aa"), "surface": WHOLE, "colors": COLOURS, "skins": STUFFS}},
    "stairs": {"label": "Stairs", "group": "Room", "plan": "Where the stairs are comes from the plan.", "set": {"color": _c("Colour", "#eae6de"), "surface": WHOLE, "colors": COLOURS, "skins": STUFFS}},
    "poster": {"label": "Poster", "group": "Room", "set": {"as": _o("What it shows", {"planets": "Planets", "table": "Table of elements", "leaf": "Leaf", "chart": "Charts", "keys": "Keyboard", "waves": "Waves", "safety": "Safety", "read": "Reading", "hills": "Hills", "food": "Food", "notices": "Notices"}), **_HANGS, "colors": COLOURS, "gone": GONE}},
    "sign": {"label": "Sign beside a door", "group": "Room", "set": {**_HANGS, "gone": GONE}},
    "board": {"label": "Board", "group": "Room", "set": {"as": _o("What is on it", {"chalk": "Chalk", "marker": "Marker", "slide": "A slide", "none": "Nothing"}), "size": _SIZES["size"], "wide": _SIZES["wide"], "high": _SIZES["high"], "dx": _MOVES["dx"], "dy": _MOVES["dy"], "up": _n("Higher or lower", -2, 3, 0), "color": _c("Colour", "#2f5d4b"), "gone": GONE}},
    "facade": {"label": "Outside wall", "group": "Outside", "plan": "Where a wall stands comes from the plan.", "set": {"color": _c("Colour", "#f1e8d8"), "surface": _o("Material", OUTER), "scale": SCALE}},
    "band": {"label": "Band along the wall", "group": "Outside", "set": {"color": _c("Colour", "#d9d2c4"), "surface": _o("Material", OUTER), "gone": GONE}},
    "parapet": {"label": "Edge of the roof", "group": "Outside", "set": {"color": _c("Colour", "#f1e8d8"), "surface": _o("Material", OUTER), "high": _n("Height", 0.05, 3, 0.75), "gone": GONE}},
    "roof": {"label": "Roof", "group": "Outside", "set": {"surface": _o("Material", TOP), "color": _c("Colour", "#d6d1c6"), "scale": SCALE}},
    "roofhouse": {"label": "House on the roof", "group": "Outside", "set": {"color": _c("Colour", "#ffffff"), "surface": _o("Material", OUTER), "gone": GONE}},
    "nameplate": {"label": "Name of the building", "group": "Outside", "set": {"color": _c("Colour", "#39424d"), "colors": COLOURS, "gone": GONE}},
    "pipe": {"label": "Rain pipe", "group": "Outside", "set": {"color": _c("Colour", "#c9c2b4"), "surface": WHOLE, "colors": COLOURS, "skins": STUFFS, "gone": GONE}},
    "lawn": {"label": "Ground around the building", "group": "Outside", "set": {"surface": _o("Material", GROUND), "color": _c("Colour", "#ffffff"), "scale": SCALE}},
    "apron": {"label": "Pavement along the walls", "group": "Outside", "set": {"surface": _o("Material", GROUND), "color": _c("Colour", "#ffffff"), "scale": SCALE, "gone": GONE}},
    "path": {"label": "Path", "group": "Outside", "set": {"surface": _o("Material", GROUND), "color": _c("Colour", "#f3eee4"), "scale": SCALE, "gone": GONE}},
    "bed": {"label": "Flower bed", "group": "Outside", "set": {"surface": _o("Material", GROUND), "color": _c("Colour", "#ffffff"), "scale": SCALE, "gone": GONE}},
    "hills": {"label": "Hills far away", "group": "Outside", "set": {"color": _c("Colour", "#5f7d55"), "gone": GONE}},
    "sky": {"label": "Sky and light", "group": "Outside", "set": {"as": _o("Time and weather", {"day": "Day", "morning": "Morning", "evening": "Evening", "cloudy": "Cloudy", "night": "Night"}), "clouds": _n("Clouds", 0, 1, 0.5, 0.05, "×")}},
}
BOX = {"label": "Built-in piece", "group": "Room", "set": {**_SIZES, **_MOVES, "color": _c("Colour", "#c49a6c"), "surface": _o("Material", INNER), "gone": GONE}}


def _thing(name: str) -> Dict[str, Any]:
    alike = next((g for g in GROUPS if name in g), ())
    kinds = {k: {**THINGS_THERE, **ALSO}[k] for k in alike if k != name}
    label = THINGS_THERE[name]
    return {"label": label, "group": "Things", "set": {**({"as": _o("Another kind", kinds)} if kinds else {}), **_SIZES, "color": _c("Colour", "#808080"), "surface": WHOLE, "turn": _n("Turned", -180, 180, 0, 5, "°"), **_MOVES, "colors": COLOURS, "skins": STUFFS, "gone": GONE}}


TABLE: Dict[str, Dict[str, Any]] = {**PARTS, **{f"thing:{name}": _thing(name) for name in THINGS_THERE}}
_HEX, _VALUE, _ROOM = re.compile(r"[0-9a-f]{6}"), re.compile(r"#[0-9a-f]{6}"), r"[A-Za-z0-9_-]{1,24}"
_WHERE = {"side": re.compile(r"[NESW]"), "floor": re.compile(r"[1-9][0-9]{0,2}"), "kind": re.compile(r"[a-z_]{2,30}"), "room": re.compile(_ROOM)}


def kind_of(what: Any) -> Dict[str, Any]:
    """What can be changed about this kind of part. A built-in piece like a stage is named after its colour: "box:7a5236"."""
    if isinstance(what, str) and what.startswith("box:") and _HEX.fullmatch(what[4:]):
        return BOX
    if not isinstance(what, str) or what not in TABLE:
        raise ValueError(f"'{str(what)[:40]}' is no part of a building that can be changed.")
    return TABLE[what]


def _place(where: Any, what: str, label: str) -> str:
    kind, _, name = str(where or "building").partition(":")
    if kind == "building" and not name:
        return "building"
    if kind in _WHERE and _WHERE[kind].fullmatch(name):
        return f"{kind}:{name}"
    head = "box" if what.startswith("box:") else what
    if kind == "one" and re.fullmatch(rf"{_ROOM}\.{re.escape(head)}(\.[NESW]?[0-9]{{0,4}})?", name):
        return f"one:{name}"
    raise ValueError(f"{label}: '{str(where)[:60]}' is no place in a building.")


def _value(key: str, value: Any, spec: Mapping[str, Any], label: str) -> Any:
    called = f"{label}, {str(spec['label']).lower()}"
    if spec["is"] == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not spec["low"] <= value <= spec["high"]:  # not-a-number fails here too
            raise ValueError(f"{called}: a number from {spec['low']:g} to {spec['high']:g}.")
        return round(value) if spec["step"] == 1 else round(float(value), 3)
    if spec["is"] == "colour":
        return _colour(value, called)
    if spec["is"] == "choice":
        if not isinstance(value, str) or value not in spec["options"]:
            raise ValueError(f"{called}: '{str(value)[:40]}' is not on the list. Possible are {', '.join(spec['options'])}.")
        return value
    if spec["is"] in ("flag", "gone"):
        if not isinstance(value, bool):
            raise ValueError(f"{called}: yes or no.")
        return value
    return repaint({key: value}, called)[key]


def _colour(value: Any, called: str) -> str:
    text = str(value).strip().lower()
    if not _VALUE.fullmatch(text):
        raise ValueError(f"{called}: write the colour like #2563eb.")
    return text


def repaint(given: Mapping[str, Any], called: str) -> Dict[str, Any]:
    """{"colors": {"c99c68": "#2563eb"}, "skins": {"wood": "metal"}}: which colour and which material of a thing becomes which."""
    made: Dict[str, Any] = {}
    for key, known in (("colors", _HEX), ("skins", None)):
        found = given.get(key)
        if not found:
            continue
        if not isinstance(found, Mapping) or len(found) > MOST_COLOURS:
            raise ValueError(f"{called}: at most {MOST_COLOURS} colours.")
        if known:
            if not all(isinstance(k, str) and known.fullmatch(k) for k in found):
                raise ValueError(f"{called}: a colour that is changed is not a colour.")
            made[key] = {k: _colour(v, called) for k, v in found.items()}
        else:
            for k, v in found.items():
                if k not in MADE_OF or v not in STUFF:
                    raise ValueError(f"{called}: '{str(v)[:40]}' is no material for this. Possible are {', '.join(STUFF)}.")
            made[key] = dict(found)
    return made


def checked_looks(given: Any) -> List[Dict[str, Any]]:
    """The changes of single parts with nothing in them but what is known and allowed. Raises for the first thing that cannot be."""
    given = given or []
    if not isinstance(given, list) or len(given) > MOST_LOOKS:
        raise ValueError(f"At most {MOST_LOOKS} changes of single parts in one building. Change all windows of a floor at once, for example, and not one after the other.")
    made: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for one in given:
        one = one if isinstance(one, Mapping) else {}
        what = one.get("what")
        kind = kind_of(what)
        where = _place(one.get("where"), str(what), kind["label"])
        wanted = one.get("set") if isinstance(one.get("set"), Mapping) else {}
        new = made.setdefault((str(what), where), {})
        for key, value in wanted.items():  # type: ignore[union-attr]
            spec = kind["set"].get(key)
            if not spec:
                raise ValueError(f"{kind['label']}: '{str(key)[:40]}' cannot be changed. {kind.get('plan', '')}".strip())
            value = _value(str(key), value, spec, kind["label"])
            if value not in ({}, None) and not (spec["is"] == "gone" and value is False and where == "building"):
                new[str(key)] = value
    return [{"what": what, "where": where, "set": new} for (what, where), new in made.items() if new]


def lists() -> Dict[str, Any]:
    """For the editor. What is the same for all things is said once."""
    kinds = {name: list(TABLE[f"thing:{name}"]["set"].get("as", {}).get("options", ())) for name in THINGS_THERE}
    return {"parts": PARTS, "box": BOX, "thing": {**_thing("clock"), "label": ""}, "things": {name: {"label": label, **({"kinds": kinds[name]} if kinds[name] else {})} for name, label in THINGS_THERE.items()},
            "also": ALSO, "made_of": MADE_OF, "names": NAMES, "stuff": STUFF, "most": MOST_LOOKS}

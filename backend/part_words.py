"""
"Make all windows on floor 2 wider", "give the library wooden walls", "turn the lamps in room 101 red", "make it evening": a wish about how single parts
of a building look, as steps for a draft. backend/interior_words.py asks here first and puts the result together with every other wish.

Only what backend/interior_looks.py allows can come out. This program does not see the drawing: it knows what kinds of parts there are, not whether a room
really has a curtain. So the sentence that comes back says what was set, and the person looks at the draft before anybody else sees it.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, NamedTuple, Optional, Tuple

from backend.interior_looks import SEATS, SOFT, STUFF, TABLES, THINGS_THERE, kind_of
from backend.interior_looks import UNDER as FLOORS_OF

Step = Dict[str, Any]
MOST_PLACES = 60
CHAIRS_IN = {"desk_for_two": "2b67ad", "exam_desk": "39424e", "round_table": "3f8765", "reading_table": "39424e", "canteen_table": "c24d36", "study_desk": "39424e", "computer_desk": "33506e", "office_desk": "2a3038", "teacher_desk": "2a3038"}  # these come with their chairs, in this colour

IN_ROOMS: Dict[str, str] = {  # what OmniSpace puts into which kind of room, so that nobody is told that a sofa has gone which was never there. A test compares it with the drawing
    "auditorium": "board cinema_seat", "boardroom": "board curtain poster air_conditioner office_chair plant", "canteen": "poster canteen_table counter fan plant", "classroom": "board curtain poster clock desk_for_two fan teacher_desk",
    "computer_lab": "board poster air_conditioner clock computer_desk teacher_desk", "corridor": "entrance poster sign bench exit_sign extinguisher plant", "lobby": "entrance poster sign exit_sign extinguisher reception sofa low_table plant bench", "electrical_room": "electric_box",
    "exam_hall": "board clock exam_desk fan teacher_desk", "guest_room": "curtain poster air_conditioner double_bed low_table plant sofa wardrobe", "gym": "plant treadmill weights", "hostel_room": "curtain poster bed fan study_desk wardrobe",
    "lecture_hall": "board poster air_conditioner lectern lecture_seat", "library": "poster air_conditioner plant reading_table shelf", "lift": "cabin liftdoor", "office": "curtain poster air_conditioner office_desk plant shelf",
    "seminar_room": "board curtain poster air_conditioner clock exam_desk green_chair", "server_room": "air_conditioner server_rack", "sports_court": "basket bench", "stairs": "stairs", "storage_room": "store_shelf", "study_room": "curtain poster plant round_table sofa",
    "washroom": "basin toilet", "wet_lab": "board poster clock lab_bench lab_cupboard",
}
_THERE = {(what if what in ("board", "curtain", "poster", "sign", "entrance", "cabin", "liftdoor", "stairs") else f"thing:{what}"): frozenset(k for k, all_ in IN_ROOMS.items() if what in all_.split()) for line in IN_ROOMS.values() for what in line.split()}

# how people call what can be changed. The longest name that fits counts, so "lift door" is not a door
PARTS: Dict[str, Tuple[str, ...]] = {
    r"windows?": ("window",), r"window frames?": ("window",), r"curtains?|drapes": ("curtain",), r"ceilings?": ("ceiling",), r"skirting(?: boards?)?|base ?boards?": ("skirting",), r"lamps?|lights?|lighting|ceiling (?:lamps?|lights?)": ("lamp",),
    r"doors?": ("door",), r"entrances?(?! hall)|main doors?|front doors?|entrance doors?": ("entrance",), r"(?:lift|elevator) doors?|doors? of the (?:lift|elevator)s?": ("liftdoor",), r"inside of the (?:lift|elevator)s?|(?:lift|elevator) cabins?": ("cabin",),
    r"stairs|steps|staircases?": ("stairs",), r"posters?|pictures? on the walls?": ("poster",), r"(?:door|room) signs?|signs?": ("sign",), r"(?:black|white|chalk)?boards?": ("board",), r"walls?": ("wall",), r"floors?|flooring|floor covering": ("floor",),
    r"(?:lower|bottom) (?:part|half) of the walls?|lower walls?": ("wall",), r"outside walls?|outer walls?|facades?|façades?|outside of the building|exterior": ("facade",), r"roofs?": ("roof",), r"(?:edges?|rims?) of the roof|parapets?": ("parapet",),
    r"(?:rain|water)? ?pipes?": ("pipe",), r"paths?|walkways?": ("path",), r"lawns?|ground outside|ground around the building|grass(?: outside)?|garden": ("lawn",), r"pavements?": ("apron",), r"flower ?beds?": ("bed",), r"hills?|mountains?": ("hills",),
    r"sky|weather": ("sky",), r"(?:chairs?|seats?|seating)": tuple(f"thing:{t}" for t in SEATS), r"(?:tables?|desks?)": tuple(f"thing:{t}" for t in TABLES if t not in ("counter", "reception", "lab_bench")),
    r"(?:shelf|shelves|book ?shel(?:f|ves)|book ?cases?)": ("thing:shelf",), r"trees?": ("thing:tree",), r"bush(?:es)?|shrubs?": ("thing:shrub",), r"flowers?": ("thing:flowers",), r"plants?|flower ?pots?": ("thing:plant",),
    r"lamp ?posts?|street ?lamps?|lamps? outside|lights? outside": ("thing:lamp",), r"benches outside|park bench(?:es)?": ("thing:park_bench",), r"bench(?:es)?": ("thing:bench",), r"solar panels?": ("thing:solar_panel",), r"(?:ceiling )?fans?": ("thing:fan",),
    r"clocks?": ("thing:clock",), r"air ?con(?:ditioner|ditioning)?s?|ac units?": ("thing:air_conditioner",), r"bins?|dust ?bins?|trash cans?": ("thing:bin",), r"bikes?|bicycles?|cycle stands?": ("thing:cycle_stand",), r"sofas?|couch(?:es)?": ("thing:sofa",),
    r"furniture": tuple(f"thing:{t}" for t in (*SEATS, *TABLES, *SOFT[:4], "shelf", "wardrobe", "store_shelf")),
}
for _name, _label in THINGS_THERE.items():
    _called = re.escape(_label.lower())
    PARTS.setdefault(rf"{_called}(?:e?s)?", (f"thing:{_name}",))
OUTSIDE = {"facade", "roof", "parapet", "pipe", "path", "lawn", "apron", "bed", "hills", "sky", "band", "roofhouse", "thing:tree", "thing:shrub", "thing:flowers", "thing:lamp", "thing:park_bench", "thing:solar_panel", "thing:cycle_stand", "thing:planter", "thing:water_tank", "thing:roof_vent", "thing:outdoor_unit", "thing:grass_tuft", "entrance"}
_NOUN = re.compile(rf"\b(?:{'|'.join(sorted((f'(?:{n})' for n in PARTS), key=len, reverse=True))})\b", re.IGNORECASE)
MATERIALS = {
    "brick": r"bricks?", "stone": r"stones?", "marble": r"marble", "concrete": r"concrete", "panels": r"wood(?:en)? panel(?:s|l?ing)?|panel(?:s|l?ing)", "planks": r"planks|boards of wood", "wood": r"wood(?:en)?|timber", "tiles": r"tiles?|tiled", "small_tiles": r"small tiles",
    "plaster": r"plaster(?:ed)?", "paint": r"paint", "stripes": r"stripes|striped", "metal": r"metal|steel|iron", "mirror": r"mirrors?|mirrored", "glass": r"glass", "cloth": r"cloth|fabric|leather", "gloss": r"shiny|glossy", "matt": r"matt?e?", "chrome": r"chrome",
    "red_carpet": r"red carpet", "carpet": r"(?:blue )?carpet", "terrazzo": r"terrazzo", "vinyl": r"vinyl", "rubber": r"rubber", "sand": r"sand|desert", "gravel": r"gravel|pebbles", "grass": r"grass|green roof", "paving": r"paving(?: stones)?|cobbles?", "soil": r"soil|earth",
}
SHADES = {  # (dark, light) of a material that people call so. What is not here is said, and not guessed
    "wood": ("#5b3a22", "#d8b98c"), "planks": ("#5b3a22", "#d8b98c"), "panels": ("#5b3a22", "#d8b98c"), "brick": ("#6e3b2e", "#c98f72"), "stone": ("#5d6064", "#d8d5cd"), "concrete": ("#5d6064", "#d3d3cf"),
    "marble": ("#3a3d42", "#ece9e2"), "metal": ("#4a4f55", "#cdd2d7"), "tiles": ("#565b61", "#e9eaea"), "small_tiles": ("#565b61", "#e9eaea"),
}
_KINDS = {"lamp": {"round": r"round", "tube": r"tubes?|neon", "pendant": r"hanging|pendants?", "spots": r"spots?|spotlights?", "panel": r"panels?|flat"}, "door": {"glass": r"glass", "plain": r"plain|smooth", "stairs": r"small windows?", "room": r"panel(?:l?ed)?s?"},
          "board": {"chalk": r"chalk|black ?boards?", "marker": r"marker|white ?boards?", "slide": r"slides?", "none": r"empty|blank|clean"}, "sky": {"night": r"nights?(?: ?time)?|dark outside", "evening": r"evening|sunset|dusk", "morning": r"morning|sunrise|dawn", "cloudy": r"cloudy|grey|overcast|rainy", "day": r"day(?: ?time| ?light)?|sunny|noon"}}
_SIDES = {"N": r"back|north(?:ern)?", "E": r"right|east(?:ern)?", "S": r"front|south(?:ern)?", "W": r"left|west(?:ern)?"}
_MUCH = {"a little": 0.12, "a bit": 0.12, "slightly": 0.12, "a lot": 0.8, "much": 0.6, "far": 0.8, "way": 0.6}
_FLOORS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "ground": 1, "top": 0}


class Size(NamedTuple):
    key: str  # wide, high, deep, size, low or up
    much: float  # 1.35: so many times as much, or metres if `metres`
    metres: bool = False


def _times(text: str) -> float:
    if m := re.search(r"\b(\d+(?:[.,]\d+)?) ?(?:times|x)\b", text):
        return float(m[1].replace(",", "."))
    if re.search(r"\b(?:twice|double)\b", text):
        return 2
    if re.search(r"\bhalf (?:as|the)\b", text):
        return 0.5
    if m := re.search(r"\b(\d+) ?(?:%|per ?cent)", text):
        return 1 + int(m[1]) / 100
    return 1 + next((much for word, much in _MUCH.items() if re.search(rf"\b{word}\b", text)), 0.35)


def _size(text: str) -> Optional[Size]:
    """'wider', 'twice as tall', '2.5 m wide', 'smaller'."""
    if m := re.search(r"\b(\d+(?:[.,]\d+)?) ?(m|metres?|meters?|cm|centimetres?|centimeters?) (wide|high|tall|above the floor)\b", text):
        return Size({"wide": "wide", "high": "high", "tall": "high"}.get(m[3], "low"), float(m[1].replace(",", ".")) / (100 if m[2].startswith("c") else 1), True)
    k = _times(text)
    for key, more, less in (("wide", r"wider|broader|(?:times|twice|as) as wide|as wide", r"narrower|slimmer"), ("high", r"taller|(?:times|twice) as (?:tall|high)|as tall", r"shorter"), ("deep", r"deeper", r"less deep"),
                            ("up", r"higher(?: up)?|raise", r"lower(?: down)?"), ("size", r"bigger|larger|enlarge|huge|giant|as (?:big|large)|double|\d+ ?% more", r"smaller|shrink|tiny")):
        if re.search(rf"\b(?:{less})\b", text):
            return Size(key, k if k < 1 else 1 / k)
        if re.search(rf"\b(?:{more})\b", text):
            return Size(key, k)
    return None


def _material(text: str) -> str:
    return next((k for k in sorted(MATERIALS, key=lambda k: -len(MATERIALS[k])) if re.search(rf"\b(?:{MATERIALS[k]})\b", text)), "")


def step(clause: str, colour_of: Any) -> Optional[Step]:
    """
    {"do": "part", "what": [kinds], "where": words, "set": {...}} or None if the sentence is about something else. "set" holds what is not said in numbers of the
    table yet, like "wider". The paint of whole rooms stays with interior_words.py: it was there before.
    """
    low = " ".join(clause.casefold().split()).strip(" .!")
    if re.search(r"[\"“”]|https?:|\b(?:when|whenever|if|logo|video|film)\b", low):
        return None
    if m := re.fullmatch(r"(?:please )?(?:make|let|set|turn|change|have|show)(?: it| the sky| the time| the weather| the light outside)?(?: be| to| into)? ?(?:the |a |an )?(.+?)(?: outside| sky)?", low):
        for option, called in _KINDS["sky"].items():
            if re.fullmatch(called, m[1]):
                return {"do": "part", "what": ["sky"], "where": "", "set": {"as": option}, "said": low}
    verb = re.match(r"(?:please )?(paint|colou?r|make|turn|change|give|set|put|replace|swap|remove|delete|take away|take out|take down|take|hide|bring back|restore|reset|open|close|shut|draw|raise|lower|enlarge|shrink|widen|dim|brighten|cover|lay|let|use|have|hang|i want|double)\b", low)
    if not verb:
        return None
    does, rest = verb[1], low[verb.end():].strip()
    other = ""
    if does in ("replace", "swap") or does in ("turn", "change", "make") and " into " in rest:
        m = re.match(r"(.+?) (?:with|by|for|into) (.+)", rest)
        if not m:
            return None
        rest, other = m[1], m[2]
    if does == "give" and (m := re.match(r"(.+?) (?:a |an |new )?((?:\w+ ){0,3}\w+)$", rest)) and not _NOUN.match(re.sub(r"^(?:all |every |the |each |our )+", "", rest)):
        if noun := _last(_NOUN, m[2]):  # "give the library wooden walls"
            rest = f"{m[2][noun.start():]} in {rest[:len(rest) - len(m[2])].strip()} {m[2][:noun.start()]}"
    nouns = list(_NOUN.finditer(rest))
    if not nouns:
        return None
    first = nouns[0]
    if does in ("put", "lay") or does == "hang" and not re.search(r"\b(?:higher|lower)\b", rest):  # "put bricks on the walls" is one of ours, "put a plant in the hall" is not
        on = re.fullmatch(r"(.+?) (?:on|over|onto) (?:the |all |every |our )*(.+)", rest)
        if not on or not _material(on[1]) or not (surface := _NOUN.match(on[2])) or _parts(surface[0], on[2])[:1] not in (["wall"], ["floor"], ["roof"], ["facade"], ["ceiling"], ["path"], ["lawn"]):
            return None
        first = next(n for n in nouns if n.start() >= rest.index(on[2], len(on[1])))
        rest, first = f"{on[2]} | {on[1]}", _NOUN.match(on[2]) or first
    what = _parts(first[0], rest)
    if not what:
        return None
    before, after = rest[:first.start()], rest[first.end():]
    code = re.search(r"#[0-9a-f]{6}\b", low)
    colour = code[0] if code and does not in ("remove", "delete", "hide") else colour_of(re.sub(r"\bred carpet\b", "", f"{rest} {other}")) if does not in ("remove", "delete", "hide") else ""
    material, size = _material(re.sub(r"\bgreen (?=roof)", "", before + " | " + after) if not other else other), _size(low)
    new: Dict[str, Any] = {}
    shade, unknown = _shade(low, material) if not colour else ("", "")
    colour = colour or shade
    kind = what[0].partition(":")[0]
    if does in ("remove", "delete", "take away", "take out", "take down", "take", "hide"):
        new["gone"] = True
    elif does in ("bring back", "restore"):
        new["gone"] = None
    elif does == "reset":
        new["reset"] = True
    elif other:
        if found := next((t for t in THINGS_THERE if (n := _parts(other, other)) and f"thing:{t}" == n[0]), ""):
            new["as"] = found
    if kind == "curtain" and does in ("open", "close", "shut", "draw"):
        new["shut"] = 0.0 if does == "open" else 1.0
    if kind in _KINDS and kind != "sky" and (found := next((o for o, called in _KINDS[kind].items() if re.search(rf"\b(?:{called})\b", f"{before} {after} {other}")), "")):
        new["as"] = found
        material = "" if found == "glass" else material
    if kind == "lamp" and (m := re.search(r"\b(brighter|brighten|dimmer|dim|darker|softer)\b", low)):
        new["bright"] = Size("bright", 1.4 if m[1].startswith("bright") else 0.6)
    if colour:
        new["lower" if re.search(r"\b(?:lower|bottom)\b", first[0]) and kind == "wall" else "color"] = colour
    if material:
        new["surface"] = material
    if size or does in ("enlarge", "shrink", "widen", "raise", "lower", "double"):
        size = size or Size({"widen": "wide", "raise": "up", "lower": "up"}.get(does, "size"), {"shrink": 0.7, "lower": 0.7, "double": 2.0}.get(does, 1.35))
        new[size.key] = size
    if not new or kind == "wall" and set(new) <= {"color", "lower"} or kind == "floor" and set(new) == {"surface"} and material in ("tiles", "small_tiles", "wood", "carpet", "red_carpet", "vinyl", "rubber", "terrazzo"):
        return None  # painting a room and choosing its floor is there already
    return {"do": "part", "what": what, "where": _where(before, after), "all": bool(re.search(r"\b(?:all|every|each|whole)\b", rest)), "set": new, "same": bool(re.search(r"\b(?:all|every|each|whole)\b", rest)), "unknown": unknown, "said": first[0], "text": rest, "lead": re.sub(r"\b(?:all|every|each|the|our|of)\b", " ", before).strip()}


def _last(pattern: "re.Pattern[str]", text: str) -> Optional["re.Match[str]"]:
    found = list(pattern.finditer(text))
    return found[-1] if found else None


def _parts(name: str, rest: str) -> List[str]:
    """The kinds of parts that are called like this, the most exact name first."""
    name = re.sub(r"^(?:the |a |an |all |some )+", "", name.strip())
    fits = [(len(called), kinds) for called, kinds in PARTS.items() if re.fullmatch(called, name, re.IGNORECASE)]
    if not fits:
        return []
    exact = next((kinds for called, kinds in PARTS.items() if re.fullmatch(called, name) and len(kinds) == 1), None) if " " in name or not re.fullmatch(r"(?:desk|table|chair|seat)s?", name) else None
    kinds = exact or fits[0][1]
    if kinds == ("wall",) and re.search(r"\boutside\b|\bouter\b|\bof the building\b", rest):
        kinds = ("facade",)
    if kinds == ("lamp",) and re.search(r"\boutside\b", rest):
        kinds = ("thing:lamp",)
    return list(kinds)


def _where(before: str, after: str) -> str:
    text = f"{after} | {before}"
    if m := re.search(r"\b(?:in|on|of|at|inside) ((?:the |all |every |each |our )*[^|]+?)(?= (?:to|with|into|twice|\d+(?:[.,]\d+)? ?(?:m|cm|%|times|x)\b|a (?:little|bit|lot)|much|wider|bigger|larger|smaller|taller|higher|lower|narrower|brighter|dimmer|red|blue|green|white|black|grey|gray|yellow|orange|pink|purple|brown|beige|cream|navy|turquoise|light|dark|wood\w*|brick\w*|marble|stone|glass|metal|round|hanging|#)\b| \||$)", text):
        return m[1].strip()
    if re.search(r"\b(?:here|this room)\b", text):
        return "here"
    return ""


def _shade(text: str, material: str) -> Tuple[str, str]:
    """(colour, what is not known) for "dark wood". Both are empty if nobody has said how dark it should be."""
    m = re.search(rf"\b(dark|light|pale|bright)(?:er)? (?:{MATERIALS[material]})\b", text) if material else None
    if not m:
        return "", ""
    known = SHADES.get(material)
    return (known[0 if m[1] == "dark" else 1], "") if known else ("", f"I do not know how {m[0]} looks. Say a colour as well")


# ---- from a step to the draft --------------------------------------------------------------------------------------------------------------
def places(what: str, said: Mapping[str, Any], find: Any) -> Tuple[List[str], str]:
    """Where a wish counts: ["floor:2"] and how to say it. Empty if there is no such place."""
    where = str(said.get("where") or "")
    if not where and (lead := str(said.get("lead") or "")) and what not in OUTSIDE and find.place(lead):
        where = f"every {lead}" if said.get("all") else lead  # "the library windows"
    text = f"{where} {said.get('text') or ''}"
    if what in ("sky", "lawn", "apron", "hills"):
        return ["building"], ""
    if what in OUTSIDE or what == "window":
        for side, called in _SIDES.items():
            if re.search(rf"\b(?:{called}) (?:side|wall|front)\b|\b(?:in the|at the|on the) (?:{called})$", text):
                return [f"side:{side}"], f" on the {called.split('|')[0]} side"
    m = re.search(r"\bfloor (\d+)\b|\b(first|second|third|fourth|fifth|ground|top) floor\b", text)
    floors = max((int(p["floor"]) for p in find.parts), default=1)
    floor = (int(m[1]) if m[1] else _FLOORS[m[2]] or floors) if m else 0
    if floor > floors:
        return [], f"there is no floor {floor} in this building"
    room = re.sub(r"\b(?:on |of |in )?(?:the )?(?:floor \d+|(?:ground|first|second|third|fourth|fifth|top) floor)\b", "", where).strip()
    if what in OUTSIDE or re.fullmatch(r"(?:the |whole |entire |our )*(?:building|house|everywhere|every room|all rooms)?", room):
        if floor and not what.startswith("thing:tree"):
            return [f"floor:{floor}"], f" on floor {floor}"
        if room or said.get("all") or what in OUTSIDE or not find.here:
            return ["building"], "" if what in OUTSIDE else " in the whole building"
        return [f"room:{find.here['id']}"], f" in {find.place('here').said}"
    found = find.place(f"{room} on floor {floor}" if floor else room)
    if not found:
        return [], f"there is no room called '{room[:60]}' in this building"
    if found.rule.startswith("kind:"):
        return [found.rule], f" in {found.said}"
    many = re.search(r"\b(?:all|every|each)\b", room) or re.search(r"(?:rooms|halls|labs|offices|corridors|libraries)$", room)
    parts = found.parts[:MOST_PLACES] if many else found.parts[:1]
    return [f"room:{p['id']}" for p in parts], f" in {found.said}{f' on floor {floor}' if floor and many else ''}"


def _within(outer: str, inner: Mapping[str, Any], parts: Mapping[str, Mapping[str, Any]]) -> bool:
    """Whether a change was about something that a newer and wider wish is about as well."""
    if outer in ("building", inner["where"]):
        return True
    kind, _, name = inner["where"].partition(":")
    part = parts.get(name.partition(".")[0]) if kind in ("room", "one") else None
    way, _, said = outer.partition(":")
    return bool(part) and {"room": part["id"], "floor": str(part["floor"]), "kind": part["kind"]}.get(way) == said  # type: ignore[index]


def take(draft: Dict[str, Any], said: Mapping[str, Any], find: Any, colours: Mapping[str, str]) -> Tuple[str, str]:
    """Changes the draft. Gives (what was done, what was not). `colours`: the names of colours."""
    parts = {p["id"]: p for p in find.parts}
    given = said.get("what")
    kinds = [str(w) for w in (given if isinstance(given, list) else [given])]
    wanted: Mapping[str, Any] = dict(said["set"]) if isinstance(said.get("set"), Mapping) else {}
    looks: List[Dict[str, Any]] = [{**one, "set": dict(one["set"])} for one in draft.get("looks") or []]
    done, told, missing, kept = False, "", "", False
    news: Dict[str, Any] = {}
    for what in kinds:
        table = kind_of(what)["set"]
        at, name = places(what, said, find)
        if not at:
            missing = name
            continue
        if what in _THERE or what.startswith("thing:") and what not in OUTSIDE:
            rooms = _THERE.get(what, frozenset())
            if at[0].startswith("room:") and not said.get("where") and not said.get("all") and parts[at[0][5:]]["kind"] not in rooms and what in ("stairs", "cabin", "liftdoor", "entrance"):
                at, name = ["building"], ""  # said in a classroom, "the stairs" are those of the building
            at = [where for where in at if _kinds_at(where, find) & rooms]
            if not at:
                called = str(said.get("said") or kind_of(what)["label"].lower())
                missing = missing or f"there {'are' if called.endswith('s') else 'is'} no {called}{name}"
                continue
        new: Dict[str, Any] = {}
        for key, value in wanted.items():
            key, value = _fit(what, str(key), value, table)
            if key in table or key == "reset":
                new[key] = value
        if what.startswith("thing:") and what[6:] in CHAIRS_IN and re.fullmatch(r"(?:chairs?|seats?|seating)", str(said.get("said") or "")):
            continue
        if not new:
            missing = missing or f"{kind_of(what)['label'].lower()}: this cannot be changed there. {kind_of(what).get('plan', '')}".strip()
            continue
        for where in at:
            mine = next((one for one in looks if one["what"] == what and one["where"] == where), None)
            mine = mine or {"what": what, "where": where, "set": {}}
            for key, value in new.items():
                if key == "reset":
                    looks = [one for one in looks if not (one["what"] == what and _within(where, one, parts))]
                    mine["set"] = {}
                    continue
                now = mine["set"].get(key)
                for one in looks:
                    if one["what"] == what and one is not mine and key in one["set"] and _within(where, one, parts):
                        if said.get("same"):  # "all windows": then it is all of them
                            one["set"].pop(key)
                        else:
                            kept = True
                if value is None:
                    mine["set"].pop(key, None)
                    if key == "gone" and any(one["what"] == what and one is not mine and one["set"].get("gone") and _within(one["where"], mine, parts) for one in looks):
                        mine["set"][key] = False  # more than these were taken away, and the others stay away
                else:
                    mine["set"][key] = _worked_out(key, value, now, table[key])
            if mine not in looks:
                looks.append(mine)
        done, told, news = True, told or name, news or {k: next((one["set"].get(k) for one in looks if one["what"] == what and one["where"] == at[0]), None) for k in new if k in table}
        news = {k: (table[k], v) if not isinstance(v, tuple) else v for k, v in news.items()}
    if re.fullmatch(r"(?:chairs?|seats?|seating)", str(said.get("said") or "")):
        at, name = places("thing:chair", said, find)
        if not isinstance(wanted.get("color"), str):
            if at and any(_kinds_at(where, find) & _THERE[f"thing:{what}"] for what in CHAIRS_IN for where in at):
                missing = f"the chairs{name} come with their desks, so only their colour can be changed apart from those"
            at = []
        for what, seat in CHAIRS_IN.items():
            for where in at:
                if not _kinds_at(where, find) & _THERE[f"thing:{what}"]:
                    continue
                done, told = True, told or name
                mine = next((one for one in looks if one["what"] == f"thing:{what}" and one["where"] == where), None)
                if not mine:
                    mine = {"what": f"thing:{what}", "where": where, "set": {}}
                    looks.append(mine)
                mine["set"]["colors"] = {**(mine["set"].get("colors") or {}), seat: wanted["color"]}
    draft["looks"] = [one for one in looks if one["set"]]
    if not done:
        return "", missing or "this cannot be changed"
    label = str(said.get("said") if kinds != ["sky"] else "the sky")
    label = label if label.startswith("the ") else f"the {label}"
    keep = ". Some have a setting of their own and keep it" if kept else ""
    if wanted.get("gone") is True or "gone" in wanted or wanted.get("reset"):
        how = "taken away" if wanted.get("gone") is True else "back" if "gone" in wanted else "as at first"
        return f"{label}{told} {'are' if label.endswith('s') else 'is'} {how}{keep}", ""
    now_is = ", ".join(_told(spec, value, colours) for spec, value in news.values()) or "in another colour"
    return f"{label}{told}: {now_is}{keep}", str(said.get("unknown") or "")


def _told(spec: Mapping[str, Any], value: Any, colours: Mapping[str, str]) -> str:
    label = str(spec["label"]).lower()
    if spec["is"] == "number":
        return f"{label} {value:g}{' ' if spec['unit'] else ''}{spec['unit']}"
    if spec["is"] == "colour":
        names = {**{code: f"{('dark', 'light')[n]} {material.replace('_', ' ')}" for material, codes in reversed(SHADES.items()) for n, code in enumerate(codes)}, **{code: name for name, code in reversed(colours.items())}}
        return f"{label} {names.get(value, value)}"
    return f"{label} {spec['options'][value].lower()}" if spec["is"] == "choice" and value in spec["options"] else f"{label} {value}"


def _kinds_at(where: str, find: Any) -> "set[str]":
    kind, _, name = where.partition(":")
    return {p["kind"] for p in find.parts if kind in ("building", "side") or kind == "room" and p["id"] == name or kind == "floor" and str(p["floor"]) == name or kind == "kind" and p["kind"] == name}


def _fit(what: str, key: str, value: Any, table: Mapping[str, Any]) -> Tuple[str, Any]:
    """The same wish with the names that this kind of part has for it."""
    if key == "surface" and isinstance(value, str) and "surface" in table:
        options = table["surface"].get("options", STUFF)
        if what == "floor" and value in FLOORS_OF:
            return key, value
        for other in (value, {"wood": "panels", "panels": "wood", "planks": "wood", "metal": "metal", "tiles": "tiles"}.get(value, value), {"wood": "planks", "stone": "concrete"}.get(value, value)):
            if other in options:
                return key, other
        return "", None
    if isinstance(value, Size):
        if key == "up" and "up" not in table:
            key = "low" if "low" in table else "high"
        if key == "high" and "high" not in table or key == "wide" and "wide" not in table or key == "size" and "size" not in table:
            key = "size" if "size" in table else "high" if "high" in table else key
        if value.metres and table.get(key, {}).get("unit") != "m":
            return "", None  # how large a chair is in metres is not known here
        return key, value._replace(key=key)
    if key == "as" and not isinstance(value, str) or key == "as" and value not in table.get("as", {}).get("options", {}):
        return "", None
    return key, value


def _worked_out(key: str, value: Any, now: Any, spec: Mapping[str, Any]) -> Any:
    if not isinstance(value, Size):
        return value
    start = now if isinstance(now, (int, float)) else spec["start"]
    if value.metres:
        new = value.much
    elif spec["unit"] == "×" or start:
        new = start * value.much
    else:
        new = start + (0.25 if value.much > 1 else -0.25)  # higher or lower than nothing: a hand's width more
    if value.metres:
        return round(max(spec["low"], min(spec["high"], new)), 2)
    step = spec["step"]  # a number that the slider has as well, and never the one from before
    many = round((new - start) / step) or (1 if new > start else -1)
    new = spec["low"] + round((start - spec["low"]) / step + many) * step
    return round(max(spec["low"], min(spec["high"], new)), 3)


def from_model(given: Mapping[str, Any]) -> Step:
    """What a language model has written as a step, with nothing in it but what the table knows. Its numbers are checked with the whole draft."""
    names = given.get("what") if isinstance(given.get("what"), list) else [given.get("what")]
    what = [w for name in names[:8] for w in ([str(name)] if _known(str(name)) else _parts(str(name).casefold(), ""))]  # type: ignore[index]
    new = {str(k): v for k, v in (given.get("set") if isinstance(given.get("set"), Mapping) else {}).items() if isinstance(v, (str, int, float, bool)) or v is None}  # type: ignore[union-attr]
    return {"do": "part", "what": what, "where": str(given.get("where") or ""), "all": True, "set": new, "said": str(names[0] if names else "part")[:40]}


def _known(what: str) -> bool:
    try:
        return bool(kind_of(what))
    except ValueError:
        return False


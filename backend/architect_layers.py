"""
What the layers of an architect's drawing are: walls, windows, cold water, drainage, lamps ... A drawing has a name or at least a colour for each of them.

Two things come from here. SYSTEMS says what each kind is and where such a thing usually is, because a flat drawing seldom says how high a pipe runs: whatever is
taken from this list and not from the drawing is shown as "assumed". And guess() says which kind a layer is, from its name, as drawing offices write them
(the American standard "P-DOMW-COLD", or plain words in some languages). What it does not know stays "unknown", lies flat on the floor as it was drawn, and a person says what it is.

Only text and numbers in and out. Nothing here is a rule of building: nobody should build or drill by it.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, NamedTuple, Optional, Tuple


class System(NamedTuple):
    title: str
    group: str  # building, water, electricity, air or other
    how: str  # how it is raised: wall, glass, door, column, stairs, furniture, name, hidden, flat, pipe, wire, duct
    color: str
    height: float = 0.0  # metres above the floor, or below the ceiling if it is negative and `under` is False
    size: float = 0.0  # millimetres across
    under: bool = False  # below the floor: `height` is negative and counts from the floor


SYSTEMS: Dict[str, System] = {
    "walls": System("Walls", "building", "wall", "#e8e2d6"), "columns": System("Columns", "building", "column", "#b9b4aa"), "windows": System("Windows", "building", "glass", "#9cc7dd"), "doors": System("Doors", "building", "door", "#b98a5a"),
    "stairs": System("Stairs", "building", "stairs", "#c9c2b6"), "furniture": System("Furniture", "building", "furniture", "#a8b3bd"), "names": System("Names of rooms", "building", "name", "#334155"), "floor": System("Lines on the floor", "building", "flat", "#8b95a1"),
    "cold_water": System("Cold water", "water", "pipe", "#2f7de1", -0.35, 25), "hot_water": System("Hot water", "water", "pipe", "#e0453a", -0.45, 20), "drainage": System("Drainage", "water", "pipe", "#8a5a2b", -0.15, 110, True),
    "vent": System("Ventilation of the drains", "water", "pipe", "#b06fd0", -0.25, 50), "rain": System("Rainwater", "water", "pipe", "#2e9e6b", -0.4, 110, True), "gas": System("Gas", "water", "pipe", "#e3b719", -0.55, 25),
    "fire": System("Water for fire fighting", "water", "pipe", "#b3122a", -0.25, 40), "heating": System("Heating and cooling", "water", "pipe", "#e88a2c", -0.5, 32), "fixtures": System("Basins, toilets and the like", "water", "flat", "#64748b"),
    "power": System("Power and sockets", "electricity", "wire", "#f07f13", -0.15, 20), "lighting": System("Lighting", "electricity", "wire", "#d9b800", -0.08, 20), "data": System("Data and telephone", "electricity", "wire", "#13a3a8", -0.2, 20),
    "alarm": System("Alarm and cameras", "electricity", "wire", "#d6336c", -0.12, 20), "air": System("Air ducts", "air", "duct", "#7f93a8", -0.5, 300),
    "measures": System("Measures, axes and frames", "other", "hidden", "#94a3b8"), "unknown": System("Not known yet", "other", "flat", "#a21caf"),
}
LINES_WITH_SIZE = frozenset(key for key, s in SYSTEMS.items() if s.how in ("pipe", "wire", "duct"))
STOREY = 3.2  # from floor to floor, if nobody says it
DOOR_HIGH, SILL, HEAD, TABLE = 2.1, 0.9, 2.1, 0.75

# ---- which kind a layer is ----------------------------------------------------------------------------------------------------------------------------
# The first that fits counts. Each is looked for in the name of the layer with everything but letters and numbers as a space: " p domw cold ".
_RULES: Tuple[Tuple[str, str], ...] = (
    ("measures", r"\b(dims?\w*|dimension\w*|defpoints|grid|axis|axes|cent(er|re) ?lines?|title ?block|border|frame|viewport|ttlb|nplt|hatch\w*|patt\w*|bema(ss|ß)ung|cotes?|cotas?|achsen?|schraffur)\b"),
    ("vent", r"\b(vent ?(pipe|stack|line)s?|svp)\b|\bp vent\b|\bsanr vent\b"),
    ("hot_water", r"\b(hot\w*|hws?|hwr|dhws?|warmwasser|eau chaude|ecs|agua caliente|acs)\b"),
    ("fire", r"\b(sprn|sprink\w*|hydrant\w*|fire ?(water|fighting|main|pipe|line|hose|suppression)\w*|f (prot|sprn|hydr)|wet riser|l(ö|oe)schwasser|incendie|incendios)\b"),
    ("rain", r"\b(strm|storm\w*|rain\w*|rwp|rwdp|swd|regen\w*|eaux? pluviales?|pluvial\w*)\b"),
    ("drainage", r"\b(sanr|ssw?r|sewer\w*|sewage|drain\w*|waste\w*|soil\w*|sani(tary)? ?(pipe|line|drain)?s?|swp|wwp|nala|nali|abwasser|schmutzwasser|evacuations?|eaux? us(é|e)es?|desag(ü|u)es?|saneamiento|plumbing waste)\b"),
    ("cold_water", r"\b(domw|cold\w*|cws?|cwp|potable|water ?(supply|line|pipe|main|lines|pipes)|dcws?|p (watr|wtr|water)|kaltwasser|trinkwasser|eau froide|agua fr(í|i)a|pani)\b"),
    ("gas", r"\b(ngas|lpg|png|gas ?(pipe|line)?s?|erdgas|gaz)\b"), ("heating", r"\b(heat\w*|radiator\w*|chilled|chw[sr]?|hydronic|heizung\w*|chauffage|calefacci(ó|o)n|underfloor)\b"),
    ("air", r"\b(duct\w*|hvac|ahu|m (sup|supp|rett|ret|exhs|exh)|air ?(con\w*|supply|return|duct)|diffuser\w*|l(ü|ue)ftung\w*|ventilation|climatisation|ductos?)\b"),
    ("alarm", r"\b(alrm|alarm\w*|cctv|camera\w*|security|smoke|detector\w*|e (fire|secu|safe)|f (alrm|alarm)|brandmeld\w*)\b"),
    ("data", r"\b(data|comm?s?|tele\w*|phone\w*|lan|network|wi ?fi|cat ?[5-8]\w?|fib(er|re)|t (data|comm|cabl|jack)|tv|edv|antenna)\b"),
    ("lighting", r"\b(lite|lites|light\w*|lamps?|luminaires?|ltg|switch\w*|beleuchtung|licht\w*|(é|e)clairage|iluminaci(ó|o)n|alumbrado)\b"),
    ("power", r"\b(powr|power\w*|sockets?|outlets?|receptacle\w*|elec\w*|wiring|wires?|cables?|conduits?|circ|circuit\w*|e (cabl|cond|wire|feed|pnls|eqpm)|strom\w*|steckdosen?|elektro\w*|prises?|enchufes?|tomas?|(é|e)lectri\w*)\b"),
    ("fixtures", r"\b(fixt\w*|fixtures?|sanitary ?(ware|fixtures?|fittings?)|toilets?|basins?|wc|p (fixt|eqpm)|sanit(ä|ae)r\w*)\b"),
    ("windows", r"\b(glaz\w*|glass|windows?|wndw|win|fenster|fen(ê|e)tres?|ventanas?|curtain ?wall)\b"), ("doors", r"\b(doors?|t(ü|ue)r(en)?|portes?|puertas?)\b"),
    ("stairs", r"\b(strs?|stairs?\w*|steps?|ramps?|treppen?|escaliers?|escaleras?|evtr|elevators?|lifts?)\b"), ("columns", r"\b(cols?|columns?|pillars?|st(ü|ue)tzen?|poteaux?|pilares?|s cols)\b"),
    ("furniture", r"\b(furn\w*|equip\w*|eqpm|casework|cabinets?|desks?|m(ö|oe)bel|meubles?|muebles?|millwork)\b"), ("names", r"\b(anno|text\w*|txt|room ?(names?|tags?|numbers?)|rooms?|iden|labels?|notes?|legend\w*|beschriftung|raum\w*|textes?|textos?)\b"),
    ("walls", r"\b(walls?\w*|prtn|partitions?|brick\w*|masonry|mauer\w*|w(a|ä|ae)nde?|murs?|cloisons?|muros?|paredes?|tabiques?|diwar|deewar)\b"), ("floor", r"\b(flor|floor\w*|slab|ceiling|clng|roof|paving|outline|boden|sols?|suelos?)\b"),
)
_COMPILED = tuple((key, re.compile(pattern)) for key, pattern in _RULES)


def _plain(name: str) -> str:
    last = re.split(r"\$\d+\$|\|", name)[-1]  # a drawing that was put into this one: "site$0$A-WALL"
    last = re.sub(r"(?<=[a-zäöüé])(?=[A-Z])", " ", last)  # ColdWater
    return " ".join(re.sub(r"[\W_]+", " ", last).lower().split())


def guess(name: str) -> str:
    """The kind of a layer with this name, or "unknown"."""
    plain = _plain(name)
    return next((key for key, pattern in _COMPILED if pattern.search(plain)), "unknown") if plain else "unknown"


# ---- single things ------------------------------------------------------------------------------------------------------------------------------------
class Thing(NamedTuple):
    title: str
    height: Optional[float]  # above the floor; None: at the ceiling
    upright: bool = False  # a pipe that goes up through the whole floor
    outlet: bool = False  # drains run down to it


THINGS: Tuple[Tuple[str, Thing], ...] = (
    (r"manhole|inspection|\bic\b|\bmh\b|chamber|sewer|septic|gull(e)?y", Thing("Manhole", -0.9, outlet=True)), (r"stack|\bswp\b|\bsvp\b|\brwp\b|down ?pipe", Thing("Down pipe", 0.0, upright=True, outlet=True)), (r"riser|shaft", Thing("Riser", 0.0, upright=True)),
    (r"trap|floor drain|\bfd\b|\bft\b|nahani", Thing("Floor drain", 0.0)), (r"\bwc\b|toilet|closet|\bewc\b|\biwc\b", Thing("Toilet", 0.2)), (r"urinal", Thing("Urinal", 0.6)), (r"basin|lavator|\bwhb\b|\bwb\b", Thing("Wash basin", 0.55)), (r"sink", Thing("Sink", 0.55)),
    (r"shower", Thing("Shower", 1.1)), (r"bath ?tub|\bbath\b", Thing("Bath", 0.5)), (r"geyser|heater|boiler", Thing("Water heater", 1.8)), (r"tank", Thing("Tank", 0.0)), (r"washing|dish ?wash", Thing("Washing machine", 0.6)), (r"valve|tap\b|cock", Thing("Valve", 1.0)),
    (r"switch ?board|\bdb\b|\bmdb\b|panel|distribution|consumer unit|meter", Thing("Distribution board", 1.5)), (r"switch|dimmer", Thing("Switch", 1.2)), (r"data|\brj ?45|telephone|\btel\b|\btv\b|\blan\b", Thing("Data socket", 0.3)),
    (r"socket|outlet|receptacle|plug|\bsso\b", Thing("Socket", 0.3)), (r"light|lamp|luminaire|downlight|tube|\bled\b|chandelier", Thing("Lamp", None)), (r"fan", Thing("Fan", None)), (r"smoke|detector|sprinkler", Thing("Detector", None)), (r"camera|cctv", Thing("Camera", 2.4)),
    (r"\bac\b|air ?con|split", Thing("Air conditioner", 2.2)), (r"diffuser|grille", Thing("Air outlet", None)), (r"radiator", Thing("Radiator", 0.3)), (r"pump", Thing("Pump", 0.0)),
)
_THINGS = tuple((re.compile(pattern), thing) for pattern, thing in THINGS)


def thing_of(name: str) -> Optional[Thing]:
    """What a symbol with this name is. Names of blocks look like "SOCKET_DOUBLE" or "P-Basin 600"."""
    plain = _plain(name)
    return next((thing for pattern, thing in _THINGS if pattern.search(plain)), None)


# ---- words beside a line ------------------------------------------------------------------------------------------------------------------------------
_SIGN = re.compile(r"%%[cC]|\\U\+2205|[\u2205\u2300\u00f8\u03a6\u03c6]")
_SIZE = re.compile(r"(?:Ø|\bDN|\bOD|\bNB|\bdia\.?)\s*(\d{2,4}(?:\.\d)?)(?!\s*(?:m|cm)\b)|\b(\d{2,4}(?:\.\d)?)\s*(?:mm)?\s*(?:Ø|dia\b|DN\b|NB\b|OD\b)|\b(\d{2,4})\s*mm\b(?!\s*(?:AFF|²|2\b|sq))", re.IGNORECASE)
_INCH = re.compile(r"(?:Ø\s*)?(?<![\d/.])(?:(\d)[\s-])?(\d{1,2})(?:/(\d{1,2}))?\s*(?:\"|''|″|inch\b|in\b\.?)", re.IGNORECASE)
_SLOPE = re.compile(r"\b1\s*(?::|in)\s*(\d{2,3})\b|(\d(?:\.\d+)?)\s*%", re.IGNORECASE)
_LEVEL = re.compile(r"(?:(?:\bAT|@|\bH\s*=|\bHT\.?|\bHEIGHT|\bLVL|\bLEVEL|\bIL|\bINV(?:ERT)?\.?|\bCL|\bBOP|\bFFL)\s*[:=]?\s*)([+\-±]?\s*\d+(?:\.\d+)?)\s*(mm|cm|m)?\b|([+\-±]\s*\d+(?:\.\d+)?)\s*(mm|cm|m)?\s*(?:A?FFL|AFF|ABOVE)", re.IGNORECASE)
_CABLE = re.compile(r"\b\d{1,2}\s*(?:C|CORE)?\s*[x×]\s*\d+(?:\.\d+)?\s*(?:mm|sq)|\bcat\s*[5-8]\w?\b|\b\d+(?:\.\d+)?\s*(?:sq\.?\s*mm|mm²|mm2)\b", re.IGNORECASE)


def said_beside(text: str) -> Dict[str, Any]:
    """What a word beside a pipe says: {"size": mm, "slope": how many metres for one metre down, "height": metres above the floor, "cable": ...}. {} if it is about something else."""
    plain = _SIGN.sub("Ø", text)
    out: Dict[str, Any] = {}
    if re.search(r"\b(scale|ma(ss|ß)stab|(é|e)chelle|escala)\b", plain, re.IGNORECASE):
        return out
    if cable := _CABLE.search(plain):
        out["cable"] = plain.strip()[:60]
    level = _LEVEL.search(plain)
    if level:
        number, unit = (level[1], level[2]) if level[1] else (level[3], level[4])
        value = float(re.sub(r"[\s+±]", "", number))
        metres = value * {"mm": 0.001, "cm": 0.01, "m": 1.0}[unit.lower()] if unit else value * 0.001 if abs(value) >= 20 else value
        if -6 <= metres <= 12:
            out["height"] = round(metres, 3)
    rest = plain if not level else plain[:level.start()] + " " + plain[level.end():]
    if slope := _SLOPE.search(rest):
        run = float(slope[1]) if slope[1] else 100 / float(slope[2]) if float(slope[2]) else 0
        if 5 <= run <= 500:
            out["slope"] = round(run, 1)
        rest = rest[:slope.start()] + " " + rest[slope.end():]
    if not cable:
        if size := _SIZE.search(rest):
            mm = float(next(v for v in size.groups() if v))
        elif inch := _INCH.search(rest):
            mm = 25.4 * (float(inch[1] or 0) + float(inch[2]) / float(inch[3] or 1)) if float(inch[3] or 1) else 0
        else:
            mm = 0
        if 6 <= mm <= 2000:
            out["size"] = round(mm, 1)
    return out


# ---- a drawing without names of layers: its legend -----------------------------------------------------------------------------------------------------
def from_legend(layers: List[Dict[str, Any]], words: Iterable[Tuple[str, float, float, float]]) -> List[Tuple[int, int, str, str]]:
    """
    [(number of a layer, number of its line, kind, the word)] where a word such as "Cold water" stands right beside a short, straight piece of line, as in the legend
    of a sheet. That piece is no pipe.
    """
    found: List[Tuple[int, int, str, str]] = []
    samples = []
    for n, layer in enumerate(layers):
        for k, line in enumerate(layer["lines"]):
            if len(line) == 4 and abs(line[1] - line[3]) < 0.02 * max(abs(line[0] - line[2]), 1e-9):
                samples.append((n, k, min(line[0], line[2]), max(line[0], line[2]), line[1]))
    for said, x, y, high in words:
        kind = guess(said)
        if kind in ("unknown", "names", "measures", "floor") or len(said) > 50:
            continue
        half = 0.3 * high * len(said)
        near = [(abs(x - half - right), n, k) for n, k, left, right, at in samples if abs(at - y) < 0.7 * high and -2 * high < x - half - right < 5 * high and high < right - left < 14 * high]
        if near:
            _, n, k = min(near)
            found.append((n, k, kind, said))
    return found

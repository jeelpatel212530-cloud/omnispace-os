"""
From an uploaded drawing to a plan that can be corrected: backend/plan_files.py finds the outlines of the rooms, the words in a drawing
or a language model that sees pictures says what they are, and here both become rooms in metres that share their walls.

What was guessed is marked ("unsure"), and nothing of it counts until a person has compared it with the drawing and published it
(backend/building_plans.py). A picture only goes to a model of the institution's own, unless the person allows a service outside
for this one drawing.
"""

from __future__ import annotations

import base64
import json
import math
import re
from time import monotonic
from typing import Any, Callable, Dict, Iterable, List, NamedTuple, Optional, Tuple

from backend import plan_geometry as geometry
from backend.plan_geometry import KINDS, SHAFTS, TITLES, WALKS, Layout
from backend.prompts import READ_DRAWING, READ_ROOMS

Box = Tuple[float, float, float, float]
UNITS = (1.0, 0.001, 0.01, 0.0254, 0.3048)  # metres in one step of a drawing: metres, millimetres, centimetres, inches, feet
USUAL_ROOM = 50.0  # square metres, half of a floor lies in rooms at least as large; the last thing to go by, when nothing says how large a drawing is
DOOR = 0.95  # metres; the usual door, when a drawing does not say how large it is
DOOR_AT_HOME, DOOR_OF_A_CLASS = 0.8, 1.0  # on 40 real plans of homes the middle one is 0.78; for schools there were no real plans to measure, so that is an estimate
SURELY_READ = 0.9  # of the names that were read at least that surely, nearly none was wrong (tests/plan_words_exam.py)
A_DOOR, A_BORDER = 3, 6  # the numbers of a door, and of two rooms that are open to each other, in backend/wall_model.py
SURE_BORDER = 0.3
SURE_DOOR = 0.6  # of the doors that were seen less surely, many are none
AT_THE_WALL = 0.7  # metres between a door that was seen and the wall it belongs to
ON_ONE_SHEET = 12  # rooms that a model sees at once
MOST_QUESTIONS = 12  # to a model for one file

_WORDS = [(kind, re.compile(rf"\b(?:{words})\b")) for kind, words in (
    # What another word in the same name would lead astray: a hall is no corridor when it is known what it is for.
    ("sports_court", r"(?:badminton|squash|table tennis|basket ?ball|volley ?ball) (?:hall|courts?|room)|indoor (?:stadium|games?|sports)"),
    ("auditorium", r"(?:assembly|multi ?-?purpose|convocation|exhibition|community|town|function) hall|(?:open air|amphi) ?theat(?:re|er)|oat"),
    ("office", r"training +(?:and )?placements?"), ("computer_lab", r"(?:cad|cam|gis|simulation|ai|robotics software) lab(?:oratory)?"), ("wet_lab", r"(?:anatomy|dissection|histology|museum of anatomy) (?:hall|room)"),
    ("electrical_room", r"(?:dg|generator|transformer|substation|sub station|battery|lt|ht) (?:set|room|yard|panel)s?|transformers?|sub ?-?stations?|switch ?(?:room|gear|board|yard)s?"),
    ("stairs", r"stairs?|stair ?(?:case|way|well|hall)s?|steps|st\.? ?case|up|dn|down"), ("lift", r"lifts?|elevators?"),
    ("washroom", r"toilets?|w\.?c\.?|wash ?rooms?|rest ?rooms?|bath(?: ?rooms?)?|lavator(?:y|ies)|gents|ladies|urinals?|men|women|boys toilet|girls toilet|powder room|shower(?: room)?s?"),
    ("lobby", r"lobby|foyer|entrance(?: hall)?|entry|vestibule|atrium|reception(?: hall)?|waiting(?: area| hall)?|portico|porch"),
    ("corridor", r"corridors?|passage(?: ?way)?|hall ?way|verandah?|gallery|walkway|circulation|balcon(?:y|ies)|terrace|deck"),
)] + [(kind, re.compile(rf"\b(?:{k.words})\b")) for kind, k in KINDS.items() if kind != "wet_lab"] + [(kind, re.compile(rf"\b(?:{words})\b")) for kind, words in (
    ("wet_lab", KINDS["wet_lab"].words + r"|workshop|lab\.?|(?:machine|fitting|welding|carpentry|smithy|forging|turning|paint) shop|foundry|herbarium|green ?house|animal house|dark ?room"), ("classroom", r"class|lecture|theory|tutorial|cr|studio|drawing hall"), ("lecture_hall", r"lh|theatre|theater"), ("seminar_room", r"seminar|conference|discussion|training"),
    ("library", r"reading|books?(?: stacks?)?|stacks?|periodicals?|journals|reference (?:section|room)"), ("canteen", r"mess|dining(?: ?hall| ?room)?|kitchen|pantry|refectory|food|snacks?(?: bar)?|tea|coffee|juice|tuck ?shop|nescafe"), ("hostel_room", r"bed|dorm(?:itory)?|warden"), ("sports_court", r"court|games?(?: room)?|sports?"),
    ("electrical_room", r"electric(?:al)?|panel|ups|generators?|dg|meter|water cooler|drinking water|plant|mechanical|boiler|pump|hvac|ahu|shaft|duct"), ("server_room", r"servers?|data|network|it room|hub room|cctv|control room|(?:telephone )?exchange"),
    ("storage_room", r"storage|store|closet|janitor|stock|archive|records?|godown|lockers?|cupboard|house ?keeping|cloak ?room|strong ?room|stationery|xerox|photo ?copy|reprography|print(?:ing)? room|parking|garage"),
    ("office", r"office|principal|director|dean|head|hod|registrar|admin(?:istration)?|accounts?|clerk|secretary|cabin|chamber|department|dept|professor|staff|faculty|security|guard|manager|exam(?:ination)? (?:cell|section)|section|nurse|medical|sick|placement(?: cell)?|t ?(?:&|and)? ?p cell|counsell?(?:ing|or)|first aid|infirmary|dispensary|clinic|clerks|rector|affairs|cash(?:ier)?|bank|counter|iqac|cell|research scholars?|ph\.? ?d scholars?|scholars|dr\.? \w+|prof\.?|committee|incubation(?: cent(?:re|er))?"),
    ("study_room", r"cr[eè]che|day ?care|museum|green room|changing(?: room)?|visitors?|maker ?space|common|lounge|living(?: room)?|study|activity|music|art|dance|yoga|prayer"), ("corridor", r"hall"),
)]
IN_THE_AIR = re.compile(r"\b(?:verandah?s?|balcon(?:y|ies)|terraces?|deck|porch|portico|patio|sit ?-?out)\b", re.IGNORECASE)  # a roof and a railing, no walls
_SIZE = re.compile(r"(\d{1,2}(?:[.,]\d{1,3})?)\s*(?:m|mts?|metres?)?\s*[x×*X]\s*(\d{1,2}(?:[.,]\d{1,3})?)\s*(m|mts?|metres?)?(?![\w'\"])")
_FEET = re.compile(r"(\d{1,3})\s*['’′]\s*(?:-?\s*(\d{1,2})\s*(?:[\"”″]|''))?\s*[x×*X]\s*(\d{1,3})\s*['’′]\s*(?:-?\s*(\d{1,2})\s*(?:[\"”″]|''))?")
_CODE = re.compile(r"(?<![\w.-])(?<!\d[:/])(?:(?!LAB|NO|LIFT)[A-Z]{1,4}[-/.]?\d{1,4}[A-Z]?|(?!LAB|NO\b)[A-Z]{1,3} \d{2,4}[A-Z]?|\d{2,4}[A-Za-z]?)(?:[-/.]\d{1,3})?(?!\w|[-/.:]\d|['’′])")
_FLOOR_AND_ROOM = re.compile(r"(?<![\w.,:/'’′\"”″-])\d-\d{2,3}[A-Za-z]?(?![\w:'’′\"”″]|[-/.,]\d|\s*(?:[x×*]|mm|cm|mts?|m|metres?|ft|feet|inch(?:es)?|h|hrs?|hours?|uhr|am|pm|years?|yrs?|days?|weeks?|%)(?![A-Za-z]))", re.IGNORECASE)  # 3-17: room 17 on floor 3
_NO_ROOM_NUMBER = re.compile(r"(?:\b(?:grades?|class(?:es)?|std|standards?|ages?|aged|years?|weeks?|open|hours?|from|scale|dates?|dated|dt|rev(?:ision)?|sizes?|phases?|sheet)\b[ .:=]*|\d\s*[x×*]\s*)$", re.IGNORECASE)  # what stands before a range, a date, a scale or a size
_FEET_AND_INCHES = re.compile(r"(?<![\w.-])(\d{1,3})-(\d{1,2})\s*[x×*X]\s*(\d{1,3})-(\d{1,2})(?![\w.-])")  # 12-6 x 10-0, as it is often written without the marks
_SEATS = re.compile(r"(\d{1,4})\s*(?:seats?|students?|persons?|people|pax|beds?|nos\.? of students)\b|\b(?:capacity|cap\.?|seats?)\s*[:=-]?\s*(\d{1,4})\b", re.IGNORECASE)
_FLOOR = re.compile(r"\b(?:(basement)|(ground)|(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)|(\d{1,2})(?:st|nd|rd|th))\s*(?:floor|level|storey)\b|\b(?:floor|level)\s*(\d{1,2})\b", re.IGNORECASE)


class Said(NamedTuple):
    """What the words in a room say."""
    kind: str = ""
    code: str = ""
    name: str = ""
    seats: int = 0
    size: Tuple[float, float] = (0.0, 0.0)  # metres


def understood(words: str) -> Said:
    """The label of a room: "101\\nPhysics Lab\\n6.0 x 9.0 m\\n40 seats"."""
    text = re.sub(r"[ \t]+", " ", words.replace("\r", "\n")).strip()
    size = (0.0, 0.0)
    if m := _FEET.search(text):
        size = (round((int(m[1]) + int(m[2] or 0) / 12) * 0.3048, 2), round((int(m[3]) + int(m[4] or 0) / 12) * 0.3048, 2))
    elif (m := _FEET_AND_INCHES.search(text)) and int(m[2]) < 12 and int(m[4]) < 12:
        size = (round((int(m[1]) + int(m[2]) / 12) * 0.3048, 2), round((int(m[3]) + int(m[4]) / 12) * 0.3048, 2))
    elif m := _SIZE.search(text):
        size = (float(m[1].replace(",", ".")), float(m[2].replace(",", ".")))
    if m:
        text = text[:m.start()] + "\n" + text[m.end():]
    seats = 0
    if s := _SEATS.search(text):
        seats = int(s[1] or s[2])
        text = text[:s.start()] + "\n" + text[s.end():]
    text = re.sub(r"\d+(?:[.,]\d+)?\s*(?:sq\.?\s*(?:m|ft|mt)s?|m2|m²|sqm|sqft)\.?", " ", text, flags=re.IGNORECASE)
    low = re.sub(r"[^\w. ]+", " ", text.lower().replace("\n", " "))
    kind = next((k for k, pattern in _WORDS if pattern.search(low)), "")
    code = ""
    if c := next((m for m in _FLOOR_AND_ROOM.finditer(text) if not _NO_ROOM_NUMBER.search(text[:m.start()])), None) or _CODE.search(text):
        code = re.sub(r"[ .]+", "-" if re.match(r"[A-Z]+ ", c[0]) else "", c[0]).upper()[:20]
        text = text[:c.start()] + " " + text[c.end():]
    name = re.sub(r"\s+", " ", re.sub(r"\b(?:room )?(?:no|number)\b\.?:?|^room$|^[\W_]+|[\W_]+$", " ", re.sub(r"\s+", " ", text), flags=re.IGNORECASE)).strip(" .,:;-/")[:100]
    if name.isupper() and len(name) > 4:
        name = name.capitalize()
    if len(re.findall(r"[^\W\d_]", name)) < 2 or name.lower() in ("up", "dn", "down", "room"):
        name = ""
    return Said(kind, code, name, min(seats, 5000), size)


# ---- which words are in which room --------------------------------------------------------------------------------------
def words_in(sheet: Dict[str, Any]) -> Dict[int, str]:
    """From the words that a PDF or a drawing holds itself, by their place, or from what was read in a picture (backend/plan_labels.py)."""
    if sheet.get("read"):
        return {int(n): words for n, (words, _) in sheet["read"].items()}
    found: Dict[int, List[Tuple[float, float, str]]] = {}
    for text, x, y, _ in sheet["texts"]:
        inside = [n for n, boxes in enumerate(sheet["rooms"]) if any(b[0] <= x <= b[0] + b[2] and b[1] <= y <= b[1] + b[3] for b in boxes)]
        if inside:
            n = min(inside, key=lambda i: sum(b[2] * b[3] for b in sheet["rooms"][i]))
            found.setdefault(n, []).append((round(y / 6), x, text))
    return {n: "\n".join(t for *_, t in sorted(lines))[:400] for n, lines in found.items()}


def even_light(crop: Any) -> Tuple[Any, Any]:
    """How bright each point is next to the paper around it, 1.0 for paper: a shadow on a photo is gone then. With less noise, and as it is."""
    import numpy as np

    from backend.plan_sight import _mean_around

    a = _mean_around(crop.astype(np.float32), 1) * 0.35 + crop * 0.65  # a little less noise
    paper = np.maximum(_mean_around(a, 12), a)
    for _ in range(2):  # what is darker than its surroundings is ink and does not count
        paper = _mean_around(np.maximum(a, paper), 15)
    light, own = a / np.maximum(paper, 8.0), crop / np.maximum(paper, 8.0)
    usual = max(0.2, float(np.percentile(light, 60)))
    return light / usual, own / usual


def where_words_are(light: Any) -> Optional[Tuple[int, int, int, int, float]]:
    """The part of a room with everything that may be letters, left, top, right, bottom, and how dark they are. A name in the middle of a hall is tiny on a picture of the whole hall."""
    import numpy as np

    from backend import pictures

    h, w = light.shape
    ink = 1 - min(0.35, max(0.14, 3.5 * float(np.median(np.abs(np.diff(light, axis=1))))))  # darker than the grain of the paper
    numbers, count = pictures.pieces(light < ink)
    if not 0 < count < 3000:
        return None
    ys, xs = np.nonzero(numbers)
    n = numbers[ys, xs] - 1
    size = np.bincount(n, minlength=count)
    left, top, right, bottom = np.full(count, w), np.full(count, h), np.zeros(count, int), np.zeros(count, int)
    np.minimum.at(left, n, xs), np.minimum.at(top, n, ys), np.maximum.at(right, n, xs + 1), np.maximum.at(bottom, n, ys + 1)
    wide, high = right - left, bottom - top
    inside = (left > 1) & (top > 1) & (right < w - 1) & (bottom < h - 1)  # what touches the edge is a wall, a door or the steps of stairs
    letters = np.nonzero(inside & (high >= 5) & (high <= 90) & (wide <= 16 * high) & ~((wide > 4 * high) & (size > 0.7 * wide * high)) & (size >= 0.2 * wide * high) & (size >= 8))[0]
    at_edge = np.minimum(np.minimum(xs - left[n], right[n] - 1 - xs), np.minimum(ys - top[n], bottom[n] - 1 - ys)) < np.maximum(3, 0.2 * np.minimum(wide, high)[n])
    frame = (np.bincount(n, weights=at_edge, minlength=count) > 0.95 * size) & (np.minimum(wide, high) >= 9)  # tables and chairs
    usual = float(np.median(high[letters[~frame[letters]]])) if (~frame[letters]).any() else 0.0
    letters = letters[~(frame[letters] & ((wide[letters] > 1.35 * high[letters]) | (high[letters] > 1.5 * usual)))]
    if not len(letters):
        return None
    # Letters stand close together, desks and chairs do not: what is alone is no word
    typical = max(6, int(np.median(high[letters])))
    near = np.zeros((h, w), bool)
    for k in letters:
        near[max(0, top[k] - typical // 2):bottom[k] + typical // 2, max(0, left[k] - typical // 2):right[k] + typical // 2] = True
    groups, _ = pictures.pieces(near)
    of = groups[top[letters], left[letters]]
    many = np.bincount(of)
    words = np.unique(of[(many[of] >= 2) | (wide[letters] > 1.5 * high[letters]) & (size[letters] >= 0.3 * wide[letters] * high[letters])])
    if not len(words):
        return None
    ys, xs = np.nonzero(np.isin(groups, words))
    more, dark = typical, float(np.percentile(light[ys, xs][light[ys, xs] < ink], 4))
    begin, end, top_, low = int(xs.min()), int(xs.max()), int(ys.min()) + more // 2, int(ys.max()) - more // 2 + 1
    # A word that touches a desk below it is one piece with the desk, and was no letter: what goes on in the same line as dark as the letters belongs to the name
    strong = (light[top_:low] < (dark + min(ink, 0.9)) / 2).sum(0)
    wall = (light < (dark + ink) / 2).mean(0) > 0.6
    strong = (strong >= 2) & ~wall & (low - top_ < 7 * typical)  # a higher part has desks in it, and would take in all that stand beside them
    begin, end, reach = begin + typical // 2, end - typical // 2, max(5, round(1.1 * typical))  # the letters themselves, and as far as the next word
    while (further := np.nonzero(strong[max(0, begin - reach):begin])[0]).size and begin > 2:
        begin = max(0, begin - reach) + int(further[0])
    while (further := np.nonzero(strong[end + 1:end + 1 + reach])[0]).size and end < w - 2:
        end = end + 1 + int(further[-1])
    x0, x1 = min(int(xs.min()), begin - typical // 2) - 2 * more, max(int(xs.max()), end + typical // 2) + 2 * more
    x0, x1 = 0 if x0 < 2 * more else x0, w if x1 > w - 2 * more else x1  # the first letter of a long name may touch the wall
    return x0, max(0, int(ys.min()) - more), x1, min(h, int(ys.max()) + more), dark


def _clear(crop: Any) -> Tuple[float, float]:
    """How clear the letters in a room are: how far it goes up and down along a line of words, and how often, next to its height. (0, 0) when there are no words. Blurred letters run together."""
    import numpy as np

    if min(crop.shape) < 8:
        return 0.0, 0.0
    smooth, _ = even_light(crop)
    part = where_words_are(smooth)
    if not part:
        return 0.0, 0.0
    words, deep, found = smooth[part[1]:part[3], part[0]:part[2]], 1 - part[4], []
    ink = words < 1 - 0.45 * deep
    wide = ink.sum(1)
    edges = np.flatnonzero(np.diff(np.r_[0, (wide > max(3.0, 0.25 * float(np.percentile(wide, 90)))).astype(int), 0]))
    for top, bottom in zip(edges[::2], edges[1::2], strict=True):  # line by line
        high, across = bottom - top, np.flatnonzero(ink[top:bottom].any(0))
        if not 4 <= high <= 40 or across[-1] - across[0] < 2 * high:
            continue
        for y in range(top + high // 3, bottom - high // 3):
            row = words[y, across[0]:across[-1] + 1]
            step = np.diff(row)
            step = step[step != 0]
            turns = np.flatnonzero(np.diff(np.sign(step)) != 0) + 1
            far = np.abs(np.add.reduceat(step, np.r_[0, turns])) if len(step) else step
            if (far > 0.12 * deep).sum() > 3:
                found.append((float(np.median(far[far > 0.12 * deep])) / deep, float((far > 0.3 * deep).sum() * high / len(row))))
    pale = min(1.0, deep / 0.42)  # blurred strokes are paler than the walls, too
    return (pale * float(np.median([f for f, _ in found])), float(np.median([o for _, o in found]))) if found else (0.0, 0.0)


def too_blurred(sheet: Dict[str, Any], enough: float = 0.62) -> bool:
    """
    Whether the names on a photo are too blurred to rely on what a model reads. Measured on 84 drawings: of the poor photos, on which a model reads a third of the names, it
    finds 25 of 28, and none of the 56 clean drawings, scans and ordinary photos, on which it reads nearly all.
    """
    from backend import pictures

    if sheet.get("texts"):  # the drawing holds its words itself
        return False
    picture = pictures.opened(base64.b64decode(sheet["picture"]))[0]
    times = picture.shape[1] / sheet["size"][0]
    clear = []
    for room in sheet["rooms"][:30]:
        x, y, w, d = (v * times for v in max(room, key=lambda b: b[2] * b[3]))
        more = times * max(3.0, 0.8 * float(sheet.get("wall") or 0))
        clear.append(_clear(picture[max(0, round(y - more)):max(1, round(y + d + more)), max(0, round(x - more)):max(1, round(x + w + more))]))
    far, often = (sorted(c[k] for c in clear if c[0]) for k in (0, 1))
    return len(far) >= 3 and far[len(far) // 2] * often[len(often) // 2] < enough


def _to_show(crop: Any) -> Any:
    """The words of a room if there are any, and otherwise the whole room, dark on white."""
    import numpy as np

    if min(crop.shape) < 8:
        return crop
    smooth, light = even_light(crop)
    part = where_words_are(smooth)
    if part:
        light = light[part[1]:part[3], part[0]:part[2]]
    ink = min(0.8, part[4] if part else float(np.percentile(light, 2)))
    return np.clip((light - ink) / (0.96 - ink) * 255.0, 0, 255).astype(np.uint8)


def _cut_out(sheet: Dict[str, Any], numbers: List[int]) -> str:
    """The rooms one by one in a table with large numbers, so that a model sees each of them large and cannot mix them up."""
    import numpy as np

    from backend import pictures

    picture = pictures.opened(base64.b64decode(sheet["picture"]))[0]
    times = picture.shape[1] / sheet["size"][0]  # a large photo is kept larger than the rooms were looked for in, and a small picture smaller
    across, w, h, head = 3, 440, 330, 44
    rows = (len(numbers) + across - 1) // across
    table = np.full((rows * (h + head), across * w), 255, np.uint8)
    for k, n in enumerate(numbers):
        x, y, bw, bd = (v * times for v in max(sheet["rooms"][n], key=lambda b: b[2] * b[3]))
        more = times * max(3.0, 0.8 * float(sheet.get("wall") or 0))  # with a little of the walls: a long name reaches into them
        crop = _to_show(picture[max(0, round(y - more)):max(1, round(y + bd + more)), max(0, round(x - more)):max(1, round(x + bw + more))])
        zoom = min((w - 16) / crop.shape[1], (h - 12) / crop.shape[0], 5.0)
        crop = pictures.resized(crop, max(1, round(crop.shape[1] * zoom)), max(1, round(crop.shape[0] * zoom)))
        left, top = (k % across) * w, (k // across) * (h + head)
        pictures.box(table, left, top, left + w - 1, top + h + head - 1)
        pictures.box(table, left, top, left + w - 1, top + head, thick=-1)
        pictures.words(table, f"No. {k + 1}", left + 12, top + 33, 30, 255)
        d, r = crop.shape
        at_y, at_x = top + head + (h - d) // 2, left + (w - r) // 2
        table[at_y:at_y + d, at_x:at_x + r] = crop
    return base64.b64encode(pictures.jpeg(table, 85)).decode()


Ask = Callable[[Any, List[Dict[str, Any]]], Tuple[Optional[Dict[str, Any]], str]]  # (prompt, content) -> (the JSON it answered, who answered)


def ask_names(sheet: Dict[str, Any], missing: List[int], ask: Ask) -> Tuple[Dict[int, Tuple[str, str]], str]:
    """{room: (its words, its kind if the model is sure)} as a model that sees the drawing reads them, and which model."""
    found: Dict[int, Tuple[str, str]] = {}
    by = ""
    for start in range(0, len(missing), ON_ONE_SHEET):
        some = missing[start:start + ON_ONE_SHEET]
        said, who = ask(READ_ROOMS, [{"text": f"There are {len(some)} rooms, No. 1 to No. {len(some)}."}, {"mime": "image/jpeg", "data": _cut_out(sheet, some)}])
        by = by or who
        rooms = (said or {}).get("rooms")
        if isinstance(rooms, list):  # some models number a list instead
            rooms = {str(r.get("no") or r.get("number") or k): r for k, r in enumerate(rooms, 1) if isinstance(r, dict)}
        for k, n in enumerate(some, 1):
            one = rooms.get(str(k)) if isinstance(rooms, dict) else None
            one = {"text": one} if isinstance(one, str) else one
            if isinstance(one, dict):
                text, kind = str(one.get("text") or "")[:200], str(one.get("kind") or "")
                text = "" if text.strip().lower() in ("", "none", "null", "n/a", "empty", "no text") else text
                if text or not kind or kind in TITLES:  # a kind that does not exist says nothing
                    found[n] = (text, kind if kind in TITLES else "")
    return found, by


def ask_twice(sheet: Dict[str, Any], missing: List[int], ask: Ask, again_within: float) -> Tuple[Dict[int, Tuple[str, str]], str, List[int]]:
    """
    Like ask_names, and which rooms were read differently a second time, with the rooms in the other order. Measured on 385 rooms that are drawn, scanned or photographed
    well: 373 were read the same twice and 5 of those wrongly, of the other 12 the first reading was wrong for 11. A computer that needs longer than `again_within` seconds is asked once only.
    """
    began = monotonic()
    found, by = ask_names(sheet, missing, ask)
    if found and too_blurred(sheet):  # a model reads such words the same twice and wrong: a person has to look at every one
        return found, by, [n for n, (words, _) in found.items() if words]
    if not found or monotonic() - began >= again_within:
        return found, by, []
    again, _ = ask_names(sheet, missing[::-1], ask)

    def plain(n: int, read: Dict[int, Tuple[str, str]]) -> str:
        return re.sub(r"[\W_]+", "", read.get(n, ("", ""))[0]).lower()

    return found, by, [n for n in found if again and plain(n, found) != plain(n, again)]


def _not_too_large(picture: str) -> str:
    """The whole drawing for a model, as large as the rooms were looked for in: twice the size would take it four times as long."""
    from backend import pictures
    from backend.plan_sight import SIDE, fitted

    drawing = pictures.opened(base64.b64decode(picture))[0]
    return picture if max(drawing.shape) <= 1.1 * SIDE else base64.b64encode(pictures.jpeg(fitted(drawing), 80)).decode()


def ask_rooms(sheet: Dict[str, Any], ask: Ask) -> Tuple[List[Box], Dict[int, Tuple[str, str]], str, str]:
    """When no walls were found, a sketch by hand for example: the model says itself where the rooms are, or what else the picture shows."""
    said, who = ask(READ_DRAWING, [{"text": "This is the drawing."}, {"mime": "image/jpeg", "data": _not_too_large(sheet["picture"])}])
    width, height = sheet["size"]
    boxes: List[Box] = []
    names: Dict[int, Tuple[str, str]] = {}
    for room in ((said or {}).get("rooms") or [])[:120]:
        try:
            x1, y1, x2, y2 = (min(1000.0, max(0.0, float(v))) for v in room["box"])
        except (KeyError, TypeError, ValueError):
            continue
        if x2 - x1 < 12 or y2 - y1 < 12:
            continue
        box = (x1 * width / 1000, y1 * height / 1000, (x2 - x1) * width / 1000, (y2 - y1) * height / 1000)
        if any(_part_of(box, other) > 0.5 or _part_of(other, box) > 0.5 for other in boxes):
            continue
        kind = str(room.get("kind") or "")
        names[len(boxes)] = (str(room.get("text") or "")[:200], kind if kind in TITLES else "")
        boxes.append(box)
    return boxes, names, who, re.sub(r"[^\w ,.'-]", " ", str((said or {}).get("shows") or ""))[:120].strip(" .")


def _part_of(a: Box, b: Box) -> float:
    w, d = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]), min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    return max(0.0, w) * max(0.0, d) / (a[2] * a[3])


# ---- metres --------------------------------------------------------------------------------------------------------------
def _usual_door(sheet: Dict[str, Any], said: Dict[int, Said]) -> float:
    """Metres. The names of the rooms tell a home from a school, and where none can be read, what stands in them."""
    stands = [_kind_by_furniture(things) for things in sheet.get("things", {}).values()]
    kinds = {s.kind for s in said.values()} | {kind for kind, _ in stands}
    if kinds & {"classroom", "computer_lab", "wet_lab", "lecture_hall"}:
        return DOOR_OF_A_CLASS
    names = "\n".join([s.name for s in said.values()] + [name for _, name in stands])
    return DOOR_AT_HOME if re.search(r"\b(?:bed ?rooms?|kitchen|living|dining)\b", names, re.IGNORECASE) else DOOR


def how_large(sheet: Dict[str, Any], said: Dict[int, Said], length: float = 0.0) -> Tuple[float, str]:
    """Pixels for a metre, and from what: "length", "units", "measures", "scale", "sizes", "unit", "door" or "guess"."""
    boxes = [b for room in sheet["rooms"] for b in room]
    wide = max(b[0] + b[2] for b in boxes) - min(b[0] for b in boxes)
    if length:
        return wide / length, "length"
    if sheet.get("metre_from") == "units":
        return sheet["metre"], "units"
    if sheet.get("metre_from") == "measures" and (not sheet.get("door") or 0.5 < sheet["door"] / sheet["metre"] < 2.5):  # with a number that was read wrongly the doors are not possible
        return sheet["metre"], "measures"

    def can_be(guess: float) -> bool:
        """A building between 5 m and the longest one possible, whose rooms have the size of rooms."""
        rooms = sorted(b[2] * b[3] / guess ** 2 for b in boxes)
        return 5 < wide / guess < geometry.MOST_LENGTH and bool(rooms) and 2 < rooms[len(rooms) // 2] < 400

    each = []
    for n, words in said.items():
        a, b = words.size
        if a and b and len(sheet["rooms"][n]) == 1:
            _, _, w, d = sheet["rooms"][n][0]
            straight, turned = (w / a, d / b), (w / b, d / a)
            pair = min((straight, turned), key=lambda p: abs(p[0] / p[1] - 1))
            if abs(pair[0] / pair[1] - 1) < 0.25:
                each.append((pair[0] * pair[1]) ** 0.5)
    if each:
        middle = sorted(each)[len(each) // 2]
        if sum(abs(e / middle - 1) < 0.2 for e in each) * 2 > len(each) and can_be(middle):
            return middle, "sizes"
    if sheet.get("metre_from") == "no unit":  # a drawing with numbers, but nobody says of what: the usual ones, and the doors tell which
        some = [guess for u in UNITS if can_be(guess := sheet["metre"] / u)] or [guess for u in UNITS if 6 < wide / (guess := sheet["metre"] / u) < 400]
        usual = sheet["door"] / _usual_door(sheet, said) if sheet.get("door") else some[0] if some else 0
        return (min(some, key=lambda guess: abs(math.log(guess / usual))), "unit") if some else (max(wide / 40.0, 1e-6), "guess")
    if sheet.get("metre") and sheet.get("metre_from") != "measures" and 5 < wide / sheet["metre"] < geometry.MOST_LENGTH:
        return sheet["metre"], "scale"
    if sheet.get("door"):
        guess = sheet["door"] / _usual_door(sheet, said)
        if can_be(guess):
            return guess, "door"
    each, half = sorted((b[2] * b[3] for b in boxes), reverse=True), sum(b[2] * b[3] for b in boxes) / 2
    room = next(a for n, a in enumerate(each) if sum(each[:n + 1]) >= half)  # counted by their size, so that many small pieces weigh little
    return max((room / USUAL_ROOM) ** 0.5, wide / geometry.MOST_LENGTH, 1e-6), "guess"


def hard_to_read(sheet: Dict[str, Any], metre: float) -> bool:
    """
    A building is made of rooms. One or two spaces alone that leave a part of it open, many that are too small to stand in, or rooms as large as halls all over: then the walls were not understood.
    It finds the worst cases only: the small rooms of a hostel look like pieces of a wall, and a warning that is often wrong is not read.
    """
    areas = sorted(sum(b[2] * b[3] for b in room) / metre ** 2 for room in sheet["rooms"])
    boxes = [b for room in sheet["rooms"] for b in room]
    whole = (max(b[0] + b[2] for b in boxes) - min(b[0] for b in boxes)) * (max(b[1] + b[3] for b in boxes) - min(b[1] for b in boxes)) if boxes else 0.0
    simple = len(areas) == len(boxes) == 2 and sum(b[2] * b[3] for b in boxes) > 0.85 * whole  # two rooms and nothing else
    return len(areas) < 3 and not simple or sum(a < 3 for a in areas) >= 0.3 * len(areas) or (len(areas) > 9 and areas[len(areas) // 2] > 100)


def _snapped(values: Iterable[float], tolerance: float) -> Callable[[float], float]:
    """Walls that are nearly in one line are in one line."""
    groups: List[List[float]] = []
    for v in sorted(values):
        if groups and v - groups[-1][-1] <= tolerance and v - groups[-1][0] <= 2 * tolerance:
            groups[-1].append(v)
        else:
            groups.append([v])
    middle = [sum(g) / len(g) for g in groups]
    return lambda v: min(middle, key=lambda m: abs(m - v))


def in_metres(sheet: Dict[str, Any], metre: float) -> Tuple[List[List[Box]], Tuple[float, float]]:
    """Every room up to the middle of its walls, so that neighbours share them; and which point of the picture is 0, 0."""
    half = min(sheet.get("wall") or 2.0, 0.6 * metre) / 2
    grown = [[(x - half, y - half, w + 2 * half, d + 2 * half) for x, y, w, d in room] for room in sheet["rooms"]]
    every = [b for room in grown for b in room]
    tolerance = max(0.22 * metre, 1.2 * half + 1)
    level = _snapped([v for x, _, w, _ in every for v in (x, x + w)], tolerance)
    up = _snapped([v for _, y, _, d in every for v in (y, y + d)], tolerance)
    left, top = min(level(b[0]) for b in every), min(up(b[1]) for b in every)

    def box(b: Box) -> Box:
        x0, x1 = geometry._r((level(b[0]) - left) / metre), geometry._r((level(b[0] + b[2]) - left) / metre)
        y0, y1 = geometry._r((up(b[1]) - top) / metre), geometry._r((up(b[1] + b[3]) - top) / metre)
        return x0, y0, geometry._r(x1 - x0), geometry._r(y1 - y0)

    return [[s for b in room if min((s := box(b))[2:]) >= 1.0] for room in grown], (left, top)


# ---- the plan --------------------------------------------------------------------------------------------------------------
def _guessed_kind(boxes: List[Box], everywhere: List[List[Box]]) -> str:
    """Nobody says what it is: from its shape and size."""
    x, y, w, d = max(boxes, key=lambda b: b[2] * b[3])
    short, long = sorted((w, d))
    beside = sum(any(geometry._shared({"x": x, "y": y, "w": w, "d": d}, {"x": b[0], "y": b[1], "w": b[2], "d": b[3]}) for b in other) for other in everywhere if other is not boxes)
    if (len(boxes) > 1 or long > 4 * short) and beside >= 3 and short < 5:
        return "corridor"
    area = sum(b[2] * b[3] for b in boxes)
    return "storage_room" if area < 9 else "office" if area < 28 else "classroom"


def _kind_by_furniture(things: Dict[str, float]) -> Tuple[str, str]:
    """(kind, name) from what was seen standing in a room. `things`: what, and how much of the room it takes."""
    for thing, least, kind, name in (("bath", 0.04, "washroom", "Bathroom"), ("desks", 0.1, "classroom", ""), ("bed", 0.08, "hostel_room", "Bedroom"), ("kitchen", 0.06, "canteen", "Kitchen"),
                                     ("seats", 0.05, "study_room", "Living room"), ("table", 0.1, "boardroom", "Room with a table")):
        if things.get(thing, 0.0) >= least:
            return kind, name
    return "", ""


def floor_parts(sheet: Dict[str, Any], names: Dict[int, Tuple[str, str]], floor: int, metre: float, codes: set[str]) -> Tuple[List[Dict[str, Any]], Tuple[float, float]]:
    """The parts of one floor of a plan. What was guessed is in "unsure", and "seen" is where the room is in the picture."""
    rooms, corner = in_metres(sheet, metre)
    parts: List[Dict[str, Any]] = []
    written = {understood(words).code for words, _ in names.values()}
    for n, boxes in enumerate(rooms):
        if not boxes:
            continue
        words, seen = names.get(n, ("", ""))
        said = understood(words)
        steps = sum(_part_of((float(x), float(y), float(w), float(d)), b) * w * d for x, y, w, d in sheet.get("stairs") or () for b in sheet["rooms"][n])
        named = ""
        if steps > 0.5 * (size := sum(b[2] * b[3] for b in sheet["rooms"][n])) and size > 2.0 * metre ** 2 and said.kind in ("", "storage_room"):  # the store under the stairs is written where the stairs are
            seen, said = "stairs", understood("")
        elif not said.kind and not seen:
            seen, named = _kind_by_furniture(sheet.get("things", {}).get(str(n), {}))
        kind = said.kind or seen or _guessed_kind(boxes, rooms)
        more = kind not in WALKS and len(boxes) > 1  # a room is one rectangle here
        for k, (x, y, w, d) in enumerate([max(boxes, key=lambda b: b[2] * b[3])] if kind not in WALKS else boxes):
            px, py, pw, pd = sheet["rooms"][n][min(k, len(sheet["rooms"][n]) - 1)] if kind in WALKS else max(sheet["rooms"][n], key=lambda b: b[2] * b[3])
            part: Dict[str, Any] = {"id": "", "floor": floor, "kind": kind, "name": TITLES[kind], "code": "", "seats": 0, "doors": [], "x": x, "y": y, "w": w, "d": d,
                                    "seen": [round(px), round(py), round(pw), round(pd)]}
            describe(part, said, seen, codes, written)
            if named and not said.name:
                part["name"] = named
            if sheet.get("read", {}).get(str(n), ("", 1.0))[1] < SURELY_READ:  # a language model looks at it as well, or a person
                part["unsure"] = [*part.get("unsure", []), *({"kind", "words"} - set(part.get("unsure", [])))]
            if more:
                part["unsure"] = [*part.get("unsure", []), "shape"]
            parts.append(part)
            if more and sheet.get("openings") is not None:
                parts += _other_parts(part, boxes)
    # What lies inside of another room, a cupboard for example, would only overlap.
    parts = [p for p in parts if not any(o is not p and o["w"] * o["d"] > p["w"] * p["d"] and _part_of(_box(p), _box(o)) > 0.6 for o in parts)]
    _corridors_to_their_doors(sheet, parts, corner, metre)
    _doors_of_the_drawing(sheet, parts, corner, metre)
    if sheet.get("openings"):  # doors can be seen here. A tiny space without one, without a name and with nothing in it is a cupboard or a shaft
        parts = [p for p in parts if p["doors"] or p["w"] * p["d"] > 2.5 or min(p["w"], p["d"]) > 1.2 or not {"kind", "code"} <= set(p.get("unsure", ())) or p["kind"] != "storage_room"]
    return parts, corner


def _other_parts(room: Dict[str, Any], boxes: List[Box]) -> List[Dict[str, Any]]:
    """The rest of a room with corners, as far as somebody can stand there: places to walk, open to the room. Without them there would be a hole in the building."""
    found: List[Dict[str, Any]] = []
    least = max(2.5, 0.1 * sum(b[2] * b[3] for b in boxes))
    for x, y, w, d in sorted(boxes, key=lambda b: -b[2] * b[3])[1:]:
        part = {"id": "", "floor": room["floor"], "kind": "corridor", "name": f"{room['name'][:80]}, other part", "code": "", "seats": 0, "doors": [], "x": x, "y": y, "w": w, "d": d, "rest": room["kind"], "unsure": ["kind"]}
        if min(w, d) < 1.2 or w * d < least or any(geometry.overlap(part, other) for other in (room, *found)):
            continue
        if not (edge := geometry._shared(room, part)) and not any(geometry._shared(other, part) for other in found):
            continue
        if edge:
            side, start, end = edge
            room["doors"].append({"side": side, "at": geometry._r(start - room["x" if side in "NS" else "y"]), "w": geometry._r(end - start), "drawn": True, "open": True})
        # where it is in the picture: as it lies in the room there
        px, py, pw, pd = room["seen"]
        by = pw / room["w"], pd / room["d"]
        part["seen"] = [round(px + (x - room["x"]) * by[0]), round(py + (y - room["y"]) * by[1]), round(w * by[0]), round(d * by[1])]
        found.append(part)
    return found


def _corridors_to_their_doors(sheet: Dict[str, Any], parts: List[Dict[str, Any]], corner: Tuple[float, float], metre: float) -> None:
    """A corridor that nothing closes at its end is often found too short. Where a room has a door on the line of the corridor's wall
    behind that end, and nothing else is there, the corridor goes on to the end of that room."""
    for kind, *ends, sure in sheet.get("openings") or ():
        if kind != A_DOOR or sure < SURE_DOOR:
            continue
        x0, x1 = sorted((ends[n] - corner[0]) / metre for n in (0, 2))
        y0, y1 = sorted((ends[n] - corner[1]) / metre for n in (1, 3))
        level = x1 - x0 > y1 - y0
        middle, at = ((x0 + x1) / 2, (y0 + y1) / 2) if level else ((y0 + y1) / 2, (x0 + x1) / 2)
        along, size, across, deep = ("x", "w", "y", "d") if level else ("y", "d", "x", "w")
        for after in (True, False):  # the corridor is below or right of the door, or above or left of it
            rooms = [p for p in parts if p["kind"] not in WALKS and p[along] < middle < p[along] + p[size] and abs(p[across] + (p[deep] if after else 0) - at) < AT_THE_WALL]
            walks = [p for p in parts if p["kind"] in WALKS and p[size] > p[deep] and abs(p[across] + (0 if after else p[deep]) - at) < AT_THE_WALL]
            if not rooms or not walks or any(p[along] <= middle <= p[along] + p[size] for p in walks):
                continue
            room, walk = rooms[0], min(walks, key=lambda p: min(abs(p[along] - middle), abs(p[along] + p[size] - middle)))
            start, end = walk[along], walk[along] + walk[size]
            longer = {**walk, along: (first := min(start, room[along])), size: max(end, room[along] + room[size]) - first}
            for other in parts:  # up to what stands in the way
                if other is walk or not geometry.overlap(longer, other):
                    continue
                if other[along] >= end - geometry.TOUCH:
                    longer[size] = other[along] - longer[along]
                elif other[along] + other[size] <= start + geometry.TOUCH:
                    stop = other[along] + other[size]
                    longer[size], longer[along] = longer[along] + longer[size] - stop, stop
            if not longer[along] <= middle <= longer[along] + longer[size] or any(o is not walk and geometry.overlap(longer, o) for o in parts):
                continue
            walk["seen"][0 if level else 1] -= round((start - longer[along]) * metre)
            walk["seen"][2 if level else 3] += round((longer[size] - walk[size]) * metre)
            walk[along], walk[size] = geometry._r(longer[along]), geometry._r(longer[size])
            break


def _doors_of_the_drawing(sheet: Dict[str, Any], parts: List[Dict[str, Any]], corner: Tuple[float, float], metre: float) -> None:
    """Each door that was seen goes to the room beside it, or to one of two: the one that is no corridor, and of two rooms the smaller."""
    for kind, x0, y0, x1, y1, sure in sheet.get("openings") or ():
        if sure < {A_DOOR: SURE_DOOR, A_BORDER: SURE_BORDER}.get(kind, 2):
            continue
        x0, x1 = sorted(((x0 - corner[0]) / metre, (x1 - corner[0]) / metre))
        y0, y1 = sorted(((y0 - corner[1]) / metre, (y1 - corner[1]) / metre))
        level = x1 - x0 > y1 - y0
        start, end, at = (x0, x1, (y0 + y1) / 2) if level else (y0, y1, (x0 + x1) / 2)
        along, size, across, deep = ("x", "w", "y", "d") if level else ("y", "d", "x", "w")
        beside = []
        for before in (True, False):  # above or left of the door, and below or right of it
            near = [(abs(p[across] + (p[deep] if before else 0) - at), n) for n, p in enumerate(parts) if p[along] - 0.2 < (start + end) / 2 < p[along] + p[size] + 0.2]
            if near and min(near)[0] < AT_THE_WALL:
                beside.append((parts[min(near)[1]], ("S" if before else "N") if level else ("E" if before else "W")))
        if not beside:
            continue
        part, side = min(beside, key=lambda one: (one[0]["kind"] in WALKS, one[0]["w"] * one[0]["d"]))
        wide = geometry._r(min(max(end - start, 0.6), part[size]))
        first = geometry._r(max(0.0, min(start - part[along], part[size] - wide)))
        if not any(d["side"] == side and d["at"] < first + wide and first < d["at"] + d["w"] for d in part["doors"]):
            part["doors"].append({"side": side, "at": first, "w": wide, "drawn": True, **({"open": True} if kind == A_BORDER else {}), **({"out": True} if len(beside) < 2 else {})})


def describe(part: Dict[str, Any], said: Said, seen: str, codes: set[str], written: Iterable[str] = ()) -> None:
    """Writes what the words say into a room, and what had to be guessed. `codes`: those that are taken; `written`: those that stand in other rooms, so no guess may take them."""
    codes.discard(part.get("code") or "")
    kind = said.kind or seen or part["kind"]
    unsure = [] if said.kind else ["kind"]
    part.update(kind=kind, name=(said.name or TITLES[kind])[:100], code="", seats=0)
    for more in ("shaft", "air"):
        part.pop(more, None)
    if kind in WALKS and IN_THE_AIR.search(part["name"]):
        part["air"] = True
    if kind in SHAFTS:
        part["shaft"] = f"{kind}-{part['floor']}-{part['seen'][0]}-{part['seen'][1]}"
    elif kind in KINDS:
        if said.code and said.code not in codes:
            part["code"] = said.code
        else:
            part["code"] = next(c for i in range(1, 2000) if (c := f"{part['floor']}{i:02d}") not in codes and c not in written)
            unsure.append("code")
        codes.add(part["code"])
        usual = KINDS[kind]
        part["seats"] = said.seats or (min(5000, max(1, geometry.holds(part))) if usual.per_seat else 1)
        if not said.seats and usual.per_seat:
            unsure.append("seats")
    part["unsure"] = unsure


def _box(part: Dict[str, Any]) -> Box:
    return part["x"], part["y"], part["w"], part["d"]


def same_shafts(parts: List[Dict[str, Any]]) -> None:
    """Stairs that are at about the same place on two floors are the same stairs."""
    known: List[Dict[str, Any]] = []
    for p in sorted((p for p in parts if p.get("shaft")), key=lambda p: p["floor"]):
        other = next((o for o in known if o["kind"] == p["kind"] and o["floor"] < p["floor"] and _part_of(_box(p), _box(o)) > 0.5), None)
        if other:
            p["shaft"] = other["shaft"]
        known.append(p)


def finished(parts: List[Dict[str, Any]], floors: int) -> Layout:
    """All floors together, with doors and an entrance."""
    for n, p in enumerate(parts, 1):
        p["id"] = f"p{n}"
    same_shafts(parts)
    for p in parts:  # a door that could not be held by two rooms after they were straightened
        p["doors"] = [d for d in p["doors"] if geometry._on_wall(p, d)]
    layout: Layout = {"floors": floors, "storey": geometry.STOREY, "capacity": 0, "site": None, "lift_wanted": False, "as_built": True, "parts": parts}
    _entrance(layout)
    return geometry.with_doors(layout)


def _entrance(layout: Layout) -> None:
    """Unless the drawing shows the door: people come in over the verandah, or at the end of a corridor of the lowest floor that reaches the outside."""
    here = [p for p in layout["parts"] if p["floor"] == 1]
    if any(door.get("out") for p in here for door in p["doors"]):
        return
    for way in sorted((p for p in here if p["kind"] in WALKS and not p.get("rest")), key=lambda p: (not p.get("air"), -max(p["w"], p["d"]))):
        for side, size in sorted((("W", "d"), ("E", "d"), ("S", "w"), ("N", "w")), key=lambda one: -way[one[1]] if way.get("air") else 0):
            if way[size] < geometry.ENTRANCE_W or not way.get("air") and (way["w"] > way["d"]) != (side in "WE") and max(way["w"], way["d"]) > 2 * min(way["w"], way["d"]):
                continue
            if not any(o is not way and (e := geometry._shared(way, o)) and e[0] == side for o in here):
                way["doors"].append({"side": side, "at": geometry._r((way[size] - geometry.ENTRANCE_W) / 2), "w": geometry.ENTRANCE_W, "out": True})
                return


def floor_of_sheet(sheet: Dict[str, Any]) -> Optional[Tuple[int, bool]]:
    """(0 for the ground floor, whether it is a number as in "Level 2"). Only when the words on the sheet name one floor."""
    ordinals = "first second third fourth fifth sixth seventh eighth ninth tenth".split()
    found: set[Tuple[int, bool]] = set()
    for text, *_ in sheet["texts"]:
        for basement, ground, word, nth, number in _FLOOR.findall(text):
            found.add((-1 if basement else 0 if ground else ordinals.index(word.lower()) + 1 if word else int(nth or number), bool(number)))
    return found.pop() if len(found) == 1 else None


def json_in(said: str) -> Optional[Dict[str, Any]]:
    """The JSON in an answer. A list that was cut off at the end is used up to its last whole entry."""
    found = re.search(r"\{[\s\S]*", said or "")
    if not found:
        return None
    text = found.group(0)
    for end in [m.end() for m in re.finditer(r"\}", text)][::-1][:60]:
        for tail in ("", "}", "]}", "}}"):
            try:
                answer = json.loads(text[:end] + tail)
            except ValueError:
                continue
            if isinstance(answer, dict):
                return answer
    return None



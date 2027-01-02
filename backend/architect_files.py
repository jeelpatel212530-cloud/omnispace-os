"""
An architect's drawing with all of its layers: DXF, PDF or SVG. Where backend/plan_files.py looks for the rooms, and makes a picture for that, this keeps the drawing itself:
every line where it is, on its own layer, in metres. Nothing is made simpler, and what could not be read is counted and said.

What comes out, for each floor in the file: {"name", "metre_from", "origin", "size", "layers": [{"name", "color", "style", "kind", "lines": [[x, y, x, y, ...]], "heights": {number of a line: [z, ...]},
"things": [{"name", "x", "y", "turn", "lines"}], "said": {number of a line: what stands beside it}}], "words": [[text, x, y, high]], "left_out": {what: how many}}. Metres from the upper left corner; y goes down.

Like every file from outside it is read by a separate program with limits: `python -m backend.architect_files dxf`.
"""

from __future__ import annotations

import io
import json
import math
import re
import sys
from collections import Counter
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from backend.architect_layers import from_legend, guess, said_beside, thing_of
from backend.file_reading import MOST_BYTES, limit_this_program, read_apart
from backend.plan_files import _METRES, _SAVE_AS, _SCALE, _apart, _fits, _hiding, _nearest, _path, _says, _times, _transform, _without_strays, too_many

SECONDS, MEMORY = 75.0, 1_800_000_000
MOST_POINTS, MOST_LAYERS = 600_000, 300
KINDS = ("dxf", "pdf", "svg")
INK = "#1f2937"  # a program shows this "white" on black and prints it black
NOT_A_DRAWING = "A photo or scan has no layers, so pipes and wires cannot be told apart in it. Send the DXF, PDF or SVG from the drawing program, please. The walls and rooms of a photo can be read under Plan a building."
NOTHING_IN_IT = "There are no lines in this file. Look whether the layers are switched on, and save it again, please."
TOO_MUCH = "There is too much in this drawing. Save it again with fewer layers, or one floor at a time, please."
ALONG, ACROSS = 1.2, 0.5  # metres between a pipe and the words about it, at most
Points = List[Tuple[float, float, float]]


def read_layers(name: str, data: bytes) -> List[Dict[str, Any]]:
    """The floors of a file with their layers."""
    if len(data) > MOST_BYTES:
        raise ValueError(f"This file is too large. At most {MOST_BYTES // 1_000_000} MB, please.")
    ending = name.lower().rpartition(".")[2]
    kind = "pdf" if data.startswith(b"%PDF") else ending
    if ending in ("png", "jpg", "jpeg", "webp", "tif", "tiff", "bmp", "gif", "heic", "heif"):
        raise ValueError(NOT_A_DRAWING)
    if kind not in KINDS:
        raise ValueError(_SAVE_AS[ending] if ending in _SAVE_AS and ending not in ("ifc", "zip") else "This is not a drawing that can be read. Send a DXF, PDF or SVG from the drawing program, please.")
    return [dict(sheet) for sheet in read_apart(kind, data, "backend.architect_files", SECONDS, MEMORY)]


# ----------------------------------------------------------------------
# The other program
# ----------------------------------------------------------------------
class _Drawing:
    """Everything that is found, in the units of the file, until it is known how large one is. y goes down."""

    def __init__(self) -> None:
        self.layers: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
        self.words: List[Tuple[str, float, float, float, str]] = []  # text, x, y, height, layer
        self.left_out: Counter[str] = Counter()
        self.points = 0

    def layer(self, name: str, color: str, style: str = "") -> Dict[str, Any]:
        """A layer that says by its name what it is holds all of its colours. One that does not ("0", "Layer 1") is taken apart by colour, because then the colour says it."""
        key = (name, "", "") if guess(name) != "unknown" else (name, color, style)
        if key not in self.layers:
            if len(self.layers) >= MOST_LAYERS:
                raise ValueError(TOO_MUCH)
            self.layers[key] = {"name": name, "color": color, "style": style, "lines": [], "things": []}
        return self.layers[key]

    def line(self, layer: Dict[str, Any], points: Iterable[Sequence[float]]) -> None:
        if kept := self.kept(points):
            layer["lines"].append(kept)

    def kept(self, points: Iterable[Sequence[float]]) -> Points:
        kept: Points = []
        for p in points:
            one = (float(p[0]), float(p[1]), float(p[2]) if len(p) > 2 else 0.0)
            if not all(map(math.isfinite, one)):
                return []
            if not kept or kept[-1] != one:
                kept.append(one)
        self.points += len(kept)
        if self.points > MOST_POINTS:
            raise ValueError(TOO_MUCH)
        return kept if len(kept) > 1 else []

    # ---- finished ----
    def sheets(self, metre: float, metre_from: str, name: str = "", beside: bool = True) -> List[Dict[str, Any]]:
        """`metre`: how many units of the file one metre has. 0: nobody says it."""
        layers = [one for one in self.layers.values() if one["lines"] or one["things"]]
        owners = [(line, n) for n, one in enumerate(layers) for line in [*one["lines"], *(piece for thing in one["things"] for piece in thing["lines"])]]
        if not owners:
            raise ValueError(NOTHING_IN_IT)
        if not metre:
            metre, metre_from = self._guess_metre(layers), metre_from or "guess"
        groups = self._floors(owners, layers) if beside else [[line for line, _ in owners]]
        too_many(len(groups), "floors beside each other")
        of = {id(line): n for n, group in enumerate(groups) for line in group}
        boxes = [_box(group) for group in groups]
        return [self._sheet(layers, of, n, boxes, metre, metre_from, name) for n in sorted(range(len(groups)), key=lambda n: (round(boxes[n][1] / (max(b[3] - b[1] for b in boxes) or 1)), boxes[n][0]))]

    @staticmethod
    def _floors(owners: List[Tuple[Points, int]], layers: List[Dict[str, Any]]) -> List[List[Points]]:
        """Floors that were drawn beside each other. A legend or a detail beside one floor is no floor: each has to have walls of its own."""
        whose = {id(line): n for line, n in owners}
        groups = _apart([line for line, _ in owners])  # type: ignore[arg-type]
        walls = {n for n, one in enumerate(layers) if guess(one["name"]) == "walls"}
        weight = [sum(whose[id(line)] in walls for line in g) if walls else len(g) for g in groups]
        main = [n for n, w in enumerate(weight) if w >= max(4, max(weight) / 3)]
        if len(main) < 2:
            return [[line for line, _ in owners]]
        boxes = [_box(groups[n]) for n in main]
        out = [list(groups[n]) for n in main]
        for n, group in enumerate(groups):
            if n not in main:  # a manhole outside, a legend: to the floor beside it
                a, b, c, d = _box(group)
                out[_nearest(boxes, (a + c) / 2, (b + d) / 2)] += group
        return out

    @staticmethod
    def _guess_metre(layers: List[Dict[str, Any]]) -> float:
        lines = [line for one in layers if guess(one["name"]) not in ("measures", "names") for line in one["lines"]] or [line for one in layers for line in one["lines"]]
        x0, x1 = _without_strays(sorted(p[0] for line in lines for p in line))
        y0, y1 = _without_strays(sorted(p[1] for line in lines for p in line))
        long = max(x1 - x0, y1 - y0)
        return 1000.0 if long > 2500 else 100.0 if long > 400 else 1.0 if 4 < long else long / 20 or 1.0

    def _sheet(self, layers: List[Dict[str, Any]], of: Dict[int, int], number: int, boxes: List[Any], metre: float, metre_from: str, name: str) -> Dict[str, Any]:
        mine: List[Dict[str, Any]] = []
        for one in layers:
            lines = [line for line in one["lines"] if of[id(line)] == number]
            things = [t for t in one["things"] if of[id(t["lines"][0])] == number] if one["things"] else []
            if lines or things:
                mine.append({**one, "lines": lines, "things": things})
        kinds = [guess(one["name"]) for one in mine]
        # Where the building is, without a frame or a line that was forgotten far away, so that two drawings of one floor can be laid on each other
        x0, y0, x1, y1 = _box([line for one, kind in zip(mine, kinds, strict=True) if kind not in ("measures", "names") for line in [*one["lines"], *(piece for t in one["things"] for piece in t["lines"])]] or [line for one in mine for line in one["lines"]])

        def near(v: float, low: float) -> float:
            return round((v - low) / metre, 3)

        words = [[text, near(x, x0), near(y, y0), round(high / metre, 3), layer] for text, x, y, high, layer in self.words if len(boxes) == 1 or _nearest(boxes, x, y) == number]
        made: List[Dict[str, Any]] = []
        for one, kind in zip(mine, kinds, strict=True):
            heights = {str(n): [round(p[2] / metre, 3) for p in line] for n, line in enumerate(one["lines"]) if any(abs(p[2]) > 0.001 * metre for p in line)}
            made.append({"name": one["name"], "color": one["color"], "style": one["style"], "kind": kind, "why": "name" if kind != "unknown" else "", "lines": [[v for p in line for v in (near(p[0], x0), near(p[1], y0))] for line in one["lines"]], "heights": heights,
                         "things": [{"name": t["name"], "x": near(t["x"], x0), "y": near(t["y"], y0), "turn": round(t["turn"], 1), "lines": [[v for p in line for v in (near(p[0], x0), near(p[1], y0))] for line in t["lines"]]} for t in one["things"]], "said": {}})
        samples: Dict[int, set[int]] = {}
        for n, k, kind, word in from_legend(made, [(w[0], w[1], w[2], w[3]) for w in words]):
            if made[n]["kind"] == "unknown":
                made[n].update(kind=kind, why=f"legend: {word}"[:80])
            if made[n]["kind"] == kind:
                samples.setdefault(n, set()).add(k)
        for n, some in samples.items():
            keep = [k for k in range(len(made[n]["lines"])) if k not in some]
            made[n]["heights"] = {str(new): made[n]["heights"][str(k)] for new, k in enumerate(keep) if str(k) in made[n]["heights"]}
            made[n]["lines"] = [made[n]["lines"][k] for k in keep]
        _words_to_lines(made, words)
        walls = [line for one in made if one["kind"] == "walls" for line in one["lines"]]
        return {"name": name, "metre_from": metre_from, "origin": [round(x0 / metre, 3), round(y0 / metre, 3)], "size": [near(x1, x0), near(y1, y0)], "layers": [one for one in made if one["lines"] or one["things"]],
                "walls": [min(v for line in walls for v in line[::2]), min(v for line in walls for v in line[1::2]), max(v for line in walls for v in line[::2]), max(v for line in walls for v in line[1::2])] if walls else None,
                "words": [w[:4] for w in words[:4000]], "left_out": dict(self.left_out)}


def _box(lines: List[Points]) -> Tuple[float, float, float, float]:
    xs, ys = [p[0] for line in lines for p in line], [p[1] for line in lines for p in line]
    return min(xs), min(ys), max(xs), max(ys)


LINES = ("cold_water", "hot_water", "drainage", "vent", "rain", "gas", "fire", "heating", "power", "lighting", "data", "alarm", "air", "unknown")


def _words_to_lines(layers: List[Dict[str, Any]], words: List[List[Any]]) -> None:
    """ "Ø25" or "1:80" belongs to the pipe beside it: first of its own layer, and only if it has none there, of another one."""
    for text, x, y, high, name in words:
        about = said_beside(text)
        if not about:
            continue
        best: Optional[Tuple[bool, float, Dict[str, Any], int]] = None
        for layer in layers:
            if layer["kind"] not in LINES:
                continue
            for n, line in enumerate(layer["lines"]):
                # Words are written along their pipe, so one that only crosses them is further away than it looks
                away = min(_away(x, y, *line[i:i + 4]) + (ACROSS if abs(line[i + 2] - line[i]) < abs(line[i + 3] - line[i + 1]) else 0.0) for i in range(0, len(line) - 3, 2))
                one = (name not in (layer["name"], layer["color"]), away, layer, n)
                if away <= max(ALONG, 4 * high) + ACROSS and (best is None or one[:2] < best[:2]):
                    best = one
        if best:
            before = best[2]["said"].setdefault(str(best[3]), {"text": ""})
            for key, value in about.items():
                before.setdefault(key, value)
            before["text"] = f"{before['text']} {_clean(text)}".strip()[:120]


def _clean(text: str) -> str:
    return re.sub(r"%%c", "Ø", re.sub(r"%%d", "°", re.sub(r"%%p", "±", text, flags=re.IGNORECASE), flags=re.IGNORECASE), flags=re.IGNORECASE)


def _away(x: float, y: float, x0: float, y0: float, x1: float, y1: float) -> float:
    dx, dy = x1 - x0, y1 - y0
    long = dx * dx + dy * dy
    t = min(1.0, max(0.0, ((x - x0) * dx + (y - y0) * dy) / long)) if long else 0.0
    return math.hypot(x - x0 - t * dx, y - y0 - t * dy)


# ---- DXF ------------------------------------------------------------------------------------------------------------------------------------------------
_LINES = ("LINE", "LWPOLYLINE", "POLYLINE", "ARC", "CIRCLE", "ELLIPSE", "SPLINE")
_SOLIDS = {"3DSOLID": "solid bodies", "BODY": "solid bodies", "REGION": "areas", "SURFACE": "surfaces", "MESH": "surfaces", "3DFACE": "surfaces", "IMAGE": "pictures", "OLE2FRAME": "pictures", "HATCH": "hatchings", "DIMENSION": "measures", "ACAD_PROXY_ENTITY": "things of a special program"}
LARGE_BLOCK = 6.0  # metres: a larger block is a part of the building and no single thing


def _dxf(data: bytes) -> List[Dict[str, Any]]:
    from ezdxf import recover
    from ezdxf.lldxf.const import DXFError

    drawing = _Drawing()
    try:
        document, _ = recover.read(io.BytesIO(data))
        unit = _METRES.get(int(document.header.get("$INSUNITS", 0) or 0), 0.0)
        reader = _Entities(document, drawing, unit)
        reader.all(document.modelspace(), None, None)
    except (DXFError, KeyError, ValueError, TypeError, AttributeError, IndexError, ZeroDivisionError, RecursionError, UnicodeError) as exc:
        if isinstance(exc, ValueError) and str(exc) in (TOO_MUCH, NOTHING_IN_IT):
            raise
        raise ValueError("This DXF file cannot be read. Save it again as DXF (R2010 or later), please.") from exc
    xs = sorted(p[0] for one in drawing.layers.values() for line in one["lines"] for p in line)
    long = (_without_strays(xs)[1] - _without_strays(xs)[0]) * unit if len(xs) > 1 else 0.0
    return drawing.sheets(1 / unit, "units") if unit and 3 < long < 2000 else drawing.sheets(0.0, "no unit")


class _Entities:
    def __init__(self, document: Any, drawing: _Drawing, unit: float) -> None:
        self.document, self.drawing, self.unit = document, drawing, unit
        self.off: Dict[str, bool] = {}

    def _hidden(self, name: str) -> bool:
        if name not in self.off:
            layer = self.document.layers.get(name) if self.document.layers.has_entry(name) else None
            self.off[name] = layer is not None and (layer.is_off() or layer.is_frozen())
        return self.off[name]

    def _look(self, entity: Any, name: str, above: Any) -> Tuple[str, str]:
        """(colour, kind of line) as it is seen: its own, or that of its layer, or of the block it is in."""
        from ezdxf.colors import aci2rgb

        layer = self.document.layers.get(name) if self.document.layers.has_entry(name) else None
        color, style = entity.dxf.get("color", 256), str(entity.dxf.get("linetype", "BYLAYER"))
        if entity.rgb is not None:
            rgb = tuple(entity.rgb)
        else:
            if color == 0 and above is not None:
                return above
            number = abs(layer.color) if color in (0, 256) and layer is not None else color
            if color in (0, 256) and layer is not None and layer.rgb is not None:
                rgb = tuple(layer.rgb)
            else:
                rgb = (255, 255, 255) if number in (0, 7, 255, 256) else tuple(aci2rgb(number))
        if style.upper() in ("BYLAYER", "BYBLOCK"):
            style = str(layer.dxf.get("linetype", "")) if layer is not None else ""
        return INK if min(rgb) > 235 or max(rgb) < 20 else "#{:02x}{:02x}{:02x}".format(*rgb), "" if style.lower() == "continuous" else style[:40]

    def all(self, entities: Iterable[Any], inside: Optional[str], above: Any, into: Optional[List[Points]] = None, deep: int = 0) -> None:
        """`inside`: the layer of the block that holds them, which counts for what lies on layer 0 in it. `into`: the lines of one single thing."""
        for entity in entities:
            kind = entity.dxftype()
            own = str(entity.dxf.get("layer", "0"))
            name = inside if inside is not None and own == "0" else own
            if self._hidden(own) or self._hidden(name) or own.lower() == "defpoints" or entity.dxf.get("invisible", 0):
                continue
            if kind == "INSERT":
                self._block(entity, name, above, into, deep)
            elif kind in ("TEXT", "MTEXT", "ATTRIB"):
                self._text(entity, kind, name)
            elif kind in _LINES:
                color, style = self._look(entity, name, above)
                for points in self._points(entity):
                    if into is not None:
                        if kept := self.drawing.kept(points):
                            into.append(kept)
                    else:
                        self.drawing.line(self.drawing.layer(name, color, style), points)
            elif kind in ("MLINE",):
                self.all(entity.virtual_entities(), name, above, into, deep + 1)
            elif kind in _SOLIDS:
                self.drawing.left_out[_SOLIDS[kind]] += 1

    def _points(self, entity: Any) -> Iterable[List[Tuple[float, float, float]]]:
        from ezdxf.path import make_path

        path = make_path(entity)
        if not len(path):
            return
        ends = path.control_vertices()
        reach = max(max(p.x for p in ends) - min(p.x for p in ends), max(p.y for p in ends) - min(p.y for p in ends))
        points = [(p.x, -p.y, p.z) for p in path.flattening(max(reach / 200, 1e-4), 4)]
        thick = entity.dxf.get("const_width", 0) if entity.dxftype() == "LWPOLYLINE" else 0
        if thick and (thick * self.unit if self.unit else thick / max(reach, 1e-9)) > 0.03:  # a wall as one thick line
            for (x0, y0, z), (x1, y1, _) in zip(points, points[1:], strict=False):
                long = math.hypot(x1 - x0, y1 - y0)
                if long:
                    nx, ny = -(y1 - y0) / long * thick / 2, (x1 - x0) / long * thick / 2
                    yield [(x0 + nx, y0 + ny, z), (x1 + nx, y1 + ny, z), (x1 - nx, y1 - ny, z), (x0 - nx, y0 - ny, z), (x0 + nx, y0 + ny, z)]
            return
        yield points

    def _block(self, entity: Any, layer: str, above: Any, into: Optional[List[Points]], deep: int) -> None:
        if deep > 8:
            self.drawing.left_out["blocks inside of blocks"] += 1
            return
        look = self._look(entity, layer, above)
        for one in entity.multi_insert() if entity.mcount > 1 else [entity]:
            for words in one.attribs:
                self._text(words, "ATTRIB", layer)
            if into is not None:
                self.all(one.virtual_entities(), layer, look, into, deep + 1)
                continue
            lines: List[Points] = []
            name = str(one.dxf.name)
            known = thing_of(name)
            if known or self._is_small(one):
                self.all(one.virtual_entities(), layer, look, lines, deep + 1)
            if lines:
                place = one.dxf.insert
                self.drawing.layer(layer, *look)["things"].append({"name": name[:80], "x": place.x, "y": -place.y, "turn": float(one.dxf.get("rotation", 0) or 0), "lines": lines})
            else:
                self.all(one.virtual_entities(), layer, look, None, deep + 1)

    def _is_small(self, one: Any) -> bool:
        from ezdxf import bbox

        if guess(str(one.dxf.get("layer", "0"))) in ("walls", "columns", "doors", "windows", "stairs", "measures"):
            return False  # its lines are wanted one by one
        box = bbox.extents([one], fast=True)
        return bool(box.has_data) and max(box.size.x, box.size.y) * (self.unit or 0.001) < LARGE_BLOCK

    def _text(self, entity: Any, kind: str, layer: str) -> None:
        said = entity.plain_text() if kind == "MTEXT" else entity.dxf.text
        place = entity.dxf.insert
        if kind != "MTEXT" and entity.dxf.get("halign", 0) and entity.dxf.hasattr("align_point"):
            place = entity.dxf.align_point
        height = float(entity.dxf.get("char_height" if kind == "MTEXT" else "height", 0) or 0)
        for n, part in enumerate(one.strip() for one in str(said).split("\n") if one.strip()):
            corner = entity.dxf.get("attachment_point", 1) if kind == "MTEXT" else 1 if entity.dxf.get("halign", 0) == 0 else 5
            shift = 0.3 * height * len(part) * {1: 1, 2: 0, 0: -1}[corner % 3]  # `insert` is a corner or the middle
            if len(self.drawing.words) < 20_000:
                self.drawing.words.append((part[:200], place.x + shift, -(place.y - (n + (0 if corner > 3 else 0.5)) * 1.5 * height), height, layer))


# ---- PDF ------------------------------------------------------------------------------------------------------------------------------------------------
def _pdf(data: bytes) -> List[Dict[str, Any]]:
    import pypdfium2 as pdfium

    try:
        document = pdfium.PdfDocument(data)
    except pdfium.PdfiumError as exc:
        raise ValueError("This PDF cannot be read. If it has a password, save it without one, please.") from exc
    too_many(len(document), "pages")
    sheets: List[Dict[str, Any]] = []
    for n in range(len(document)):
        page, drawing = document[n], _Drawing()
        width, height = page.get_size()
        place = page.render(scale=1, grayscale=True, may_draw_forms=False).get_posconv(page) if 20 < width < 20_000 and 20 < height < 20_000 else None
        if place is None:
            raise ValueError("A page of this PDF has no usual size. Save it again, please.")
        pictures = _pdf_lines(page, drawing, place)
        if not any(one["lines"] for one in drawing.layers.values()):
            if pictures:
                raise ValueError(NOT_A_DRAWING)
            continue
        words = page.get_textpage()
        for i in range(min(words.count_rects(), 6000)):
            left, bottom, right, top = words.get_rect(i)
            said = words.get_text_bounded(left, bottom, right, top).strip()
            if said:
                x0, y0 = place.to_bitmap(left, top)
                x1, y1 = place.to_bitmap(right, bottom)
                drawing.words.append((said[:200], (x0 + x1) / 2, (y0 + y1) / 2, min(abs(y1 - y0), abs(x1 - x0)), _color_of_word(words, (left + right) / 2, (bottom + top) / 2, top - bottom)))
        scales = {int(m) for one in drawing.words for m in _SCALE.findall(one[0])} - {20, 30, 40, 60, 80}  # those are slopes of a drain
        metre = 72 / 0.0254 / scales.pop() if len(scales) == 1 else 0.0
        sheets += drawing.sheets(metre or 72 / 0.0254 / 100, "scale" if metre else "guess", f"page {n + 1}" if len(document) > 1 else "")
    if not sheets:
        raise ValueError(NOTHING_IN_IT)
    return sheets


def _color_of_word(words: Any, x: float, y: float, high: float) -> str:
    """The words about a pipe have the colour of the pipe in most drawings."""
    import ctypes

    import pypdfium2.raw as raw

    n = raw.FPDFText_GetCharIndexAtPos(words, x, y, high, high)
    r, g, b, a = (ctypes.c_uint() for _ in range(4))
    if n < 0 or not raw.FPDFText_GetFillColor(words, n, r, g, b, a):
        return ""
    return INK if max(r.value, g.value, b.value) < 40 else f"#{r.value:02x}{g.value:02x}{b.value:02x}"


def _pdf_lines(page: Any, drawing: _Drawing, place: Any) -> int:
    """Every line of the page with its layer, if the PDF has layers, and its colour. Gives how many pictures there are."""
    import ctypes

    import pypdfium2.raw as raw

    wide = ctypes.create_string_buffer(512)
    as_wide = ctypes.cast(wide, ctypes.POINTER(ctypes.c_ushort))
    size = ctypes.c_ulong()
    numbers = [ctypes.c_uint() for _ in range(4)]
    x, y = ctypes.c_float(), ctypes.c_float()

    def layer_of(one: Any) -> str:
        while one is not None:
            for i in range(raw.FPDFPageObj_CountMarks(one)):
                mark = raw.FPDFPageObj_GetMark(one, i)
                if raw.FPDFPageObjMark_GetName(mark, as_wide, 512, size) and wide.raw[:size.value].decode("utf-16-le", "replace").rstrip("\0") == "OC" and raw.FPDFPageObjMark_GetParamStringValue(mark, b"Name", as_wide, 512, size):
                    return wide.raw[:size.value].decode("utf-16-le", "replace").rstrip("\0")[:120]
            one = one.container
        return ""

    pictures = 0
    for one in page.get_objects(filter=[raw.FPDF_PAGEOBJ_PATH, raw.FPDF_PAGEOBJ_IMAGE], max_depth=6):
        if one.type == raw.FPDF_PAGEOBJ_IMAGE:
            pictures += 1
            continue
        fill, stroke = ctypes.c_int(), ctypes.c_int()
        raw.FPDFPath_GetDrawMode(one, fill, stroke)
        if not fill.value and not stroke.value:
            continue
        (raw.FPDFPageObj_GetStrokeColor if stroke.value else raw.FPDFPageObj_GetFillColor)(one, *numbers)
        r, g, b, a = (v.value for v in numbers)
        if a < 10 or min(r, g, b) > 245:  # white on white: it covers something
            continue
        color = INK if max(r, g, b) < 40 else f"#{r:02x}{g:02x}{b:02x}"
        matrices, outer = [one.get_matrix()], one.container
        while outer is not None:
            matrices.append(outer.get_matrix())
            outer = outer.container

        def at(px: float, py: float, matrices: Any = tuple(matrices)) -> Tuple[float, float]:
            for m in matrices:
                px, py = m.on_point(px, py)
            return place.to_bitmap(px, py)  # as a person sees the page, turned or not

        layer = drawing.layer(layer_of(one), color, "dashed" if raw.FPDFPageObj_GetDashCount(one) > 0 else "")
        points: List[Tuple[float, float]] = []
        curve: List[Tuple[float, float]] = []
        for i in range(raw.FPDFPath_CountSegments(one)):
            segment = raw.FPDFPath_GetPathSegment(one, i)
            raw.FPDFPathSegment_GetPoint(segment, x, y)
            here, kind = at(x.value, y.value), raw.FPDFPathSegment_GetType(segment)
            if kind == raw.FPDF_SEGMENT_MOVETO:
                drawing.line(layer, points)
                points, curve = [here], []
            elif kind == raw.FPDF_SEGMENT_BEZIERTO:
                curve.append(here)
                if len(curve) == 3 and points:
                    p0, (p1, p2, p3) = points[-1], curve
                    points += [tuple((1 - t) ** 3 * p0[k] + 3 * (1 - t) ** 2 * t * p1[k] + 3 * (1 - t) * t * t * p2[k] + t ** 3 * p3[k] for k in (0, 1)) for t in (j / 8 for j in range(1, 9))]  # type: ignore[misc]
                    curve = []
            else:
                points.append(here)
            if raw.FPDFPathSegment_GetClose(segment) and points:
                points.append(points[0])
        drawing.line(layer, points)
    return pictures


# ---- SVG ------------------------------------------------------------------------------------------------------------------------------------------------
_INKSCAPE = "{http://www.inkscape.org/namespaces/inkscape}"
_COLOR_NAMES = {"black": INK, "white": "", "none": "", "red": "#ff0000", "green": "#008000", "blue": "#0000ff", "yellow": "#ffff00", "orange": "#ffa500", "brown": "#a52a2a", "purple": "#800080", "magenta": "#ff00ff", "cyan": "#00ffff", "gray": "#808080", "grey": "#808080", "currentcolor": INK}
_NUMBER = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_LONG = {"mm": 0.001, "cm": 0.01, "m": 1.0, "in": 0.0254, "pt": 0.0254 / 72, "pc": 0.0254 / 6}


def _svg_color(said: str) -> str:
    said = said.strip().lower()
    if found := re.fullmatch(r"#([0-9a-f]{3}|[0-9a-f]{6})", said):
        code = found[1] if len(found[1]) == 6 else "".join(2 * c for c in found[1])
    elif found := re.fullmatch(r"rgb\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)\s*\)", said):
        code = "".join(f"{min(255, int(v)):02x}" for v in found.groups())
    else:
        return _COLOR_NAMES.get(said, INK)
    values = [int(code[i:i + 2], 16) for i in (0, 2, 4)]
    return "" if min(values) > 245 else INK if max(values) < 40 else f"#{code}"


def _svg(data: bytes) -> List[Dict[str, Any]]:
    import xml.etree.ElementTree as ET  # nosec B405 - a file with its own entities is refused before

    if re.search(rb"<!(?:DOCTYPE[^>]*\[|ENTITY)", data, re.IGNORECASE):
        raise ValueError("This SVG has definitions of its own that are not read. Save it as a plain SVG, please.")
    try:
        root = ET.fromstring(data)  # nosec B314
    except ET.ParseError as exc:
        raise ValueError("This SVG cannot be read. Save it again, please.") from exc
    drawing, styles = _Drawing(), _hiding("".join(s.text or "" for s in root.iter() if str(s.tag).rpartition("}")[2] == "style"))

    def style_of(node: Any, key: str) -> str:
        found = re.search(rf"(?:^|;)\s*{key}\s*:\s*([^;]+)", node.get("style") or "")
        return (found[1] if found else node.get(key) or "").strip()

    def walk(node: Any, m: Any, above: List[Any], layer: str, color: str, fill: str) -> None:
        name = str(node.tag).rpartition("}")[2]
        if len(above) > 60 or name in ("defs", "clipPath", "mask", "symbol", "metadata", "style", "script", "foreignObject", "pattern", "marker"):
            return
        way = [*above, node]
        looks: Dict[str, str] = {k: str(node.get(k)).strip() for k in ("display", "visibility", "opacity") if node.get(k)}
        for path, says in styles:
            if _fits(path, way):
                looks.update(says)
        looks.update(_says(node.get("style") or ""))
        if looks.get("display") == "none" or looks.get("visibility") in ("hidden", "collapse") or re.fullmatch(r"(?:0+\.?0*|\.0+)%?", looks.get("opacity", "1")):
            return
        m = _times(m, _transform(node.get("transform", "")))
        color, fill = style_of(node, "stroke") or color, style_of(node, "fill") or fill
        if name == "g" and (node.get(f"{_INKSCAPE}groupmode") == "layer" or not layer):
            layer = (node.get(f"{_INKSCAPE}label") or node.get("data-name") or node.get("id") or layer)[:120]

        def at(px: float, py: float) -> Tuple[float, float]:
            return m[0] * px + m[2] * py + m[4], m[1] * px + m[3] * py + m[5]

        def number(key: str) -> float:
            found = _NUMBER.match((node.get(key) or "0").strip())
            return float(found.group(0)) if found else 0.0

        lines: List[List[Tuple[float, float]]] = []
        if name == "line":
            lines = [[(number("x1"), number("y1")), (number("x2"), number("y2"))]]
        elif name == "rect":
            x, y, w, h = (number(k) for k in ("x", "y", "width", "height"))
            if w > 0 and h > 0 and node.get("width", "").strip()[-1:] != "%":
                lines = [[(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)]]
        elif name in ("polyline", "polygon"):
            v = [float(one) for one in _NUMBER.findall(node.get("points") or "")]
            points = list(zip(v[::2], v[1::2], strict=False))
            lines = [points + points[:1] if name == "polygon" else points]
        elif name == "path":
            lines = _path(node.get("d") or "")
        elif name in ("circle", "ellipse"):
            rx, ry = (number("r"), number("r")) if name == "circle" else (number("rx"), number("ry"))
            lines = [[(number("cx") + rx * math.cos(k * math.pi / 8), number("cy") + ry * math.sin(k * math.pi / 8)) for k in range(17)]]
        elif name == "text":
            size = number("font-size") or float((re.search(r"font-size:\s*([\d.]+)", node.get("style") or "") or [0, 12])[1])
            for k, said in enumerate(one.strip() for one in [node.text or "", *("".join(t.itertext()) for t in node if str(t.tag).endswith("tspan"))]):
                if said:
                    middle = {"middle": 0.0, "end": -1.0}.get(style_of(node, "text-anchor"), 1.0) * 0.28 * size * len(said)
                    drawing.words.append((said[:200], *at(number("x") + middle, number("y") - 0.35 * size + max(0, k - 1) * 1.2 * size), size * math.hypot(m[0], m[1]), layer))
        seen = _svg_color(color) if color and color != "none" else _svg_color(fill) if fill != "none" else ""
        if lines and seen:
            kept = drawing.layer(layer, seen, "dashed" if style_of(node, "stroke-dasharray") not in ("", "none") else "")
            for points in lines:
                drawing.line(kept, [at(*p) for p in points])
        for child in node:
            walk(child, m, way, layer, color, fill)

    walk(root, (1, 0, 0, 1, 0, 0), [], "", "", "")
    # A width in millimetres with a viewBox says how large the sheet is. A whole building in its true size is rarely drawn so, but then it is exact.
    box, long = [float(v) for v in _NUMBER.findall(root.get("viewBox") or "")], re.fullmatch(r"\s*([\d.]+)\s*(mm|cm|m|in|pt|pc)\s*", root.get("width") or "")
    metre = box[2] / (float(long[1]) * _LONG[long[2]]) if len(box) == 4 and long and float(long[1]) else 0.0
    scales = {int(v) for one in drawing.words for v in _SCALE.findall(one[0])} - {20, 30, 40, 60, 80}
    if metre and len(scales) == 1:
        return drawing.sheets(metre / scales.pop(), "scale")
    return drawing.sheets(metre, "units") if metre and box[2] / metre > 3 else drawing.sheets(0.0, "guess")


def main() -> None:
    kind, seconds, memory = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    limit_this_program(seconds, memory)
    answer: Dict[str, Any]
    try:
        answer = {"pages": {"dxf": _dxf, "pdf": _pdf, "svg": _svg}[kind](sys.stdin.buffer.read())}
    except MemoryError:
        answer = {"problem": TOO_MUCH}
    except ValueError as exc:
        answer = {"problem": str(exc)}
    sys.stdout.write(json.dumps(answer, separators=(",", ":")))


if __name__ == "__main__":
    main()

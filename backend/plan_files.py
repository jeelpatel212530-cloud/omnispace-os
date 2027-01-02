"""
A file with a floor plan, as somebody uploads it: a photo, a scan, a PDF, a CAD drawing (DXF) or an SVG. What comes out is the same for
all of them: for each sheet a straightened picture, the outlines of its rooms, the words in it, and how large a metre is if it says so.

Everything is read by a separate program with limits, like the documents in backend/file_reading.py: a file from outside may be broken,
or made to do harm. `python -m backend.plan_files picture` reads one from its input.
"""

from __future__ import annotations

import base64
import functools
import io
import json
import math
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from backend.file_reading import MOST_BYTES, limit_this_program, read_apart

CORES = min(4, os.cpu_count() or 1)  # that the words of a picture are read with (backend/word_reading.py)
SECONDS, MEMORY = 75.0, 2_500_000_000
NETS_NEED = 1_000_000_000  # bytes of memory that a server must have for the nets (backend/wall_model.py, backend/word_reading.py) beside the app itself
MOST_SHEETS = 8
TIME_FOR_WORDS = 50.0  # seconds after which the words of no further plan are read: then a language model or a person does it
MOST_SHAPES = 400_000  # lines in a drawing
KINDS = {**dict.fromkeys(("png", "jpg", "jpeg", "webp", "bmp", "gif", "tif", "tiff"), "picture"), "pdf": "pdf", "dxf": "dxf", "svg": "svg"}
ACCEPTED = "a photo or picture (PNG, JPG, WebP, TIFF, BMP, GIF), a PDF, a CAD drawing (DXF) or an SVG"
_SAVE_AS = {
    "dwg": "DWG is a closed format of AutoCAD. Save the drawing as DXF or PDF there, please.",
    "rvt": "Revit files cannot be read. Export the floor plan as DXF or PDF, please.",
    "ifc": "IFC models cannot be read. Export the floor plans as DXF or PDF, please.",
    "skp": "SketchUp files cannot be read. Export the floor plan as DXF or PDF, please.",
    "heic": "HEIC pictures cannot be read. Send the photo as JPEG: on an iPhone, choose Settings, Camera, Formats, Most Compatible.",
    "docx": "Save the document as PDF, please. Then the plan in it can be read.",
    "pptx": "Save the slides as PDF, please. Then the plan in them can be read.",
    "zip": "Take the plan out of the zip file first, please.",
}
_SAVE_AS |= {"heif": _SAVE_AS["heic"], "doc": _SAVE_AS["docx"], "ppt": _SAVE_AS["pptx"], "dwf": _SAVE_AS["dwg"], "dgn": _SAVE_AS["dwg"], "rar": _SAVE_AS["zip"], "7z": _SAVE_AS["zip"]}
NO_LINES = "There are no lines of a floor plan in this file. Look whether the layer with the walls is switched on, and save it again. Or describe the building in words above."
Text = Tuple[str, float, float, float]  # words, x and y of the middle, height
_CUTS = {**dict.fromkeys((b"\x89PNG", b"\xff\xd8\xff", b"RIFF", b"GIF8", b"BM", b"II*\x00", b"MM\x00*"), "picture"), b"%PDF": "pdf"}


@functools.cache
def has_room_for_nets() -> bool:
    """On a smaller server the system would stop the whole app in the middle of a plan. There plans are read by the rules alone, and names are typed by a person."""
    most = []
    for file in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):  # what a container may use
        try:
            most.append(int(Path(file).read_text()))
        except (OSError, ValueError):  # not in a container, or "max"
            continue
    try:
        most.append(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES"))
    except (AttributeError, OSError, ValueError):  # Windows
        pass
    return min(most, default=NETS_NEED) >= NETS_NEED


def read_plan(name: str, data: bytes) -> List[Dict[str, Any]]:
    """The sheets of a file: {"name", "picture" (JPEG as base64), "size", "rooms", "texts", "metre", "metre_from", "door", "no_net" (why the rules had to read it alone, or nothing)}."""
    return [dict(sheet) for sheet in read_apart(checked_kind(name, data), data, "backend.plan_files", SECONDS, MEMORY, CORES)]


def checked_kind(name: str, data: bytes) -> str:
    """What kind of file it is, by what is in it. Raises for what cannot be read."""
    if len(data) > MOST_BYTES:
        raise ValueError(f"This file is too large. At most {MOST_BYTES // 1_000_000} MB, please.")
    ending = name.lower().rpartition(".")[2]
    if ending in _SAVE_AS:
        raise ValueError(_SAVE_AS[ending])
    kind = next((k for start, k in _CUTS.items() if data.startswith(start)), None) or KINDS.get(ending, "")
    if not kind or (kind == "picture" and not any(data.startswith(start) for start in _CUTS)):
        raise ValueError(f"This is not a plan that can be read. Send {ACCEPTED}.")
    return kind


# ----------------------------------------------------------------------
# The other program
# ----------------------------------------------------------------------
def too_many(there: int, what: str) -> None:
    if there > MOST_SHEETS:
        raise ValueError(f"This file has {there} {what}, and a plan can be read from {MOST_SHEETS} floors at most. Keep only the floor plans, or fewer of them, and send the file again.")


def _sheets(name: str, picture: Any, flat: bool, texts: Iterable[Text] = (), metre: float = 0.0, metre_from: str = "") -> List[Dict[str, Any]]:
    """`texts` and `metre` in the pixels of `picture`. Several plans beside each other on one sheet become one sheet each."""
    from backend.pictures import jpeg
    from backend.plan_labels import read_and_used
    from backend.plan_sight import find
    from backend.wall_model import why_not

    began = time.monotonic()
    plans = find(picture, flat)  # rooms and words have their place in a picture of 1600 pixels, also where a larger one is kept to read the names in
    too_many(len(plans), "floors on one sheet")
    boxes = [(p.place[0], p.place[1], p.place[0] + p.picture.shape[1] / p.place[2], p.place[1] + p.picture.shape[0] / p.place[2]) for p in plans]
    words = list(texts) if flat else []  # a photo is turned and straightened, so its words have no place of their own
    sheets = []
    for n, plan in enumerate(plans):
        left, top, zoom = plan.place
        sheets.append({
            "name": name, "picture": base64.b64encode(jpeg(plan.picture if plan.fine is None else plan.fine, 72 if plan.fine is None else 64)).decode(), "size": list(plan.picture.shape[::-1]), "wall": round(plan.wall, 1), "door": plan.door, "rooms": plan.rooms,
            "texts": [[t, round((x - left) * zoom, 1), round((y - top) * zoom, 1), round(h * zoom, 1)] for t, x, y, h in words if _nearest(boxes, x, y) == n],
            "metre": round(metre * zoom, 3) if flat else 0.0, "metre_from": metre_from if flat else "", "no_net": why_not()})
        if plan.openings is not None:  # somebody looked for doors, windows and stairs
            sheets[-1].update(openings=[[kind, *(round(v, 1) for v in ends), sure] for kind, *ends, sure in plan.openings], stairs=[[round(v, 1) for v in box] for box in plan.stairs or []])
        if not flat and len(plan.rooms) > 1 and time.monotonic() - began < TIME_FOR_WORDS:  # a picture has no words of its own: they are read
            rooms, said, large = read_and_used(plan.picture, plan.fine, plan.rooms, plan.wall, plan.words)
            sheets[-1].update(rooms=rooms, read={str(n): [words, round(sure, 2)] for n, (words, sure) in said.items()}, metre=round(large, 3), metre_from="measures" if large else "")
        if plan.things:
            sheets[-1]["things"] = _what_stands_where(plan.rooms, plan.things, sheets[-1]["rooms"])
    return sheets


def _what_stands_where(seen: List[Any], things: List[Dict[str, float]], rooms: List[Any]) -> Dict[str, Dict[str, float]]:
    """What stands in each room, also after names have added rooms. Not for a space that was cut in two: nobody knows in which part it stands."""
    def same(a: Any, b: Any) -> bool:
        both = sum(max(0.0, min(x + w, u + p) - max(x, u)) * max(0.0, min(y + d, v + q) - max(y, v)) for x, y, w, d in a for u, v, p, q in b)
        return bool(both > 0.7 * max(sum(w * d for _, _, w, d in a), sum(w * d for _, _, w, d in b)))

    return {str(n): stands for n, room in enumerate(rooms) for old, stands in zip(seen, things, strict=True) if stands and same(room, old)}


def _nearest(boxes: List[Any], x: float, y: float) -> int:
    return min(range(len(boxes)), key=lambda n: max(boxes[n][0] - x, x - boxes[n][2], 0) + max(boxes[n][1] - y, y - boxes[n][3], 0))


def _picture(data: bytes) -> List[Dict[str, Any]]:
    from backend import pictures

    try:
        pages = pictures.opened(data, MOST_SHEETS + 1)
    except pictures.TooLarge as exc:
        raise ValueError("This picture is too large. Save it smaller, please.") from exc
    except pictures.NotReadable as exc:
        raise ValueError("This picture cannot be read. Open it and save it again as PNG or JPG, please.") from exc
    if len(pages) > MOST_SHEETS:
        raise ValueError(f"This file has more than {MOST_SHEETS} pages, and a plan can be read from {MOST_SHEETS} floors at most. Keep only the floor plans, and send the file again.")
    if min(pages[0].shape) < 200:
        raise ValueError("This picture is too small to read. Use one with at least 800 pixels on its longer side, please.")
    return [sheet for n, page in enumerate(pages, 1) for sheet in _sheets(f"page {n}" if len(pages) > 1 else "", _dark_on_light(page), False)]


def _dark_on_light(grey: Any) -> Any:
    """A real blueprint has white lines on blue: turned round. A photo in poor light is dark as well, but its lines are darker still."""
    import numpy as np

    from backend.plan_sight import fitted, flattened, stand_out

    sheet = flattened(grey)  # not the dark table under it
    counts = np.bincount(sheet.ravel().astype(np.uint8), minlength=256)
    # The paper is the most common brightness. If much more of the rest is lighter than darker, the lines are light.
    value = int((counts.cumsum() >= counts.sum() / 2).argmax())
    dark, light = counts[:max(0, value - 25)].sum(), counts[value + 25:].sum()
    if value >= 150 or light <= 1.5 * dark:
        return grey
    lines = stand_out(fitted(sheet, 1200) if max(sheet.shape) > 1200 else sheet)
    return 255 - grey if lines > 0 else grey


_SCALE = re.compile(r"(?<![\d:.])1\s*[:/]\s*(\d{2,4})(?![\d:.])")


def _pdf(data: bytes) -> List[Dict[str, Any]]:
    import pypdfium2 as pdfium

    try:
        document = pdfium.PdfDocument(data)
    except pdfium.PdfiumError as exc:
        raise ValueError("This PDF cannot be read. If it has a password, save it without one, please.") from exc
    too_many(len(document), "pages")
    sheets = []
    for n in range(len(document)):
        page = document[n]
        width, height = page.get_size()
        if not (20 < width < 20_000 and 20 < height < 20_000):
            raise ValueError("A page of this PDF has no usual size. Save it again, please.")
        zoom = 2400 / max(width, height)
        drawn = page.render(scale=zoom, grayscale=True, may_draw_forms=False)
        picture, place = drawn.to_numpy(), drawn.get_posconv(page)
        texts: List[Text] = []
        words = page.get_textpage()
        for i in range(min(words.count_rects(), 6000)):
            left, bottom, right, top = words.get_rect(i)
            said = words.get_text_bounded(left, bottom, right, top).strip()
            if said:
                texts.append((said[:200], *place.to_bitmap((left + right) / 2, (bottom + top) / 2), (top - bottom) * zoom))  # as a person sees the page, turned or not
        scales = {int(m) for t, *_ in texts for m in _SCALE.findall(t)}
        # On a page of its true size one point is 1/72 of an inch.
        metre = zoom * 72 / 0.0254 / scales.pop() if len(scales) == 1 else 0.0
        sheets.extend(_sheets(f"page {n + 1}" if len(document) > 1 else "", picture, _is_drawn(page), texts, metre, "scale" if metre else ""))
    return sheets


def _is_drawn(page: Any) -> bool:
    """Made by a drawing program, so its lines are straight and its words lie where they say. A scan is one large picture, sometimes with a few lines or hidden words of its own."""
    import pypdfium2.raw as raw

    lines = sum(1 for _ in zip(range(41), page.get_objects(filter=[raw.FPDF_PAGEOBJ_PATH], max_depth=4), strict=False))
    if not lines or lines > 40:
        return lines > 40
    whole, covered = page.get_width() * page.get_height(), 0.0
    for one in page.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE], max_depth=4):
        left, bottom, right, top = one.get_bounds()
        covered = max(covered, (right - left) * (top - bottom))
    return covered < 0.25 * whole


class _Paper:
    """Lines and words with their own coordinates, drawn on a sheet when all are there. y goes down."""

    def __init__(self) -> None:
        self.lines: List[List[Tuple[float, float]]] = []
        self.texts: List[Text] = []

    def line(self, points: Iterable[Tuple[float, float]]) -> None:
        kept = [(float(x), float(y)) for x, y in points]
        if len(kept) > 1 and all(math.isfinite(v) for p in kept for v in p):
            self.lines.append(kept)
            if len(self.lines) > MOST_SHAPES:
                raise ValueError("There is too much in this drawing. Save only the floor plan, please.")

    def enough(self) -> bool:
        """Four walls, whether they are four lines or one line around a room."""
        return sum(len(line) - 1 for line in self.lines) >= 4

    def sheets(self, metre: float = 0.0, metre_from: str = "") -> List[Dict[str, Any]]:
        """Each plan in the drawing as large as possible: programs often put all floors beside each other."""
        if not self.enough():
            raise ValueError(NO_LINES)
        groups = sorted(_apart(self.lines), key=len, reverse=True)
        groups = [g for g in groups if len(g) > max(8, len(groups[0]) / 12)] or groups[:1]
        too_many(len(groups), "plans beside each other")
        boxes = [(min(p[0] for line in g for p in line), min(p[1] for line in g for p in line), max(p[0] for line in g for p in line), max(p[1] for line in g for p in line)) for g in groups]
        order = sorted(range(len(groups)), key=lambda n: (round(boxes[n][1] / (max(b[3] - b[1] for b in boxes) or 1)), boxes[n][0]))
        out = []
        for n in order:
            one = _Paper()
            one.lines, one.texts = groups[n], [t for t in self.texts if _nearest(boxes, t[1], t[2]) == n]
            out += one._sheet(metre, metre_from)
        return out

    def _sheet(self, metre: float, metre_from: str) -> List[Dict[str, Any]]:
        import numpy as np

        from backend import pictures

        xs, ys = sorted(p[0] for line in self.lines for p in line), sorted(p[1] for line in self.lines for p in line)
        # A forgotten line far away would make the plan tiny.
        x0, x1 = _without_strays(xs)
        y0, y1 = _without_strays(ys)
        longest = max(x1 - x0, y1 - y0)
        if longest <= 0:
            raise ValueError(NO_LINES)
        zoom, edge = 1440 / longest, 80
        picture = np.full((round((y1 - y0) * zoom) + 2 * edge, round((x1 - x0) * zoom) + 2 * edge), 255, np.uint8)

        def at(x: float, y: float) -> Tuple[float, float]:
            return (min(max((x - x0) * zoom, -9e3), 9e3) + edge, min(max((y - y0) * zoom, -9e3), 9e3) + edge)

        for line in self.lines:
            pictures.lines(picture, [at(*p) for p in line])
        return _sheets("", picture, True, [(t, *at(x, y), h * zoom) for t, x, y, h in self.texts[:6000]], metre * zoom, metre_from)


def _apart(lines: List[List[Tuple[float, float]]], deep: int = 0) -> List[List[List[Tuple[float, float]]]]:
    """Groups of lines with an empty band between them that goes through the whole drawing."""
    if len(lines) < 24 or deep > 12:
        return [lines]
    ranges = [[(min(p[axis] for p in line), max(p[axis] for p in line)) for line in lines] for axis in (0, 1)]
    size = [max(b for _, b in r) - min(a for a, _ in r) for r in ranges]
    longest = max(size)
    # A frame, or a line that divides the sheet, goes over the whole of it. It would hold everything together.
    inside = [n for n in range(len(lines)) if not any(ranges[k][n][1] - ranges[k][n][0] > 0.93 * size[k] for k in (0, 1))] if deep == 0 else list(range(len(lines)))
    if len(inside) < 24:
        return [lines]
    for spans in ranges:
        order = sorted(inside, key=lambda n: spans[n][0])
        end = spans[order[0]][1]
        for k, n in enumerate(order):
            if spans[n][0] - end > 0.03 * longest:
                return _apart([lines[i] for i in order[:k]], deep + 1) + _apart([lines[i] for i in order[k:]], deep + 1)
            end = max(end, spans[n][1])
    return [lines]


def _without_strays(values: List[float]) -> Tuple[float, float]:
    low, high = values[len(values) // 100], values[-1 - len(values) // 100]
    spread = max(high - low, 1e-9)
    inside = [v for v in values if low - 0.6 * spread <= v <= high + 0.6 * spread]
    return inside[0], inside[-1]


_METRES = {1: 0.0254, 2: 0.3048, 4: 0.001, 5: 0.01, 6: 1.0, 10: 0.9144, 14: 0.1}  # $INSUNITS


def _dxf(data: bytes) -> List[Dict[str, Any]]:
    from ezdxf import recover
    from ezdxf.disassemble import recursive_decompose
    from ezdxf.lldxf.const import DXFError
    from ezdxf.path import make_path

    paper = _Paper()
    try:
        document, _ = recover.read(io.BytesIO(data))
        for entity in recursive_decompose(document.modelspace()):
            kind = entity.dxftype()
            layer = document.layers.get(entity.dxf.layer) if document.layers.has_entry(entity.dxf.layer) else None
            if (layer is not None and (layer.is_off() or layer.is_frozen())) or re.search(r"defpoint|dim|hatch|grid|axis|centre ?line|center ?line", str(entity.dxf.layer), re.IGNORECASE):
                continue
            if kind in ("TEXT", "MTEXT", "ATTRIB"):
                said = entity.plain_text() if kind == "MTEXT" else entity.dxf.text
                place = entity.dxf.insert
                height = float(entity.dxf.get("char_height" if kind == "MTEXT" else "height", 0) or 0)
                lines = [part.strip() for part in str(said).split("\n") if part.strip()]
                for n, part in enumerate(lines):
                    corner = entity.dxf.get("attachment_point", 1) if kind == "MTEXT" else 1 if entity.dxf.get("halign", 0) == 0 else 5
                    shift = 0.3 * height * len(part) * {1: 1, 2: 0, 0: -1}[corner % 3]  # `insert` is a corner or the middle
                    paper.texts.append((part[:200], place.x + shift, -(place.y - (n + (0 if corner > 3 else 0.5)) * 1.5 * height), height))
            elif kind in ("LINE", "LWPOLYLINE", "POLYLINE", "ARC", "CIRCLE", "ELLIPSE", "SPLINE"):
                path = make_path(entity)
                if len(path):
                    paper.line((p.x, -p.y) for p in path.flattening(max(path.start.distance(path.control_vertices()[-1]) / 50, 1e-3), 4))
    except (DXFError, KeyError, ValueError, TypeError, AttributeError, IndexError, ZeroDivisionError, RecursionError, UnicodeError) as exc:
        if isinstance(exc, ValueError) and str(exc).startswith("There"):
            raise
        raise ValueError("This DXF file cannot be read. Save it again as DXF (R2010 or later), please.") from exc
    if not paper.enough():
        raise ValueError(NO_LINES)
    unit = _METRES.get(int(document.header.get("$INSUNITS", 0) or 0), 0.0)
    xs = sorted(p[0] for line in paper.lines for p in line)
    long = _without_strays(xs)[1] - _without_strays(xs)[0]
    if not unit or not 3 < long * unit < 2000:  # nothing is said, or it cannot be: a building is between 3 metres and 2 kilometres long
        return paper.sheets(1.0, "no unit")
    return paper.sheets(1 / unit, "units")


_NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
Matrix = Tuple[float, float, float, float, float, float]


def _times(m: Matrix, n: Matrix) -> Matrix:
    return (m[0] * n[0] + m[2] * n[1], m[1] * n[0] + m[3] * n[1], m[0] * n[2] + m[2] * n[3], m[1] * n[2] + m[3] * n[3], m[0] * n[4] + m[2] * n[5] + m[4], m[1] * n[4] + m[3] * n[5] + m[5])


def _transform(text: str) -> Matrix:
    out: Matrix = (1, 0, 0, 1, 0, 0)
    for name, inside in re.findall(r"(\w+)\s*\(([^)]*)\)", text or ""):
        v = [float(n) for n in re.findall(_NUMBER, inside)]
        step: Optional[Matrix] = None
        if name == "matrix" and len(v) == 6:
            step = (v[0], v[1], v[2], v[3], v[4], v[5])
        elif name == "translate" and v:
            step = (1, 0, 0, 1, v[0], v[1] if len(v) > 1 else 0)
        elif name == "scale" and v:
            step = (v[0], 0, 0, v[1] if len(v) > 1 else v[0], 0, 0)
        elif name == "rotate" and v:
            c, s = math.cos(math.radians(v[0])), math.sin(math.radians(v[0]))
            step = (c, s, -s, c, 0, 0)
            if len(v) == 3:
                step = _times(_times((1, 0, 0, 1, v[1], v[2]), step), (1, 0, 0, 1, -v[1], -v[2]))
        if step:
            out = _times(out, step)
    return out


_HIDES = ("display", "visibility", "opacity")


def _says(style: str) -> Dict[str, str]:
    """What a style says about being seen: "stroke: red; display: none"."""
    pairs = (one.partition(":") for one in style.split(";"))
    return {k.strip().lower(): v.replace("!important", "").strip().lower() for k, _, v in pairs if k.strip().lower() in _HIDES}


def _hiding(css: str) -> List[Tuple[List[str], Dict[str, str]]]:
    """The rules of the style sheets of an SVG that hide something or show it again, in their order: ([part of the selector for each level], what they say)."""
    css = re.sub(r"/\*.*?\*/", "", css[:500_000], flags=re.DOTALL)
    css = re.sub(r"@[^{};]*(?:;|\{(?:[^{}]*\{[^{}]*\})*[^{}]*\})", "", css)  # for printing, fonts and the like
    return [(re.sub(r"\s*>\s*", " ", selector).split(), says) for selectors, inside in re.findall(r"([^{}]+)\{([^{}]*)\}", css) if (says := _says(inside)) for selector in selectors.split(",")]


def _fits(path: List[str], way: List[Any]) -> bool:
    """Whether a selector like "g.old line" means the last one of these nodes, each inside of the one before."""
    def one(selector: str, node: Any) -> bool:
        parts = re.fullmatch(r"(\*|[\w-]+)?((?:[.#][\w-]+)*)", selector)
        if not parts:
            return False
        marks = {f".{c}" for c in (node.get("class") or "").split()} | {f"#{node.get('id')}"}
        return parts[1] in (None, "*", str(node.tag).rpartition("}")[2]) and set(re.findall(r"[.#][\w-]+", parts[2])) <= marks

    if not path or not one(path[-1], way[-1]):
        return False
    left = path[:-1]
    for node in reversed(way[:-1]):
        if left and one(left[-1], node):
            left = left[:-1]
    return not left


def _svg(data: bytes) -> List[Dict[str, Any]]:
    import xml.etree.ElementTree as ET  # nosec B405 - a file with its own entities is refused before

    if re.search(rb"<!(?:DOCTYPE[^>]*\[|ENTITY)", data, re.IGNORECASE):
        raise ValueError("This SVG has definitions of its own that are not read. Save it as a plain SVG, please.")
    try:
        root = ET.fromstring(data)  # nosec B314
    except ET.ParseError as exc:
        raise ValueError("This SVG cannot be read. Save it again, please.") from exc
    paper, styles = _Paper(), _hiding("".join(s.text or "" for s in root.iter() if str(s.tag).rpartition("}")[2] == "style"))

    def walk(node: Any, m: Matrix, above: List[Any], hidden: bool) -> None:
        if len(above) > 60:
            return
        name = str(node.tag).rpartition("}")[2]
        if name in ("defs", "clipPath", "mask", "symbol", "metadata", "style", "script", "foreignObject", "pattern", "marker"):
            return
        way = [*above, node]
        looks = {k: str(node.get(k)).strip() for k in _HIDES if node.get(k)}
        for path, says in styles:
            if _fits(path, way):
                looks.update(says)
        looks.update(_says(node.get("style") or ""))
        if looks.get("display") == "none" or re.fullmatch(r"(?:0+\.?0*|\.0+)%?", looks.get("opacity", "1")):
            return
        hidden = looks["visibility"] != "visible" if looks.get("visibility") in ("hidden", "collapse", "visible") else hidden  # a visible part of a hidden group is seen
        m = _times(m, _transform(node.get("transform", "")))

        def at(x: float, y: float) -> Tuple[float, float]:
            return m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]

        def number(key: str) -> float:
            found = re.match(_NUMBER, (node.get(key) or "0").strip())
            return float(found.group(0)) if found else 0.0

        if hidden:
            pass
        elif name == "line":
            paper.line([at(number("x1"), number("y1")), at(number("x2"), number("y2"))])
        elif name == "rect":
            x, y, w, h = (number(k) for k in ("x", "y", "width", "height"))
            if w > 0 and h > 0 and node.get("width", "").strip()[-1:] != "%":
                paper.line([at(x, y), at(x + w, y), at(x + w, y + h), at(x, y + h), at(x, y)])
        elif name in ("polyline", "polygon"):
            v = [float(n) for n in re.findall(_NUMBER, node.get("points") or "")]
            points = [at(*p) for p in zip(v[::2], v[1::2], strict=False)]
            paper.line(points + points[:1] if name == "polygon" else points)
        elif name == "path":
            for points in _path(node.get("d") or ""):
                paper.line(at(*p) for p in points)
        elif name == "text":
            size = number("font-size") or float((re.search(r"font-size:\s*([\d.]+)", node.get("style") or "") or [0, 12])[1])
            rows = [(node, node.text or "")] + [(t, "".join(t.itertext())) for t in node if str(t.tag).endswith("tspan")]
            for k, (one, said) in enumerate(rows):
                if said.strip():
                    x = float((re.match(_NUMBER, one.get("x") or node.get("x") or "0") or ["0"])[0])
                    y = float((re.match(_NUMBER, one.get("y") or node.get("y") or "0") or ["0"])[0]) + (max(0, k - 1) * 1.2 * size if one is not node and not one.get("y") else 0)
                    anchor = node.get("text-anchor") or (re.search(r"text-anchor:\s*(\w+)", node.get("style") or "") or [0, "start"])[1]
                    middle = {"middle": 0.0, "end": -1.0}.get(str(anchor), 1.0) * 0.28 * size * len(said.strip())
                    paper.texts.append((said.strip()[:200], *at(x + middle, y - 0.35 * size), size * math.hypot(m[0], m[1])))
        for child in node:
            walk(child, m, way, hidden)

    walk(root, (1, 0, 0, 1, 0, 0), [], False)
    return paper.sheets()


def _path(d: str) -> List[List[Tuple[float, float]]]:
    """The points of a path. A curve becomes the line to its end."""
    out: List[List[Tuple[float, float]]] = []
    now, start = (0.0, 0.0), (0.0, 0.0)
    takes = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7}
    for letter, inside in re.findall(r"([MmLlHhVvCcSsQqTtAaZz])([^MmLlHhVvCcSsQqTtAaZz]*)", d[:2_000_000]):
        big, own = letter.upper(), letter.islower()
        if big == "Z":
            if out:
                out[-1].append(start)
            now = start
            continue
        v = [float(n) for n in re.findall(_NUMBER, inside)]
        for i in range(0, len(v) - takes[big] + 1, takes[big]):
            step = v[i:i + takes[big]]
            if big == "H":
                to = (step[0] + (now[0] if own else 0), now[1])
            elif big == "V":
                to = (now[0], step[0] + (now[1] if own else 0))
            else:
                to = (step[-2] + (now[0] if own else 0), step[-1] + (now[1] if own else 0))
            if big == "M" and i == 0:
                out.append([to])
                start = to
            else:
                if not out:
                    out.append([now])
                elif out[-1][-1] != now:
                    out.append([now])
                out[-1].append(to)
            now = to
    return out


def _map(data: bytes) -> List[Dict[str, Any]]:
    """The map of a campus (backend/campus_map.py), in the pixels of the picture."""
    from backend import campus_map, pictures, word_reading

    colours = pictures.in_colour(data)
    found = campus_map.read(colours, word_reading.words(pictures.grey_of(colours)))
    return [{"size": [colours.shape[1], colours.shape[0]], "is_map": campus_map.is_a_map(found.places), "metre": found.metre, "metre_from": found.metre_from,
             "places": [p._asdict() for p in found.places], "roads": [r._asdict() for r in found.roads]}]


def main() -> None:
    kind, seconds, memory = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    limit_this_program(seconds, memory)
    answer: Dict[str, Any]
    try:
        answer = {"pages": {"picture": _picture, "pdf": _pdf, "dxf": _dxf, "svg": _svg, "map": _map}[kind](sys.stdin.buffer.read())}
    except MemoryError:
        answer = {"problem": "There is too much in this file. Save only the floor plan, please."}
    except ValueError as exc:
        answer = {"problem": str(exc)}
    sys.stdout.write(json.dumps(answer))


if __name__ == "__main__":
    main()

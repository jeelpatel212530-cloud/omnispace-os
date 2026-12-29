"""
A file with a floor plan, as somebody uploads it: a photo, a scan, a PDF, a CAD drawing (DXF) or an SVG. What comes out is the same for
all of them: for each sheet a straightened picture, the outlines of its rooms, the words in it, and how large a metre is if it says so.

Everything is read by a separate program with limits, like the documents in backend/file_reading.py: a file from outside may be broken,
or made to do harm. `python -m backend.plan_files picture` reads one from its input.
"""

from __future__ import annotations

import base64
import io
import json
import math
import re
import sys
from typing import Any, Dict, Iterable, List, Optional, Tuple

from backend.file_reading import MOST_BYTES, limit_this_program, read_apart

SECONDS, MEMORY = 75.0, 1_800_000_000
MOST_SHEETS = 8
MOST_PIXELS = 80_000_000
MOST_SHAPES = 400_000  # lines in a drawing
KINDS = {**dict.fromkeys(("png", "jpg", "jpeg", "webp", "bmp", "gif", "tif", "tiff"), "picture"), "pdf": "pdf", "dxf": "dxf", "svg": "svg"}
ACCEPTED = "a photo or picture (PNG, JPG, WebP, TIFF, BMP), a PDF, a CAD drawing (DXF) or an SVG"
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
Text = Tuple[str, float, float, float]  # words, x and y of the middle, height
_CUTS = {b"\x89PNG": "picture", b"\xff\xd8\xff": "picture", b"RIFF": "picture", b"GIF8": "picture", b"BM": "picture", b"II*\x00": "picture", b"MM\x00*": "picture", b"%PDF": "pdf"}


def read_plan(name: str, data: bytes) -> List[Dict[str, Any]]:
    """The sheets of a file: {"name", "picture" (JPEG as base64), "size", "rooms", "texts", "metre", "metre_from", "door"}."""
    if len(data) > MOST_BYTES:
        raise ValueError(f"This file is too large. At most {MOST_BYTES // 1_000_000} MB, please.")
    ending = name.lower().rpartition(".")[2]
    if ending in _SAVE_AS:
        raise ValueError(_SAVE_AS[ending])
    kind = next((k for start, k in _CUTS.items() if data.startswith(start)), None) or KINDS.get(ending, "")
    if not kind or (kind == "picture" and not any(data.startswith(start) for start in _CUTS)):
        raise ValueError(f"This is not a plan that can be read. Send {ACCEPTED}.")
    return [dict(sheet) for sheet in read_apart(kind, data, "backend.plan_files", SECONDS, MEMORY)]


# ----------------------------------------------------------------------
# The other program
# ----------------------------------------------------------------------
def _sheets(name: str, picture: Any, flat: bool, texts: Iterable[Text] = (), metre: float = 0.0, metre_from: str = "") -> List[Dict[str, Any]]:
    """`texts` and `metre` in the pixels of `picture`. Several plans beside each other on one sheet become one sheet each."""
    from backend.plan_sight import find

    found = find(picture, flat)
    factor = found.picture.width / picture.width if flat else 0.0  # a photo is turned and straightened, so its words have no place of their own
    words = [(t, x * factor, y * factor, h * factor) for t, x, y, h in texts] if factor else []
    sheets = []
    boxes = _own_plans(found.rooms, found.picture)
    for n, (left, top, right, low) in enumerate(boxes):
        part = found.picture.crop((left, top, right, low))
        out = io.BytesIO()
        part.save(out, "JPEG", quality=72, optimize=True)
        sheets.append({
            "name": name, "picture": base64.b64encode(out.getvalue()).decode(), "size": list(part.size), "wall": round(found.wall, 1), "door": found.door,
            "rooms": [[[x - left, y - top, w, d] for x, y, w, d in room] for room in found.rooms if left <= room[0][0] < right and top <= room[0][1] < low],
            "texts": [[t, round(x - left, 1), round(y - top, 1), round(h, 1)] for t, x, y, h in words if _nearest(boxes, x, y) == n],
            "metre": round(metre * factor, 3), "metre_from": metre_from if factor else ""})
    return sheets


Rect = Tuple[int, int, int, int]  # left, top, right, low


def _nearest(boxes: List[Any], x: float, y: float) -> int:
    return min(range(len(boxes)), key=lambda n: max(boxes[n][0] - x, x - boxes[n][2], 0) + max(boxes[n][1] - y, y - boxes[n][3], 0))


def _own_plans(rooms: List[Any], picture: Any) -> List[Rect]:
    """The parts of a sheet that show a plan of their own: two floors beside each other, with nothing but paper between them."""
    import numpy as np

    dark = np.asarray(picture.convert("L")) < 128

    def split(some: List[Any], box: Rect) -> List[Rect]:
        for axis in (0, 1):
            spans = sorted((min(b[axis] for b in room), max(b[axis] + b[axis + 2] for b in room)) for room in some)
            end = spans[0][1]
            for start, stop in spans[1:]:
                if start - end > 0.04 * max(picture.size):
                    between = dark[box[1]:box[3], int(end) + 12:int(start) - 12] if axis == 0 else dark[int(end) + 12:int(start) - 12, box[0]:box[2]]
                    first, second = [r for r in some if r[0][axis] < end], [r for r in some if r[0][axis] >= end]
                    if between.size and between.mean() < 0.02 and min(len(first), len(second)) >= 3:
                        cut = round((start + end) / 2)
                        one, two = ((box[0], box[1], cut, box[3]), (cut, box[1], box[2], box[3])) if axis == 0 else ((box[0], box[1], box[2], cut), (box[0], cut, box[2], box[3]))
                        return split(first, one) + split(second, two)
                end = max(end, stop)
        return [box]

    whole = (0, 0, picture.width, picture.height)
    return split(rooms, whole)[:MOST_SHEETS] if rooms else [whole]


def _picture(data: bytes) -> List[Dict[str, Any]]:
    from PIL import Image, ImageOps, ImageSequence

    Image.MAX_IMAGE_PIXELS = MOST_PIXELS
    try:
        with Image.open(io.BytesIO(data), formats=["PNG", "JPEG", "WEBP", "BMP", "GIF", "TIFF"]) as opened:
            if opened.width * opened.height > MOST_PIXELS:
                raise ValueError("This picture is too large. Save it smaller, please.")
            if min(opened.size) < 200:
                raise ValueError("This picture is too small to read. Use one with at least 800 pixels on its longer side, please.")
            sheets = []
            many = getattr(opened, "n_frames", 1) if opened.format == "TIFF" else 1
            for n, frame in enumerate(ImageSequence.Iterator(opened), 1):
                if n > min(many, MOST_SHEETS):
                    break
                upright = ImageOps.exif_transpose(frame)
                if upright.mode in ("RGBA", "LA", "P", "PA"):  # what is clear is paper
                    paper = Image.new("RGBA", upright.size, (255, 255, 255, 255))
                    paper.alpha_composite(upright.convert("RGBA"))
                    upright = paper
                sheets.extend(_sheets(f"page {n}" if many > 1 else "", _dark_on_light(upright.convert("L")), False))
            return sheets
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("This picture cannot be read. Open it and save it again as PNG or JPG, please.") from exc


def _dark_on_light(grey: Any) -> Any:
    """A real blueprint has white lines on blue: turned round."""
    from PIL import ImageOps

    histogram = grey.histogram()
    middle = sum(histogram) / 2
    below = 0
    for value, count in enumerate(histogram):
        below += count
        if below >= middle:
            break
    # The paper is the most common brightness. If much more of the rest is lighter than darker, the lines are light.
    dark, light = sum(histogram[:max(0, value - 25)]), sum(histogram[value + 25:])
    return ImageOps.invert(grey) if value < 150 and light > 1.5 * dark else grey


_SCALE = re.compile(r"(?<![\d:.])1\s*[:/]\s*(\d{2,4})(?![\d:.])")


def _pdf(data: bytes) -> List[Dict[str, Any]]:
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw

    try:
        document = pdfium.PdfDocument(data)
    except pdfium.PdfiumError as exc:
        raise ValueError("This PDF cannot be read. If it has a password, save it without one, please.") from exc
    sheets = []
    for n in range(min(len(document), MOST_SHEETS)):
        page = document[n]
        width, height = page.get_size()
        if not (20 < width < 20_000 and 20 < height < 20_000):
            raise ValueError("A page of this PDF has no usual size. Save it again, please.")
        zoom = 2400 / max(width, height)
        picture = page.render(scale=zoom, grayscale=True, may_draw_forms=False).to_pil().convert("L")
        texts: List[Text] = []
        words = page.get_textpage()
        for i in range(min(words.count_rects(), 6000)):
            left, bottom, right, top = words.get_rect(i)
            said = words.get_text_bounded(left, bottom, right, top).strip()
            if said:
                texts.append((said[:200], (left + right) / 2 * zoom, (height - (bottom + top) / 2) * zoom, (top - bottom) * zoom))
        lines = sum(1 for _ in zip(range(41), page.get_objects(filter=[raw.FPDF_PAGEOBJ_PATH], max_depth=4), strict=False))
        scales = {int(m) for t, *_ in texts for m in _SCALE.findall(t)}
        # On a page of its true size one point is 1/72 of an inch.
        metre = zoom * 72 / 0.0254 / scales.pop() if len(scales) == 1 else 0.0
        sheets.extend(_sheets(f"page {n + 1}" if len(document) > 1 else "", picture, lines > 40, texts, metre, "scale" if metre else ""))
    return sheets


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

    def sheets(self, metre: float = 0.0, metre_from: str = "") -> List[Dict[str, Any]]:
        """Each plan in the drawing as large as possible: programs often put all floors beside each other."""
        if len(self.lines) < 4:
            raise ValueError("There are no lines of a floor plan in this file.")
        groups = sorted(_apart(self.lines), key=len, reverse=True)
        groups = [g for g in groups if len(g) > max(8, len(groups[0]) / 12)][:MOST_SHEETS] or groups[:1]
        boxes = [(min(p[0] for line in g for p in line), min(p[1] for line in g for p in line), max(p[0] for line in g for p in line), max(p[1] for line in g for p in line)) for g in groups]
        order = sorted(range(len(groups)), key=lambda n: (round(boxes[n][1] / (max(b[3] - b[1] for b in boxes) or 1)), boxes[n][0]))
        out = []
        for n in order:
            one = _Paper()
            one.lines, one.texts = groups[n], [t for t in self.texts if _nearest(boxes, t[1], t[2]) == n]
            out += one._sheet(metre, metre_from)
        return out

    def _sheet(self, metre: float, metre_from: str) -> List[Dict[str, Any]]:
        from PIL import Image, ImageDraw

        xs, ys = sorted(p[0] for line in self.lines for p in line), sorted(p[1] for line in self.lines for p in line)
        # A forgotten line far away would make the plan tiny.
        x0, x1 = _without_strays(xs)
        y0, y1 = _without_strays(ys)
        longest = max(x1 - x0, y1 - y0)
        if longest <= 0:
            raise ValueError("There are no lines of a floor plan in this file.")
        zoom, edge = 1440 / longest, 80
        picture = Image.new("L", (round((x1 - x0) * zoom) + 2 * edge, round((y1 - y0) * zoom) + 2 * edge), 255)
        pen = ImageDraw.Draw(picture)

        def at(x: float, y: float) -> Tuple[float, float]:
            return (min(max((x - x0) * zoom, -9e3), 9e3) + edge, min(max((y - y0) * zoom, -9e3), 9e3) + edge)

        for line in self.lines:
            pen.line([at(*p) for p in line], fill=0, width=2)
        return _sheets("", picture, True, [(t, *at(x, y), h * zoom) for t, x, y, h in self.texts[:6000]], metre * zoom, metre_from)


def _apart(lines: List[List[Tuple[float, float]]], deep: int = 0) -> List[List[List[Tuple[float, float]]]]:
    """Groups of lines with an empty band between them that goes through the whole drawing."""
    if len(lines) < 24 or deep > 12:
        return [lines]
    ranges = [[(min(p[axis] for p in line), max(p[axis] for p in line)) for line in lines] for axis in (0, 1)]
    longest = max(max(b for _, b in r) - min(a for a, _ in r) for r in ranges)
    for spans in ranges:
        order = sorted(range(len(lines)), key=lambda n: spans[n][0])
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
    if len(paper.lines) < 4:
        raise ValueError("There are no lines of a floor plan in this file.")
    unit = _METRES.get(int(document.header.get("$INSUNITS", 0) or 0), 0.0)
    xs = sorted(p[0] for line in paper.lines for p in line)
    long = _without_strays(xs)[1] - _without_strays(xs)[0]
    if not unit or not 3 < long * unit < 2000:  # nothing is said, or it cannot be: a building is between 3 metres and 2 kilometres long
        unit = next((u for u in (1.0, 0.001, 0.01, 0.0254, 0.3048) if 6 < long * u < 400), 0.0)
    return paper.sheets(1 / unit if unit else 0.0, "units" if unit else "")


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


def _svg(data: bytes) -> List[Dict[str, Any]]:
    import xml.etree.ElementTree as ET  # nosec B405 - a file with its own entities is refused before

    if re.search(rb"<!(?:DOCTYPE[^>]*\[|ENTITY)", data, re.IGNORECASE):
        raise ValueError("This SVG has definitions of its own that are not read. Save it as a plain SVG, please.")
    try:
        root = ET.fromstring(data)  # nosec B314
    except ET.ParseError as exc:
        raise ValueError("This SVG cannot be read. Save it again, please.") from exc
    paper = _Paper()

    def walk(node: Any, m: Matrix, deep: int) -> None:
        if deep > 60:
            return
        name = str(node.tag).rpartition("}")[2]
        if name in ("defs", "clipPath", "mask", "symbol", "metadata", "style", "script", "foreignObject", "pattern", "marker") or node.get("display") == "none":
            return
        m = _times(m, _transform(node.get("transform", "")))

        def at(x: float, y: float) -> Tuple[float, float]:
            return m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]

        def number(key: str) -> float:
            found = re.match(_NUMBER, (node.get(key) or "0").strip())
            return float(found.group(0)) if found else 0.0

        if name == "line":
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
            walk(child, m, deep + 1)

    walk(root, (1, 0, 0, 1, 0, 0), 0)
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


def main() -> None:
    kind, seconds, memory = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    limit_this_program(seconds, memory)
    answer: Dict[str, Any]
    try:
        answer = {"pages": {"picture": _picture, "pdf": _pdf, "dxf": _dxf, "svg": _svg}[kind](sys.stdin.buffer.read())}
    except MemoryError:
        answer = {"problem": "There is too much in this file. Save only the floor plan, please."}
    except ValueError as exc:
        answer = {"problem": str(exc)}
    sys.stdout.write(json.dumps(answer))


if __name__ == "__main__":
    main()

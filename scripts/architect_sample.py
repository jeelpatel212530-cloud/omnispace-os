#!/usr/bin/env python3
"""
An invented house with two floors, drawn the way an architect's office hands it over: for each floor one drawing with the walls, one with water and drainage,
one with the wiring. To try "From an architect" and to test it. Nobody's real plan is in it.

    python scripts/architect_sample.py FOLDER        six DXF files, and the ground floor once more as a PDF with layers and as an SVG

The layers are named as many offices name them (A-WALL, P-SANR, E-LITE). One of them is called "Layer7", as it happens, and nobody can know what it is.
What the drawings say about a pipe (its size, its slope, how high it runs) stands beside it as words, and not beside every pipe.
"""

from __future__ import annotations

import io
import sys
import zlib
from pathlib import Path
from typing import Any, Dict, Iterator, List, NamedTuple, Sequence, Tuple

Point = Tuple[float, float]
WIDE, DEEP = 16.0, 10.0  # metres, x to the right and y up as in a drawing program
OUTER, INNER = 0.3, 0.12


class Wall(NamedTuple):
    a: Point
    b: Point
    thick: float
    gaps: Sequence[Tuple[str, float, float]] = ()  # (door, window or open, from, to) along the wall


OUTSIDE = {
    0: [Wall((0, 0), (16, 0), OUTER, (("window", 1.5, 3.3), ("window", 4.3, 6.1), ("door", 8.0, 9.0), ("window", 11.0, 12.8), ("window", 13.4, 15.2))), Wall((16, 0), (16, 10), OUTER, (("window", 1.2, 3.0), ("window", 7.4, 8.4))),
        Wall((0, 10), (16, 10), OUTER, (("window", 1.5, 3.3), ("window", 5.0, 6.8), ("window", 9.2, 9.8), ("window", 12.5, 14.3))), Wall((0, 0), (0, 10), OUTER, (("window", 1.5, 3.3), ("window", 7.2, 9.0)))],
    1: [Wall((0, 0), (16, 0), OUTER, (("window", 1.5, 3.3), ("window", 4.3, 6.1), ("window", 7.6, 9.4), ("window", 11.0, 12.8), ("window", 13.4, 15.2))), Wall((16, 0), (16, 10), OUTER, (("window", 1.2, 3.0), ("window", 7.4, 8.4))),
        Wall((0, 10), (16, 10), OUTER, (("window", 1.5, 3.3), ("window", 5.0, 6.8), ("window", 9.2, 9.8), ("window", 12.5, 14.3))), Wall((0, 0), (0, 10), OUTER, (("window", 1.5, 3.3), ("window", 7.2, 9.0)))],
}
# The corridor lies between y = 4.6 and 6.2. Stairs at the back, the wet rooms beside them and above each other on both floors.
INSIDE = [
    Wall((0.15, 4.6), (7.0, 4.6), INNER, (("door", 5.05, 5.95),)), Wall((10.0, 4.6), (15.85, 4.6), INNER, (("door", 0.6, 1.5),)), Wall((7.0, 0.15), (7.0, 4.66), INNER), Wall((10.0, 0.15), (10.0, 4.66), INNER),
    Wall((0.15, 6.2), (15.85, 6.2), INNER, (("door", 4.85, 5.75), ("open", 7.15, 8.35), ("door", 9.05, 9.85), ("door", 11.45, 12.35))), Wall((7.2, 6.26), (7.2, 9.85), INNER), Wall((8.7, 6.26), (8.7, 9.85), INNER), Wall((11.2, 6.26), (11.2, 9.85), INNER),
]
NAMES = {
    0: [("G01", "Studio", 3.5, 2.3), ("G02", "Entrance", 8.5, 2.6), ("G03", "Meeting", 13.0, 2.3), ("", "Corridor", 2.5, 5.3), ("G04", "Workshop", 3.5, 8.0), ("G05", "Washroom", 9.9, 7.2), ("G06", "Kitchen", 13.4, 8.0)],
    1: [("101", "Drawing Office", 3.5, 2.3), ("102", "Lounge", 8.5, 2.6), ("103", "Library", 13.0, 2.3), ("", "Corridor", 2.5, 5.3), ("104", "Model Shop", 3.5, 8.0), ("105", "Washroom", 9.9, 7.2), ("106", "Pantry", 13.4, 8.0)],
}
FLOOR_TITLES = {0: "GROUND FLOOR PLAN", 1: "FIRST FLOOR PLAN"}
FLOOR_WORDS = {0: "ground", 1: "first"}


# ---- what is drawn: (layer, kind, more). Everything in metres -------------------------------------------------------------------------------------
Drawn = Tuple[str, str, Any]


def _along(wall: Wall) -> Tuple[Point, Point, float]:
    (x0, y0), (x1, y1) = wall.a, wall.b
    long = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
    return ((x1 - x0) / long, (y1 - y0) / long), (-(y1 - y0) / long, (x1 - x0) / long), long


def _walls(floor: int) -> Iterator[Drawn]:
    for wall in [*OUTSIDE[floor], *INSIDE]:
        (ux, uy), (nx, ny), long = _along(wall)

        def at(t: float, c: float, wall: Wall = wall, u: Point = (ux, uy), n: Point = (nx, ny)) -> Point:
            return (round(wall.a[0] + u[0] * t + n[0] * c, 4), round(wall.a[1] + u[1] * t + n[1] * c, 4))

        half, start = wall.thick / 2, -wall.thick / 2 if wall.thick == OUTER else 0.0
        end = long + wall.thick / 2 if wall.thick == OUTER else long
        for kind, t0, t1 in [*wall.gaps, ("", end, end)]:
            if t0 - start > 0.01:
                yield "A-WALL", "closed", [at(start, -half), at(t0, -half), at(t0, half), at(start, half)]
            start = t1
            if kind == "window":
                yield "A-GLAZ", "closed", [at(t0, -half), at(t1, -half), at(t1, half), at(t0, half)]
                yield "A-GLAZ", "line", [at(t0, 0), at(t1, 0)]
            elif kind == "door":
                yield "A-DOOR", "line", [at(t0, half), at(t0, half + t1 - t0)]
                yield "A-DOOR", "arc", (at(t0, half), t1 - t0, at(t1, half), at(t0, half + t1 - t0))


def _stairs(floor: int) -> Iterator[Drawn]:
    for n in range(12):
        y = 6.6 + n * 0.28
        yield "A-FLOR-STRS", "line", [(7.26, y), (8.64, y)]
    yield "A-FLOR-STRS", "text", ("UP" if floor == 0 else "DN", 7.95, 6.4, 0.18)


def architecture(floor: int, background: bool = False) -> List[Drawn]:
    """`background`: as the other offices get it under their own drawing, without names and furniture."""
    drawn = [*_walls(floor), *_stairs(floor)]
    if background:
        return drawn
    for x, y in ((1.2, 1.6), (3.6, 1.6), (12.0, 2.9), (1.4, 8.4), (4.4, 8.4)):
        drawn.append(("A-FURN", "closed", [(x, y), (x + 1.6, y), (x + 1.6, y + 0.8), (x, y + 0.8)]))
    for code, name, x, y in NAMES[floor]:
        drawn += [("A-ANNO-TEXT", "text", (name, x, y, 0.28))] + ([("A-ANNO-TEXT", "text", (code, x, y + 0.45, 0.28))] if code else [])
    return [*drawn, ("A-ANNO-TEXT", "text", (FLOOR_TITLES[floor], 8.0, -1.4, 0.4)), ("A-ANNO-DIMS", "line", [(0, -0.7), (16, -0.7)]), ("A-ANNO-DIMS", "text", ("16000", 8.0, -0.6, 0.2))]


def water(floor: int) -> List[Drawn]:
    drawn: List[Drawn] = [
        # cold water comes up in the shaft beside the washroom (8.85, 9.7)
        ("P-DOMW-COLD", "line", [(8.9, 9.65), (8.9, 9.3), (11.0, 9.3), (11.0, 9.55), (13.2, 9.55)]), ("P-DOMW-COLD", "line", [(9.5, 9.3), (9.5, 9.55)]), ("P-DOMW-COLD", "line", [(10.6, 9.3), (10.6, 9.55)]),
        ("P-DOMW-COLD", "text", ("%%c25 CW AT +2700 AFFL", 12.1, 9.75, 0.12)),
        ("P-DOMW-HOTW", "line", [(12.0, 6.6), (12.0, 9.45), (13.2, 9.45)]), ("P-DOMW-HOTW", "line", [(12.0, 9.15), (10.7, 9.15), (10.7, 9.55)]),
        ("P-SANR", "line", [(9.5, 9.6), (9.5, 8.9), (8.95, 8.9)]), ("P-SANR", "line", [(10.6, 9.6), (10.6, 8.9), (9.5, 8.9)]), ("P-SANR", "line", [(13.2, 9.6), (13.2, 8.7), (10.6, 8.7), (10.6, 8.9)]),
        ("P-SANR", "text", ("DN110 1:80", 11.9, 8.5, 0.12)), ("P-SANR", "block", ("SOIL_STACK_110", 8.95, 8.9, 0)),
        ("P-VENT", "line", [(8.95, 8.9), (8.95, 9.5)]),
        ("P-FIXT", "block", ("WC", 9.5, 9.6, 0)), ("P-FIXT", "block", ("BASIN", 10.6, 9.6, 0)), ("P-FIXT", "block", ("SINK", 13.2, 9.6, 0)), ("P-SANR", "block", ("FLOOR_TRAP", 10.6, 8.7, 0)), ("P-DOMW-COLD", "block", ("WATER_RISER", 8.9, 9.65, 0)),
    ]
    if floor == 0:
        drawn += [("P-SANR", "line", [(8.95, 8.9), (8.95, 10.9), (17.2, 10.9)]), ("P-SANR", "block", ("MANHOLE", 17.2, 10.9, 0)), ("P-STRM", "line", [(-0.5, -0.5), (-0.5, 11.3), (17.2, 11.3)]), ("P-STRM", "text", ("RAINWATER DN160", 4.0, 11.5, 0.12))]
    return drawn


def electricity(floor: int) -> List[Drawn]:
    board = (7.4, 5.0)
    lamps = [(2.0, 2.3), (5.0, 2.3), (8.5, 2.3), (11.6, 2.3), (14.4, 2.3), (2.0, 8.1), (5.0, 8.1), (9.9, 8.1), (13.5, 8.1)]
    sockets = [(0.3, 2.3, 90), (3.8, 0.3, 0), (6.8, 2.3, 270), (12.9, 0.3, 0), (0.3, 6.8, 90), (4.2, 9.7, 180), (11.5, 7.2, 90), (15.7, 8.9, 270)]
    drawn: List[Drawn] = [("E-LITE", "line", [(7.4, 5.0), (7.4, 5.4), (2.0, 5.4), (2.0, 2.3), (5.0, 2.3)]), ("E-LITE", "line", [(2.0, 5.4), (2.0, 8.1), (5.0, 8.1)]), ("E-LITE", "line", [(7.4, 5.4), (8.5, 5.4), (8.5, 2.3)]),
                          ("E-LITE", "line", [(8.5, 5.4), (9.9, 5.4), (9.9, 8.1)]), ("E-LITE", "line", [(9.9, 5.4), (13.5, 5.4), (13.5, 8.1)]), ("E-LITE", "line", [(11.6, 5.4), (11.6, 2.3), (14.4, 2.3)]), ("E-LITE", "text", ("3C x 1.5 mm2", 4.0, 5.55, 0.12)),
                          ("E-POWR", "line", [(7.4, 5.0), (0.3, 5.0), (0.3, 2.3)]), ("E-POWR", "line", [(0.3, 5.0), (0.3, 6.8)]), ("E-POWR", "line", [(3.8, 5.0), (3.8, 0.3)]), ("E-POWR", "line", [(6.8, 5.0), (6.8, 2.3)]), ("E-POWR", "line", [(4.2, 5.0), (4.2, 9.7)]),
                          ("E-POWR", "line", [(7.4, 5.0), (15.7, 5.0), (15.7, 8.9)]), ("E-POWR", "line", [(12.9, 5.0), (12.9, 0.3)]), ("E-POWR", "line", [(11.5, 5.0), (11.5, 7.2)]), ("E-POWR", "text", ("3C x 2.5 mm2", 13.6, 5.15, 0.12)), ("E-POWR", "block", ("DB", *board, 0)),
                          ("E-DATA", "line", [(7.9, 5.0), (7.9, 5.25), (1.0, 5.25), (1.0, 0.3)]), ("E-DATA", "block", ("DATA_OUTLET", 1.0, 0.3, 0)), ("Layer7", "line", [(6.0, 0.6), (6.0, 3.9), (5.4, 3.9)])]
    drawn += [("E-LITE", "block", ("LIGHT_CEILING", x, y, 0)) for x, y in lamps] + [("E-POWR", "block", ("SOCKET_DOUBLE", x, y, turn)) for x, y, turn in sockets]
    return [*drawn, ("E-LITE", "block", ("SWITCH_1G", 6.3, 4.45, 0)), ("E-LITE", "line", [(6.3, 5.4), (6.3, 4.45)])]


BLOCKS: Dict[str, List[Tuple[str, Any]]] = {  # drawn around their own 0, 0
    "WC": [("closed", [(-0.2, 0), (0.2, 0), (0.2, -0.18), (-0.2, -0.18)]), ("circle", (0, -0.42, 0.2))], "BASIN": [("closed", [(-0.28, 0), (0.28, 0), (0.28, -0.42), (-0.28, -0.42)]), ("circle", (0, -0.2, 0.14))],
    "SINK": [("closed", [(-0.5, 0), (0.5, 0), (0.5, -0.5), (-0.5, -0.5)]), ("closed", [(-0.4, -0.08), (0.05, -0.08), (0.05, -0.42), (-0.4, -0.42)])], "FLOOR_TRAP": [("circle", (0, 0, 0.08)), ("line", [(-0.06, 0), (0.06, 0)])],
    "SOIL_STACK_110": [("circle", (0, 0, 0.055)), ("circle", (0, 0, 0.09))], "WATER_RISER": [("circle", (0, 0, 0.04))], "MANHOLE": [("closed", [(-0.4, -0.4), (0.4, -0.4), (0.4, 0.4), (-0.4, 0.4)]), ("line", [(-0.4, -0.4), (0.4, 0.4)])],
    "LIGHT_CEILING": [("circle", (0, 0, 0.15)), ("line", [(-0.1, -0.1), (0.1, 0.1)]), ("line", [(-0.1, 0.1), (0.1, -0.1)])], "SOCKET_DOUBLE": [("circle", (0, 0, 0.1)), ("line", [(-0.1, 0), (0.1, 0)])],
    "SWITCH_1G": [("circle", (0, 0, 0.05)), ("line", [(0, 0), (0.14, 0.14)])], "DB": [("closed", [(-0.25, -0.06), (0.25, -0.06), (0.25, 0.06), (-0.25, 0.06)])], "DATA_OUTLET": [("closed", [(-0.08, 0), (0.08, 0), (0, 0.14)])],
}
COLOURS = {"A-WALL": 7, "A-GLAZ": 4, "A-DOOR": 3, "A-FLOR-STRS": 8, "A-FURN": 9, "A-ANNO-TEXT": 7, "A-ANNO-DIMS": 8, "P-DOMW-COLD": 5, "P-DOMW-HOTW": 1, "P-SANR": 34, "P-VENT": 6, "P-STRM": 94, "P-FIXT": 7, "E-POWR": 30, "E-LITE": 2, "E-DATA": 132, "Layer7": 200}


# ---- as files -------------------------------------------------------------------------------------------------------------------------------------
def as_dxf(drawn: List[Drawn], unit: float = 1000.0, insunits: int = 4) -> bytes:
    """`unit`: how many of its units a metre has. Drawing offices work in millimetres."""
    import ezdxf

    document = ezdxf.new("R2010")
    document.header["$INSUNITS"] = insunits
    for name, color in COLOURS.items():
        document.layers.add(name, color=color)
    for name, shapes in BLOCKS.items():
        block = document.blocks.new(name)
        for kind, more in shapes:
            if kind == "circle":
                block.add_circle((more[0] * unit, more[1] * unit), more[2] * unit)
            else:
                block.add_lwpolyline([(x * unit, y * unit) for x, y in more], close=kind == "closed")
    space = document.modelspace()
    for layer, kind, more in drawn:
        look = {"layer": layer}
        if kind in ("line", "closed"):
            space.add_lwpolyline([(x * unit, y * unit) for x, y in more], close=kind == "closed", dxfattribs=look)
        elif kind == "arc":
            import math

            (cx, cy), radius, a, b = more
            angles = [math.degrees(math.atan2(y - cy, x - cx)) for x, y in (a, b)]
            if (angles[1] - angles[0]) % 360 > 180:
                angles.reverse()
            space.add_arc((cx * unit, cy * unit), radius * unit, *angles, dxfattribs=look)
        elif kind == "text":
            said, x, y, high = more
            space.add_text(said, height=high * unit, dxfattribs=look).set_placement((x * unit, y * unit), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)
        else:
            name, x, y, turn = more
            space.add_blockref(name, (x * unit, y * unit), dxfattribs={**look, "rotation": turn})
    out = io.StringIO()
    document.write(out)
    return out.getvalue().encode()


def _flat(drawn: List[Drawn]) -> Iterator[Drawn]:
    """Without blocks and arcs, as a PDF or SVG has it: only lines, circles as lines too, and words."""
    import math

    for layer, kind, more in drawn:
        if kind == "block":
            name, x, y, turn = more
            c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
            for inside, shape in BLOCKS[name]:
                points = [(shape[0] + shape[2] * math.cos(a * math.pi / 8), shape[1] + shape[2] * math.sin(a * math.pi / 8)) for a in range(16)] if inside == "circle" else shape
                yield layer, "line" if inside == "line" else "closed", [(x + px * c - py * s, y + px * s + py * c) for px, py in points]
        elif kind == "arc":
            (cx, cy), radius, a, b = more
            from_, to = (math.atan2(p[1] - cy, p[0] - cx) for p in (a, b))
            turn = (to - from_ + math.pi) % (2 * math.pi) - math.pi
            yield layer, "line", [(cx + radius * math.cos(from_ + turn * n / 8), cy + radius * math.sin(from_ + turn * n / 8)) for n in range(9)]
        else:
            yield layer, kind, more


def _rgb(layer: str) -> Tuple[int, int, int]:
    from ezdxf.colors import aci2rgb

    return (0, 0, 0) if COLOURS[layer] == 7 else tuple(aci2rgb(COLOURS[layer]))  # type: ignore[return-value]


LEGEND = (("P-DOMW-COLD", "Cold water"), ("P-DOMW-HOTW", "Hot water"), ("P-SANR", "Drainage"), ("E-POWR", "Power sockets"), ("E-LITE", "Lighting"))


def with_legend(drawn: List[Drawn]) -> List[Drawn]:
    there = {layer for layer, *_ in drawn}
    out = list(drawn)
    for n, (layer, said) in enumerate([one for one in LEGEND if one[0] in there]):
        out += [(layer, "line", [(18.2, 9.0 - n * 0.6), (19.2, 9.0 - n * 0.6)]), ("A-ANNO-TEXT", "text", (said, 20.4, 9.0 - n * 0.6, 0.24))]
    return out


def as_pdf(drawn: List[Drawn], layers: bool = True, scale: int = 100) -> bytes:
    """A page of its true size at 1:`scale`. `layers`: with the names of its layers, as drawing programs save them if one lets them; otherwise only the colours are left."""
    drawn = list(_flat(drawn))
    unit = 72 / 0.0254 / scale
    left, low = 3.0, 3.0
    wide, high = (22.5 + left) * unit, (12.5 + low) * unit
    names = list(dict.fromkeys(layer for layer, *_ in drawn))
    page: List[str] = []
    for n, name in enumerate(names):
        r, g, b = (v / 255 for v in _rgb(name))
        page.append((f"/OC /L{n} BDC " if layers else "") + f"q {r:.3f} {g:.3f} {b:.3f} RG {r:.3f} {g:.3f} {b:.3f} rg {1.4 if name == 'A-WALL' else 0.6} w")
        for layer, kind, more in drawn:
            if layer != name:
                continue
            if kind == "text":
                said, x, y, size = more
                size *= unit
                said = said.replace("%%c", "\\330")  # the sign for a diameter in this encoding
                page.append(f"BT /F1 {size:.2f} Tf {(x + left) * unit - 0.25 * size * len(said):.2f} {(y + low) * unit - 0.35 * size:.2f} Td ({said}) Tj ET")
            else:
                page.append(" ".join(f"{(x + left) * unit:.2f} {(y + low) * unit:.2f} {'l' if k else 'm'}" for k, (x, y) in enumerate(more)) + (" s" if kind == "closed" else " S"))
        page.append("Q" + (" EMC" if layers else ""))
    page.append(f"BT /F1 9 Tf 0 0 0 rg {left * unit:.2f} 20 Td (SCALE 1:{scale}) Tj ET")
    content = zlib.compress("\n".join(page).encode("latin-1"))
    first = 6
    groups = [f"{first + n} 0 R" for n in range(len(names))] if layers else []
    objects = [
        f"<< /Type /Catalog /Pages 2 0 R{f' /OCProperties << /OCGs [{chr(32).join(groups)}] /D << /Order [{chr(32).join(groups)}] >> >>' if layers else ''} >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {wide:.2f} {high:.2f}] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >>" + (f" /Properties << {' '.join(f'/L{n} {g}' for n, g in enumerate(groups))} >>" if layers else "") + " >> >>",
        None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>", *([f"<< /Type /OCG /Name ({name}) >>" for name in names] if layers else [])]
    out, places = b"%PDF-1.5\n", []
    for n, one in enumerate(objects, 1):
        places.append(len(out))
        out += f"{n} 0 obj\n".encode() + (b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(content) + content + b"\nendstream" if one is None else one.encode("latin-1")) + b"\nendobj\n"
    table = len(out)
    return out + f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n{''.join(f'{p:010d} 00000 n {chr(10)}' for p in places)}trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{table}\n%%EOF".encode()


def as_svg(drawn: List[Drawn]) -> bytes:
    out = ['<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" width="25000mm" height="15000mm" viewBox="-2 -3 25 15">']
    drawn = list(_flat(drawn))
    for name in dict.fromkeys(layer for layer, *_ in drawn):
        out.append(f'<g inkscape:groupmode="layer" inkscape:label="{name}" stroke="#{"".join(f"{v:02x}" for v in _rgb(name))}" fill="none" stroke-width="0.02">')
        for layer, kind, more in drawn:
            if layer == name and kind == "text":
                out.append(f'<text x="{more[1]}" y="{10 - more[2]}" font-size="{more[3]}" text-anchor="middle">{more[0].replace("%%c", "Ø")}</text>')
            elif layer == name:
                out.append(f'<{"polygon" if kind == "closed" else "polyline"} points="{" ".join(f"{x:.4f},{10 - y:.4f}" for x, y in more)}"/>')
        out.append("</g>")
    return "\n".join([*out, "</svg>"]).encode()


def files() -> Dict[str, bytes]:
    made: Dict[str, bytes] = {}
    for floor, word in FLOOR_WORDS.items():
        under = architecture(floor, background=True)
        made[f"kingfisher_{word}_floor_architecture.dxf"] = as_dxf(architecture(floor))
        made[f"kingfisher_{word}_floor_water_and_drainage.dxf"] = as_dxf(under + water(floor))
        made[f"kingfisher_{word}_floor_electrical.dxf"] = as_dxf(under + electricity(floor))
    everything = architecture(0) + water(0) + electricity(0)
    return {**made, "kingfisher_ground_floor_all.pdf": as_pdf(with_legend(everything)), "kingfisher_ground_floor_colours_only.pdf": as_pdf(with_legend(everything), layers=False), "kingfisher_ground_floor_all.svg": as_svg(everything)}


if __name__ == "__main__":
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else "architect_sample")
    folder.mkdir(parents=True, exist_ok=True)
    for file_name, content_ in files().items():
        (folder / file_name).write_bytes(content_)
        print(f"{file_name}: {len(content_) / 1000:.0f} kB")

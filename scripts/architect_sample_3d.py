#!/usr/bin/env python3
"""
The invented house of scripts/architect_sample.py as an architect would hand it over in 3D, and pictures of it. To try "From an architect" and to test it.

    python scripts/architect_sample_3d.py FOLDER      an IFC with walls, pipes and wires, a GLB with pictures on its surfaces, two rooms all around (360 degrees) and one usual picture
"""

from __future__ import annotations

import json
import struct
import sys
import zlib
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.architect_sample import FLOOR_TITLES, INSIDE, OUTER, OUTSIDE, _along, electricity, water  # noqa: E402

HIGH, SLAB = 3.2, 0.2


# ---- IFC, written by hand so that nothing has to be installed for it ----------------------------------------------------------------------------------
class _Step:
    def __init__(self) -> None:
        self.lines: List[str] = []
        self.guids = 0

    def add(self, text: str) -> str:
        self.lines.append(text)
        return f"#{len(self.lines)}"

    def guid(self) -> str:
        """22 signs out of 64, the first one 0 to 3."""
        self.guids += 1
        signs = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_$"
        return "0KingfisherHouse" + "".join(signs[self.guids // 64 ** k % 64] for k in range(5, -1, -1))


def as_ifc() -> bytes:
    s = _Step()
    point = lambda *v: s.add(f"IFCCARTESIANPOINT(({','.join(f'{float(n):.4f}' for n in v)}))")  # noqa: E731
    way = lambda *v: s.add(f"IFCDIRECTION(({','.join(f'{float(n):.6f}' for n in v)}))")  # noqa: E731
    origin = s.add(f"IFCAXIS2PLACEMENT3D({point(0, 0, 0)},$,$)")
    units = s.add(f"IFCUNITASSIGNMENT(({s.add('IFCSIUNIT(*,.LENGTHUNIT.,$,.METRE.)')},{s.add('IFCSIUNIT(*,.AREAUNIT.,$,.SQUARE_METRE.)')},{s.add('IFCSIUNIT(*,.PLANEANGLEUNIT.,$,.RADIAN.)')}))")
    context = s.add(f"IFCGEOMETRICREPRESENTATIONCONTEXT($,'Model',3,1.E-05,{origin},$)")
    project = s.add(f"IFCPROJECT('{s.guid()}',$,'Kingfisher House',$,$,$,$,({context}),{units})")
    place = s.add(f"IFCLOCALPLACEMENT($,{origin})")
    building = s.add(f"IFCBUILDING('{s.guid()}',$,'Kingfisher House',$,$,{place},$,$,.ELEMENT.,$,$,$)")
    s.add(f"IFCRELAGGREGATES('{s.guid()}',$,$,$,{project},({building}))")
    storeys = []
    for floor in (0, 1):
        at = s.add(f"IFCLOCALPLACEMENT({place},{s.add(f'IFCAXIS2PLACEMENT3D({point(0, 0, floor * HIGH)},$,$)')})")
        storeys.append((s.add(f"IFCBUILDINGSTOREY('{s.guid()}',$,'{FLOOR_TITLES[floor].title().replace(' Plan', '')}',$,$,{at},$,$,.ELEMENT.,{floor * HIGH:.4f})"), at))
    s.add(f"IFCRELAGGREGATES('{s.guid()}',$,$,$,{building},({','.join(v for v, _ in storeys)}))")
    inside: List[List[str]] = [[], []]
    flat = s.add(f"IFCAXIS2PLACEMENT2D({point(0, 0)},$)")

    def style(r: float, g: float, b: float, clear: float = 0.0) -> str:
        color = s.add(f"IFCCOLOURRGB($,{r},{g},{b})")
        return s.add(f"IFCSURFACESTYLE('S{len(s.lines)}',.BOTH.,({s.add(f'IFCSURFACESTYLERENDERING({color},{clear},$,$,$,$,$,$,.NOTDEFINED.)')}))")

    def solid(profile: str, start: Sequence[float], towards: Sequence[float], across: Sequence[float], long: float) -> str:
        where = s.add(f"IFCAXIS2PLACEMENT3D({point(*start)},{way(*towards)},{way(*across)})")
        return s.add(f"IFCEXTRUDEDAREASOLID({profile},{where},{way(0, 0, 1)},{long:.4f})")

    def element(floor: int, kind: str, name: str, solids: List[str], look: str = "", tail: str = ",.NOTDEFINED.") -> str:
        if look:
            for one in solids:
                s.add(f"IFCSTYLEDITEM({one},({look}),$)")
        shape = s.add(f"IFCPRODUCTDEFINITIONSHAPE($,$,({s.add(f'IFCSHAPEREPRESENTATION({context},$,$,({chr(44).join(solids)}))'.replace(',$,$,(', chr(44) + chr(39) + 'Body' + chr(39) + chr(44) + chr(39) + 'SweptSolid' + chr(39) + ',(', 1))}))")
        at = s.add(f"IFCLOCALPLACEMENT({storeys[floor][1]},{origin})")
        one = s.add(f"{kind}('{s.guid()}',$,'{name}',$,$,{at},{shape},${tail})")
        inside[floor].append(one)
        return one

    def box(a: Tuple[float, float], b: Tuple[float, float], thick: float, low: float, high: float) -> str:
        long = ((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5
        profile = s.add(f"IFCRECTANGLEPROFILEDEF(.AREA.,$,{flat},{long:.4f},{thick:.4f})")
        return solid(profile, ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, low), (0, 0, 1), ((b[0] - a[0]) / long, (b[1] - a[1]) / long, 0), high - low)

    white, glass, wood, grey = style(0.91, 0.88, 0.82), style(0.6, 0.78, 0.87, 0.65), style(0.72, 0.54, 0.35), style(0.62, 0.62, 0.6)
    for floor in (0, 1):
        element(floor, "IFCSLAB", f"Slab {floor}", [box((-0.15, 5), (16.15, 5), 10.3, -SLAB, 0)], grey, ",.FLOOR.")
        for n, wall in enumerate([*OUTSIDE[floor], *INSIDE]):
            (ux, uy), _, long = _along(wall)
            at = lambda t, wall=wall, ux=ux, uy=uy: (wall.a[0] + ux * t, wall.a[1] + uy * t)  # noqa: E731
            start, parts = (-wall.thick / 2 if wall.thick == OUTER else 0.0), []
            end = long + wall.thick / 2 if wall.thick == OUTER else long
            for kind, t0, t1 in [*wall.gaps, ("", end, end)]:
                if t0 - start > 0.01:
                    parts.append(box(at(start), at(t0), wall.thick, 0, HIGH - SLAB))
                start = t1
                if kind:
                    parts.append(box(at(t0), at(t1), wall.thick, 2.1, HIGH - SLAB))
                if kind == "window":
                    parts.append(box(at(t0), at(t1), wall.thick, 0, 0.9))
                    element(floor, "IFCWINDOW", f"Window {floor}.{n}", [box(at(t0), at(t1), 0.04, 0.9, 2.1)], glass, f",1.2,{t1 - t0:.3f},.WINDOW.,.NOTDEFINED.,$")
                elif kind == "door":
                    element(floor, "IFCDOOR", f"Door {floor}.{n}", [box(at(t0), at(t1), 0.05, 0, 2.1)], wood, f",2.1,{t1 - t0:.3f},.DOOR.,.NOTDEFINED.,$")
            one = element(floor, "IFCWALL", f"{'Outer' if wall.thick == OUTER else 'Inner'} wall {floor}.{n}", parts, white, ",.SOLIDWALL.")
            values = [s.add(f"IFCPROPERTYSINGLEVALUE('{k}',$,{v},$)") for k, v in (("IsExternal", "IFCBOOLEAN(.T.)" if wall.thick == OUTER else "IFCBOOLEAN(.F.)"), ("FireRating", "IFCLABEL('REI 60')"))]
            s.add(f"IFCRELDEFINESBYPROPERTIES('{s.guid()}',$,$,$,({one}),{s.add(f'IFCPROPERTYSET({chr(39)}{s.guid()}{chr(39)},$,{chr(39)}Pset_WallCommon{chr(39)},$,({chr(44).join(values)}))')})")
        groups: Dict[str, List[str]] = {}
        looks = {"P-DOMW-COLD": ("DOMESTICCOLDWATER", "Cold water", 2.7, 0.0125), "P-DOMW-HOTW": ("DOMESTICHOTWATER", "Hot water", 2.6, 0.01), "P-SANR": ("SEWAGE", "Soil and waste", -0.35, 0.055), "P-VENT": ("VENT", "Vent", 2.75, 0.025),
                 "P-STRM": ("STORMWATER", "Rainwater", -0.45, 0.08), "E-LITE": ("LIGHTING", "Lighting", 2.92, 0.01), "E-POWR": ("ELECTRICAL", "Power", 2.85, 0.01), "E-DATA": ("DATA", "Data", 2.8, 0.01)}
        for layer, kind, more in water(floor) + electricity(floor):
            if kind != "line" or layer not in looks:
                continue
            _, title, high, radius = looks[layer]
            profile = s.add(f"IFCCIRCLEPROFILEDEF(.AREA.,$,{flat},{radius})")
            for n in range(len(more) - 1):
                (x0, y0), (x1, y1) = more[n], more[n + 1]
                long = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
                piece = solid(profile, (x0, y0, high), ((x1 - x0) / long, (y1 - y0) / long, 0), (0, 0, 1), long)
                wire = layer.startswith("E-")
                groups.setdefault(layer, []).append(element(floor, "IFCCABLECARRIERSEGMENT" if wire else "IFCPIPESEGMENT", f"{title} {floor}.{len(groups.get(layer, [])) + 1}", [piece], "", ",.CONDUITSEGMENT." if wire else ",.RIGIDSEGMENT."))
        for layer, members in groups.items():
            system = s.add(f"IFCDISTRIBUTIONSYSTEM('{s.guid()}',$,'{looks[layer][1]} {floor}',$,$,$,.{looks[layer][0]}.)")
            s.add(f"IFCRELASSIGNSTOGROUP('{s.guid()}',$,$,$,({','.join(members)}),$,{system})")
    element(1, "IFCROOF", "Flat roof", [box((-0.4, 5), (16.4, 5), 10.8, HIGH - SLAB, HIGH)], grey, ",.FLAT_ROOF.")
    for floor in (0, 1):
        s.add(f"IFCRELCONTAINEDINSPATIALSTRUCTURE('{s.guid()}',$,$,$,({','.join(inside[floor])}),{storeys[floor][0]})")
    head = "ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('ViewDefinition [ReferenceView]'),'2;1');\nFILE_NAME('kingfisher.ifc','2027-01-01T00:00:00',(''),(''),'by hand','OmniSpace','');\nFILE_SCHEMA(('IFC4'));\nENDSEC;\nDATA;\n"
    return (head + "".join(f"#{n}={line};\n" for n, line in enumerate(s.lines, 1)) + "ENDSEC;\nEND-ISO-10303-21;\n").encode()


# ---- GLB with pictures on its surfaces -----------------------------------------------------------------------------------------------------------------
def _png(pixels: Any) -> bytes:
    high, wide, _ = pixels.shape
    raw = b"".join(b"\0" + row.tobytes() for row in pixels)
    chunk = lambda name, body: struct.pack(">I", len(body)) + name + body + struct.pack(">I", zlib.crc32(name + body))  # noqa: E731
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", wide, high, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")


def as_glb(side: int = 2048) -> bytes:
    """A garden pavilion: brick walls and a wooden floor, each with a picture of its own, and a roof."""
    import numpy as np

    y, x = np.mgrid[0:side, 0:side]
    row = y // (side // 16)
    joint = (y % (side // 16) < side // 256) | ((x + (row % 2) * (side // 16)) % (side // 8) < side // 256)
    noise = np.random.default_rng(1).integers(-14, 14, (side, side))
    brick = np.where(joint[..., None], np.array([205, 200, 190]), np.array([168, 84, 60]) + noise[..., None] + ((row * 37 + (x + (row % 2) * (side // 16)) // (side // 8) * 53) % 24)[..., None]).clip(0, 255).astype(np.uint8)
    plank = x // (side // 8)
    wood = np.where((x % (side // 8) < side // 340)[..., None], 60, np.array([176, 128, 82]) + (12 * np.sin(y / 23 + plank * 9 + 2 * np.sin(x / 41)))[..., None] + (plank * 29 % 22)[..., None]).clip(0, 255).astype(np.uint8)
    data, views, accessors, meshes, nodes = bytearray(), [], [], [], []

    def put(body: bytes, target: int = 0) -> int:
        data.extend(b"\0" * (-len(data) % 4))
        views.append({"buffer": 0, "byteOffset": len(data), "byteLength": len(body), **({"target": target} if target else {})})
        data.extend(body)
        return len(views) - 1

    def box(name: str, low: Sequence[float], high: Sequence[float], material: int) -> None:
        points, normals, uvs, faces = [], [], [], []
        for axis in range(3):
            for side_, out in ((low, -1), (high, 1)):
                a, b = (axis + 1) % 3, (axis + 2) % 3
                corners = [(low[a], low[b]), (high[a], low[b]), (high[a], high[b]), (low[a], high[b])]
                at = len(points)
                for p, q in corners if out > 0 else corners[::-1]:
                    v = [0.0, 0.0, 0.0]
                    v[axis], v[a], v[b] = side_[axis], p, q
                    points.append(v)
                    normals.append([out if k == axis else 0 for k in range(3)])
                    uvs.append([(v[0] if axis != 0 else v[2]) / 2, (v[1] if axis != 1 else v[2]) / 2])
                faces += [at, at + 1, at + 2, at, at + 2, at + 3]
        at = len(accessors)
        for array, kind in ((points, "VEC3"), (normals, "VEC3"), (uvs, "VEC2")):
            accessors.append({"bufferView": put(np.array(array, "<f4").tobytes(), 34962), "componentType": 5126, "count": len(array), "type": kind, **({"min": list(map(float, low)), "max": list(map(float, high))} if array is points else {})})
        accessors.append({"bufferView": put(np.array(faces, "<u2").tobytes(), 34963), "componentType": 5123, "count": len(faces), "type": "SCALAR"})
        meshes.append({"primitives": [{"attributes": {"POSITION": at, "NORMAL": at + 1, "TEXCOORD_0": at + 2}, "indices": at + 3, "material": material}]})
        nodes.append({"name": name, "mesh": len(meshes) - 1})

    box("Wooden floor", (-4, -0.1, -3), (4, 0, 3), 1)
    for name, low, high in (("Wall north", (-4, 0, -3), (4, 2.8, -2.8)), ("Wall west", (-4, 0, -2.8), (-3.8, 2.8, 3)), ("Wall east", (3.8, 0, -2.8), (4, 2.8, 3)), ("Wall south left", (-3.8, 0, 2.8), (-1, 2.8, 3)), ("Wall south right", (1, 0, 2.8), (3.8, 2.8, 3))):
        box(name, low, high, 0)
    box("Roof", (-4.4, 2.8, -3.4), (4.4, 2.95, 3.4), 2)
    box("Table", (-1, 0.7, -1.2), (1, 0.76, -0.3), 1)
    for x_, z_ in ((-0.95, -1.15), (0.85, -1.15), (-0.95, -0.45), (0.85, -0.45)):
        box("Leg of the table", (x_, 0, z_), (x_ + 0.1, 0.7, z_ + 0.1), 2)
    pictures = [{"bufferView": put(_png(brick)), "mimeType": "image/png"}, {"bufferView": put(_png(wood)), "mimeType": "image/png"}]
    groups = [{"name": "Structure", "children": list(range(7))}, {"name": "Furniture", "children": list(range(7, len(nodes)))}]
    tree = {"asset": {"version": "2.0", "generator": "invented"}, "scene": 0, "scenes": [{"nodes": [len(nodes), len(nodes) + 1]}], "nodes": nodes + groups, "meshes": meshes, "accessors": accessors, "bufferViews": views, "images": pictures,
            "samplers": [{"wrapS": 10497, "wrapT": 10497, "minFilter": 9987, "magFilter": 9729}], "textures": [{"source": 0, "sampler": 0}, {"source": 1, "sampler": 0}],
            "materials": [{"name": "Brick", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "metallicFactor": 0, "roughnessFactor": 0.9}}, {"name": "Wood", "pbrMetallicRoughness": {"baseColorTexture": {"index": 1}, "metallicFactor": 0, "roughnessFactor": 0.6}},
                          {"name": "Steel", "pbrMetallicRoughness": {"baseColorFactor": [0.2, 0.22, 0.25, 1], "metallicFactor": 0.1, "roughnessFactor": 0.5}}], "buffers": [{"byteLength": 0}]}
    data.extend(b"\0" * (-len(data) % 4))
    tree["buffers"][0]["byteLength"] = len(data)  # type: ignore[index]
    said = json.dumps(tree).encode()
    said += b" " * (-len(said) % 4)
    return struct.pack("<4sII", b"glTF", 2, 28 + len(said) + len(data)) + struct.pack("<I4s", len(said), b"JSON") + said + struct.pack("<I4s", len(data), b"BIN\0") + bytes(data)


# ---- pictures --------------------------------------------------------------------------------------------------------------------------------------------
def _around(name: str, color: Tuple[int, int, int], size: Sequence[float], wide: int) -> bytes:
    """What somebody sees who stands in the middle of a room, all around in one picture. On every wall hangs a sheet with very small writing, to see whether the picture is really shown in full."""
    import cv2
    import numpy as np

    px = 360  # points for one metre of wall
    sides = []
    for wall, long in (("north", size[0]), ("east", size[1]), ("south", size[0]), ("west", size[1])):
        face = np.full((int(size[2] * px), int(long * px), 3), color[::-1], np.uint8)
        face[-int(0.1 * px):] = (70, 80, 90)
        h, w = face.shape[:2]
        if wall in ("north", "south"):
            cv2.rectangle(face, (int(w * 0.55), int(h * 0.28)), (int(w * 0.88), int(h * 0.68)), (235, 206, 160), -1)
            cv2.rectangle(face, (int(w * 0.55), int(h * 0.28)), (int(w * 0.88), int(h * 0.68)), (250, 250, 250), 14)
            cv2.line(face, (int(w * 0.715), int(h * 0.28)), (int(w * 0.715), int(h * 0.68)), (250, 250, 250), 10)
        else:
            cv2.rectangle(face, (int(w * 0.6), int(h * 0.33)), (int(w * 0.6) + int(0.9 * px), h), (70, 110, 150), -1)
            cv2.circle(face, (int(w * 0.6) + int(0.8 * px), int(h * 0.68)), 10, (220, 220, 220), -1)
        left, top = int(w * 0.12), int(h * 0.3)
        cv2.rectangle(face, (left, top), (left + int(1.2 * px), top + int(0.9 * px)), (255, 255, 255), -1)
        cv2.putText(face, f"{name}, {wall}", (left + 15, top + 60), cv2.FONT_HERSHEY_SIMPLEX, 1.3, (40, 40, 40), 3, cv2.LINE_AA)
        for n in range(9):
            cv2.putText(face, f"line {n + 1}: small writing that is only sharp in the full picture", (left + 15, top + 100 + n * 24), cv2.FONT_HERSHEY_SIMPLEX, 0.38, (60, 60, 60), 1, cv2.LINE_AA)
        sides.append(face)
    high, out = wide // 2, np.zeros((wide // 2, wide, 3), np.uint8)
    turn = (np.arange(wide, dtype=np.float32) + 0.5) / wide * 2 * np.pi - np.pi  # 0 in the middle: north
    eye = 1.6
    for top in range(0, high, 256):
        up = np.pi / 2 - (np.arange(top, min(high, top + 256), dtype=np.float32) + 0.5) / high * np.pi
        dx, dy, dz = np.cos(up)[:, None] * np.sin(turn), np.cos(up)[:, None] * np.cos(turn), np.repeat(np.sin(up)[:, None], wide, 1)
        tx, ty, tz = (size[0] / 2) / np.maximum(np.abs(dx), 1e-6), (size[1] / 2) / np.maximum(np.abs(dy), 1e-6), np.where(dz > 0, size[2] - eye, eye) / np.maximum(np.abs(dz), 1e-6)
        t = np.minimum(np.minimum(tx, ty), tz)
        x, y, z = dx * t, dy * t, dz * t + eye
        part = np.where((((np.floor(x / 0.6) + np.floor(y / 0.6)) % 2) > 0)[..., None], 205, 175).repeat(3, 2).astype(np.uint8)
        part[(t == tz) & (dz > 0)] = (245, 245, 242)
        for n, (mask, along) in enumerate((((t == ty) & (dy > 0), x + size[0] / 2), ((t == tx) & (dx > 0), size[1] / 2 - y), ((t == ty) & (dy < 0), size[0] / 2 - x), ((t == tx) & (dx < 0), y + size[1] / 2))):
            mask = mask & (t != tz)
            seen = cv2.remap(sides[n], (along * px).astype(np.float32), ((size[2] - z) * px).astype(np.float32), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            part[mask] = seen[mask]
        out[top:top + 256] = part
    return cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, 93])[1].tobytes()


def _outside(wide: int = 6000, high: int = 4000) -> bytes:
    import cv2
    import numpy as np

    sky = np.linspace(0, 1, high)[:, None, None]
    picture = (np.array([225, 170, 110]) * (1 - sky) + np.array([250, 235, 215]) * sky).repeat(wide, 1).astype(np.uint8)
    u = wide / 24
    spot = lambda x, y: (int((x + 4) * u), int(high * 0.78 - y * u))  # noqa: E731
    cv2.rectangle(picture, (0, int(high * 0.78)), (wide, high), (96, 150, 110), -1)
    cv2.rectangle(picture, spot(-0.15, 0), spot(16.15, 6.4), (210, 224, 232), -1)
    cv2.rectangle(picture, spot(-0.4, 6.4), spot(16.4, 6.6), (120, 120, 118), -1)
    for floor in (0, 1):
        for kind, a, b in OUTSIDE[floor][0].gaps:
            low = floor * HIGH + (0.0 if kind == "door" else 0.9)
            cv2.rectangle(picture, spot(a, low), spot(b, floor * HIGH + 2.1), (80, 120, 165) if kind == "door" else (190, 160, 120), -1)
            cv2.rectangle(picture, spot(a, low), spot(b, floor * HIGH + 2.1), (250, 250, 250), int(u * 0.05))
    cv2.putText(picture, "KINGFISHER HOUSE", spot(6.3, 2.6), cv2.FONT_HERSHEY_DUPLEX, u / 45, (60, 60, 60), 6, cv2.LINE_AA)
    cv2.putText(picture, "No. 7 - this line is only sharp in the full picture", spot(6.3, 2.45), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (60, 60, 60), 1, cv2.LINE_AA)
    return cv2.imencode(".jpg", picture, [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tobytes()


def files(wide: int = 8192) -> Dict[str, bytes]:
    return {"kingfisher.ifc": as_ifc(), "garden_pavilion.glb": as_glb(), "studio_360.jpg": _around("Studio", (226, 214, 196), (6.8, 4.4, 3.0), wide), "meeting_360.jpg": _around("Meeting", (196, 214, 222), (5.8, 4.4, 3.0), wide), "outside.jpg": _outside()}


if __name__ == "__main__":
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else "architect_sample")
    folder.mkdir(parents=True, exist_ok=True)
    for file_name, content_ in files().items():
        (folder / file_name).write_bytes(content_)
        print(f"{file_name}: {len(content_) / 1e6:.1f} MB")

"""
What an architect has made already: a model in 3D (GLB or IFC) or a picture, of a room all around (360 degrees) or a usual one. They are kept as they came; this file only looks into them.

A GLB is shown as it is. An IFC, the file that Revit, ArchiCAD and the other programs for buildings exchange, holds walls and pipes as descriptions; IfcOpenShell builds their shapes, and what
comes out is a GLB in which every wall and every pipe is a thing of its own with its name, its floor and what the file says about it. IfcOpenShell is not among the packages that OmniSpace
always needs: without it an IFC is refused with a sentence that says what to do.

A file from outside is only opened in the separate program with limits (backend/file_reading.py), which this file is too: `python -m backend.architect_models glb`.
"""

from __future__ import annotations

import base64
import json
import re
import struct
import sys
from typing import Any, Dict, List, Optional, Tuple

from backend.architect_layers import SYSTEMS, guess
from backend.file_reading import limit_this_program, read_apart

SECONDS, MEMORY = 120.0, 3_000_000_000
MOST_THINGS, MOST_TRIANGLES = 30_000, 6_000_000
PICTURES = {"jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp"}
WITH_PROGRAM = {  # what these programs can save instead
    "rvt": "Revit: File, Export, IFC", "skp": "SketchUp: File, Export, 3D Model, GLB", "max": "3ds Max: File, Export, glTF as GLB", "3ds": "3ds Max: File, Export, glTF as GLB", "blend": "Blender: File, Export, glTF 2.0 as GLB",
    "3dm": "Rhino: File, Export Selected, GLB", "pln": "ArchiCAD: File, Save as, IFC", "fbx": "open it in Blender and export glTF 2.0 as GLB", "obj": "open it in Blender and export glTF 2.0 as GLB", "dae": "open it in Blender and export glTF 2.0 as GLB",
    "stl": "open it in Blender and export glTF 2.0 as GLB", "gltf": "save it as GLB, which is the same in one file", "nwd": "Navisworks: export from the program in which it was drawn, as IFC", "usdz": "open it in Blender and export glTF 2.0 as GLB",
    "heic": "on a Mac open it in Preview and export JPEG", "tif": "export it as PNG, which loses nothing", "tiff": "export it as PNG, which loses nothing", "exr": "export it as JPEG or PNG", "hdr": "export it as JPEG or PNG", "psd": "export it as PNG, which loses nothing"}


def kind_of(filename: str) -> str:
    """ "model" or "picture", by the ending; what is inside is looked at when all of it is there."""
    ending = filename.lower().rpartition(".")[2]
    if ending in ("glb", "ifc"):
        return "model"
    if ending in ("jpg", "jpeg", "png", "webp"):
        return "picture"
    if ending in ("dxf", "pdf", "svg"):
        raise ValueError("This is a drawing. Add it under Drawings, please.")
    if ending == "dwg":
        raise ValueError("DWG cannot be read here. In the program of the architect choose Save as, DXF, and add it under Drawings.")
    if how := WITH_PROGRAM.get(ending):
        raise ValueError(f"A .{ending} file cannot be shown here. This is how to get one that can: {how}.")
    raise ValueError("Models can be GLB or IFC, pictures JPEG, PNG or WebP.")


def look(filename: str, data: bytes) -> Tuple[Dict[str, Any], bytes]:
    """(what the file is, a GLB made from it if it was an IFC). Raises ValueError with a sentence for people."""
    ending = filename.lower().rpartition(".")[2]
    kind = ending if kind_of(filename) == "model" else "picture"
    about = dict(read_apart(kind, data, "backend.architect_models", SECONDS, MEMORY)[0])
    made = base64.b64decode(about.pop("glb", ""))
    return about, made


# ---- the other program: a GLB ------------------------------------------------------------------------------------------------------------------------
_PACKED = {"KHR_draco_mesh_compression": "Draco", "EXT_meshopt_compression": "Meshopt", "KHR_meshopt_compression": "Meshopt", "KHR_texture_basisu": "KTX2 or Basis"}


def _glb(data: bytes) -> Dict[str, Any]:
    if data[:4] != b"glTF" or len(data) < 20:
        raise ValueError("This is no GLB file, or it was not saved completely.")
    version, size = struct.unpack("<II", data[4:12])
    long, what = struct.unpack("<I4s", data[12:20])
    if version != 2:
        raise ValueError("This GLB is from an old version of the format. Export it again as glTF 2.0, please.")
    if size > len(data) or what != b"JSON" or 20 + long > len(data):
        raise ValueError("This GLB was not saved completely.")
    try:
        tree = json.loads(data[20:20 + long])
        needs = {str(v) for v in tree.get("extensionsRequired", [])}
        if packed := sorted({_PACKED[v] for v in needs if v in _PACKED}):
            raise ValueError(f"This GLB is packed with {' and '.join(packed)}, which is not opened here. Export it once more without compression: nothing is lost by that.")
        if any("uri" in one and not str(one["uri"]).startswith("data:") for part in ("buffers", "images") for one in tree.get(part, [])):
            raise ValueError("Parts of this model lie in other files. Export it as one GLB with everything in it, please.")
        if any("uri" in one for one in tree.get("buffers", [])):
            raise ValueError("Export this model as a binary GLB, please.")
        meshes, accessors = tree.get("meshes", []), tree.get("accessors", [])
        triangles = [sum(accessors[p["indices"] if "indices" in p else p["attributes"]["POSITION"]]["count"] // 3 for p in mesh["primitives"] if p.get("mode", 4) == 4) for mesh in meshes]
        nodes = tree.get("nodes", [])
        seen = sum(triangles[n["mesh"]] for n in nodes if "mesh" in n)
    except (KeyError, IndexError, TypeError, AttributeError, UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        raise ValueError("This GLB is broken. Export it again, please.") from None
    if not seen:
        raise ValueError("There is nothing to see in this model.")
    if seen > MOST_TRIANGLES:
        raise ValueError(f"This model has {seen / 1e6:.0f} million triangles, and {MOST_TRIANGLES // 1_000_000} million are the most. Export a part of the building, please.")
    return {"format": "GLB", "triangles": seen, "parts": sum("mesh" in n for n in nodes), "textures": len(tree.get("images", []))}


# ---- an IFC --------------------------------------------------------------------------------------------------------------------------------------------
_BY_CLASS = {
    "IfcWall": "walls", "IfcCurtainWall": "windows", "IfcWindow": "windows", "IfcDoor": "doors", "IfcStair": "stairs", "IfcRamp": "stairs", "IfcTransportElement": "stairs", "IfcColumn": "columns", "IfcBeam": "columns", "IfcMember": "columns",
    "IfcSlab": "floor", "IfcRoof": "floor", "IfcCovering": "floor", "IfcFooting": "columns", "IfcRailing": "stairs", "IfcFurnishingElement": "furniture", "IfcSanitaryTerminal": "fixtures", "IfcWasteTerminal": "drainage", "IfcLightFixture": "lighting", "IfcLamp": "lighting",
    "IfcSwitchingDevice": "lighting", "IfcOutlet": "power", "IfcElectricDistributionBoard": "power", "IfcCableSegment": "power", "IfcCableCarrierSegment": "power", "IfcElectricAppliance": "power", "IfcCommunicationsAppliance": "data", "IfcSensor": "alarm", "IfcAlarm": "alarm",
    "IfcFireSuppressionTerminal": "fire", "IfcAirTerminal": "air", "IfcDuctSegment": "air", "IfcDuctFitting": "air", "IfcFan": "air", "IfcSpaceHeater": "heating", "IfcBoiler": "heating"}
_BY_SYSTEM = {
    "DOMESTICCOLDWATER": "cold_water", "WATERSUPPLY": "cold_water", "DOMESTICHOTWATER": "hot_water", "SEWAGE": "drainage", "WASTEWATER": "drainage", "DRAINAGE": "drainage", "STORMWATER": "rain", "RAINWATER": "rain", "VENT": "vent", "GAS": "gas",
    "FIREPROTECTION": "fire", "HEATING": "heating", "CHILLEDWATER": "heating", "ELECTRICAL": "power", "LIGHTING": "lighting", "DATA": "data", "COMMUNICATION": "data", "TELEPHONE": "data", "TV": "data", "SECURITY": "alarm", "SIGNAL": "alarm", "AIRCONDITIONING": "air", "VENTILATION": "air", "EXHAUST": "air"}


class _Maker:
    """A GLB with one thing for each element. Without normals, so that every surface is shaded flat and a corner stays a corner."""

    def __init__(self) -> None:
        self.data = bytearray()
        self.tree: Dict[str, List[Any]] = {key: [] for key in ("nodes", "meshes", "materials", "accessors", "bufferViews")}
        self.materials: Dict[Tuple[float, ...], int] = {}
        self.triangles = 0

    def _put(self, array: Any, target: int, **more: Any) -> int:
        self.data.extend(b"\0" * (-len(self.data) % 4))
        self.tree["bufferViews"].append({"buffer": 0, "byteOffset": len(self.data), "byteLength": array.nbytes, "target": target})
        self.data.extend(array.tobytes())
        self.tree["accessors"].append({"bufferView": len(self.tree["bufferViews"]) - 1, **more})
        return len(self.tree["accessors"]) - 1

    def material(self, color: Tuple[float, ...]) -> int:
        if color not in self.materials:
            self.materials[color] = len(self.materials)
            self.tree["materials"].append({"pbrMetallicRoughness": {"baseColorFactor": list(color), "metallicFactor": 0, "roughnessFactor": 0.85}, "doubleSided": True, **({"alphaMode": "BLEND"} if color[3] < 0.99 else {})})
        return self.materials[color]

    def add(self, name: str, points: Any, faces: Any, colors: List[Tuple[float, ...]], which: Any, extras: Dict[str, Any]) -> None:
        import numpy as np

        low, high = points.min(0), points.max(0)
        place = self._put(points.astype("<f4"), 34962, componentType=5126, count=len(points), type="VEC3", min=[float(v) for v in low.astype("<f4")], max=[float(v) for v in high.astype("<f4")])
        primitives = []
        for n in np.unique(which):
            some = faces[which == n].astype("<u4").ravel()
            primitives.append({"attributes": {"POSITION": place}, "indices": self._put(some, 34963, componentType=5125, count=len(some), type="SCALAR"), "material": self.material(colors[n] if 0 <= n < len(colors) else (0.8, 0.8, 0.8, 1.0))})
        self.tree["meshes"].append({"primitives": primitives})
        self.tree["nodes"].append({"name": name, "mesh": len(self.tree["meshes"]) - 1, "extras": extras})
        self.triangles += len(faces)

    def glb(self, extras: Dict[str, Any]) -> bytes:
        said = json.dumps({"asset": {"version": "2.0", "generator": "OmniSpace"}, "scene": 0, "scenes": [{"nodes": list(range(len(self.tree["nodes"]))), "extras": extras}], **self.tree, "buffers": [{"byteLength": len(self.data)}]}, ensure_ascii=False, separators=(",", ":")).encode()
        said += b" " * (-len(said) % 4)
        self.data.extend(b"\0" * (-len(self.data) % 4))
        return struct.pack("<4sII", b"glTF", 2, 28 + len(said) + len(self.data)) + struct.pack("<I4s", len(said), b"JSON") + said + struct.pack("<I4s", len(self.data), b"BIN\0") + bytes(self.data)


def _system_of(element: Any, systems: List[Any]) -> str:
    for system in systems:
        kind = str(getattr(system, "PredefinedType", "") or "").upper()
        if kind in _BY_SYSTEM:
            return _BY_SYSTEM[kind]
        if (named := guess(" ".join(str(v) for v in (system.Name, getattr(system, "LongName", ""), system.ObjectType) if v))) != "unknown":
            return named
    for name, kind in _BY_CLASS.items():
        try:
            if element.is_a(name):
                return kind
        except RuntimeError:  # this version of the format has no such class
            continue
    return guess(" ".join(str(v) for v in (element.Name, element.ObjectType) if v))


def _ifc(data: bytes) -> Dict[str, Any]:
    try:
        import ifcopenshell
        import ifcopenshell.geom
        import ifcopenshell.util.element as about_element
        import ifcopenshell.util.placement as about_place
        import ifcopenshell.util.system as about_system
        import ifcopenshell.util.unit as about_unit
        import numpy as np
    except ImportError:
        raise ValueError("IFC files cannot be opened on this server, because the package IfcOpenShell is not installed there. Export the model as GLB, or ask the people who look after OmniSpace.") from None
    try:
        file = ifcopenshell.file.from_string(data.decode("utf-8", "replace"))
        elements = [e for e in file.by_type("IfcElement") if e.Representation and not e.is_a("IfcOpeningElement")]
    except Exception:  # noqa: BLE001  (IfcOpenShell raises whatever it likes for a broken file)
        raise ValueError("This IFC file is broken, or it is packed. Export it again as .ifc, please.") from None
    if not elements:
        raise ValueError("There is nothing to see in this IFC file: it has no walls, pipes or other things with a shape.")
    if len(elements) > MOST_THINGS:
        raise ValueError(f"This model has {len(elements):,} things, and {MOST_THINGS:,} are the most. Export a part of the building, please.")
    unit = about_unit.calculate_unit_scale(file)
    storeys = sorted(((about_place.get_storey_elevation(s) * unit, s.id(), str(s.LongName or s.Name or "")) for s in file.by_type("IfcBuildingStorey")), key=lambda v: v[0])
    number = {ident: n for n, (_, ident, _) in enumerate(storeys)}
    settings = ifcopenshell.geom.settings()
    settings.set("use-world-coords", True)
    made, left_out, middle = _Maker(), 0, None
    shapes = ifcopenshell.geom.iterator(settings, file, 2, include=elements)
    going = shapes.initialize()
    done = set()
    while going:
        shape = shapes.get()
        element = file.by_id(shape.id)
        points = np.array(shape.geometry.verts, dtype=float).reshape(-1, 3)
        faces = np.array(shape.geometry.faces, dtype=np.int64).reshape(-1, 3)
        if len(faces) and np.isfinite(points).all():
            if middle is None:  # a building may stand at the coordinates of its country, too far away for the numbers of a graphics card
                middle = np.array([round(points[:, 0].mean()), round(points[:, 1].mean()), 0.0])
            points = (points - middle)[:, [0, 2, 1]] * [1, 1, -1]
            system = _system_of(element, about_system.get_element_systems(element))
            colors = []
            for material in shape.geometry.materials:
                clear = material.transparency if material.transparency == material.transparency else 0.0  # "not a number" when nobody has said it
                colors.append((*(_linear(float(v)) for v in material.diffuse.components), round(1 - max(0.0, min(0.95, clear)), 2)) if material.instance_id() > 0 else _usual(system))
            which = np.array(shape.geometry.material_ids, dtype=np.int64)
            storey = about_element.get_container(element, ifc_class="IfcBuildingStorey")
            made.add(str(element.Name or "")[:120], points, faces, colors or [_usual(system)], which if len(which) == len(faces) else np.zeros(len(faces), dtype=np.int64),
                     {"class": element.is_a(), "guid": element.GlobalId, "system": system, **({"storey": number[storey.id()]} if storey and storey.id() in number else {}), "says": _says(element, about_element)})
            done.add(shape.id)
        if made.triangles > MOST_TRIANGLES:
            raise ValueError(f"This model has more than {MOST_TRIANGLES // 1_000_000} million triangles. Export a part of the building, please.")
        going = shapes.next()
    left_out = sum(e.id() not in done for e in elements)
    if not done:
        raise ValueError("The shapes in this IFC file could not be built. Export it again, please.")
    floors = [{"name": name[:80] or f"Floor {n}", "at": round(at, 3)} for n, (at, _, name) in enumerate(storeys)]
    glb = made.glb({"storeys": floors})
    return {"format": file.schema, "triangles": made.triangles, "parts": len(done), "textures": 0, "left_out": left_out, "storeys": floors, "glb": base64.b64encode(glb).decode()}


def _usual(system: str) -> Tuple[float, ...]:
    """A color for what has none in the file."""
    color = SYSTEMS[system].color if system != "unknown" else "#a3a3a3"
    return (*(_linear(int(color[k:k + 2], 16) / 255) for k in (1, 3, 5)), 0.35 if system == "windows" else 1.0)


def _linear(value: float) -> float:
    """A GLB wants its colors like this."""
    value = max(0.0, min(1.0, value))
    return round(value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4, 4)


def _says(element: Any, about_element: Any) -> Dict[str, str]:
    """The first things the file says about it, for the card that opens when somebody presses it."""
    out: Dict[str, str] = {}
    kind = about_element.get_type(element)
    if kind is not None and kind.Name:
        out["Type"] = str(kind.Name)[:80]
    material = about_element.get_material(element)
    if material is not None and getattr(material, "Name", None):
        out["Material"] = str(material.Name)[:80]
    for values in about_element.get_psets(element).values():
        for key, value in values.items():
            if key == "id" or value in (None, "") or isinstance(value, (list, dict, tuple)) or len(out) >= 12:
                continue
            out[re.sub(r"(?<=[a-z])(?=[A-Z])", " ", str(key))[:60]] = ("yes" if value else "no") if isinstance(value, bool) else f"{value:.4g}" if isinstance(value, float) else str(value)[:120]
    return out


# ---- a picture -----------------------------------------------------------------------------------------------------------------------------------------
def _picture(data: bytes) -> Dict[str, Any]:
    from backend.pictures import _size, kind_of as picture_kind

    kind = picture_kind(data)
    if kind not in PICTURES:
        raise ValueError("This is no JPEG, PNG or WebP picture, or it was not saved completely.")
    try:
        width, height = _size(data, kind)
    except (struct.error, IndexError, ValueError):
        raise ValueError("This picture is broken. Save it again, please.") from None
    if min(width, height) < 16 or width * height > 300_000_000 or max(width, height) > 32_768:
        raise ValueError(f"This picture has {width} x {height} points. Up to 32,768 on a side and 300 million in all can be shown.")
    around = bool(re.search(rb"GPano:ProjectionType[^a-z]{1,4}equirectangular", data[:400_000])) or (width >= 2000 and abs(width / height - 2) < 0.01)
    return {"format": kind, "type": PICTURES[kind], "w": width, "h": height, "around": around}


def main() -> None:
    limit_this_program(int(sys.argv[2]), int(sys.argv[3]))
    data = sys.stdin.buffer.read()
    answer: Dict[str, Any]
    try:
        answer = {"pages": [{"glb": _glb, "ifc": _ifc, "picture": _picture}[sys.argv[1]](data)]}
    except MemoryError:
        answer = {"problem": "This file needs too much memory. Export a part of the building, please."}
    except ValueError as exc:
        answer = {"problem": str(exc)}
    sys.stdout.write(json.dumps(answer))


if __name__ == "__main__":
    main()

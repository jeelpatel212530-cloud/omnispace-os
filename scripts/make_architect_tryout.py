#!/usr/bin/env python3
"""
Makes one file with the page "From an architect" and an invented house in it: its drawings as a building in 3D with pipes and wires, a 3D model and pictures to
stand in. It opens without a server and without an account: to try it on a phone or computer. It is the real page with the real answers; nothing in it can be saved.

    python scripts/make_architect_tryout.py try_an_architects_building.html
"""

from __future__ import annotations

import base64
import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from backend.architect import Architect  # noqa: E402 - from this folder
from backend.architect_store import PIECE, ArchitectStore  # noqa: E402
from backend.core import OmniSpaceStore  # noqa: E402
from scripts import architect_sample, architect_sample_3d  # noqa: E402

SCRIPTS = ["architect_shapes.js", "architect_3d.js", "architect_pictures.js", "architect.js"]
DRAWINGS = [f"kingfisher_{floor}_floor_{what}.dxf" for floor in ("ground", "first") for what in ("architecture", "water_and_drainage", "electrical")]


class Kept(ArchitectStore):
    """The files of this one building, without a database."""
    def __init__(self) -> None:
        self.pieces: Dict[str, bytes] = {}

    def put(self, tenant_id: str, file_id: str, number: int, data: bytes) -> None:
        self.pieces[f"{file_id}.{number}"] = data

    def piece(self, tenant_id: str, file_id: str, number: int) -> bytes:
        return self.pieces[f"{file_id}.{number}"]


def answers() -> Dict[str, Any]:
    """What OmniSpace says about the invented house, and its files."""
    store = OmniSpaceStore()
    tenant = next(iter(store.organizations))
    service = Architect(store, None, Kept())
    house = service.new(tenant, "Kingfisher House", None)["project_id"]
    drawings = architect_sample.files()
    for name in DRAWINGS:
        service.add_drawing(tenant, house, name, drawings[name])
    ids, files = {}, {}
    for name, data in architect_sample_3d.files(4096).items():
        if name.endswith(".ifc") and importlib.util.find_spec("ifcopenshell") is None:
            continue
        begun = service.start_file(tenant, house, name, len(data), "")
        for n in range(begun["pieces"]):
            service.file_piece(tenant, house, begun["file_id"], n, data[n * PIECE:(n + 1) * PIECE])
        service.file_done(tenant, house, begun["file_id"])
        content, _, kind, _ = service.file_content(tenant, house, begun["file_id"], False)
        ids[name], files[begun["file_id"]] = begun["file_id"], {"type": kind, "data": base64.b64encode(b"".join(content)).decode()}

    def point(start: str, x: float, y: float, to: str = "", text: str = "") -> Dict[str, Any]:
        return {"do": "point", "file": ids[start], "dx": x, "dy": y, "to": ids.get(to, ""), "text": text}

    does: List[Dict[str, Any]] = [
        point("outside.jpg", 0.5, 0.62, "studio_360.jpg", "Go in"), point("studio_360.jpg", 0.25, 0.52, "meeting_360.jpg", "To the meeting room"),
        point("meeting_360.jpg", 0.75, 0.52, "studio_360.jpg", "Back to the studio"), point("studio_360.jpg", 0.6, 0.45, text="A point can also only say something, for example about a material.")]
    service.change(tenant, house, service.show(tenant, house)["version"], does)
    shown = service.show(tenant, house)
    return {"list": service.list(tenant), "house": shown, "sheets": {s["sheet_id"]: service.lines(tenant, house, s["sheet_id"]) for s in shown["sheets"]}, "files": files}


def page(said: Dict[str, Any]) -> str:
    def file(name: str) -> str:
        return (ROOT / "frontend" / name).read_text(encoding="utf-8").replace("</script", "<\\/script")

    html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    section = re.search(r'<section id="tab-architect".*?(?=\n\n    <!--)', html, re.S)
    if not section:
        raise SystemExit("The page From an architect is not in index.html.")
    three = next((ROOT / "frontend" / "vendor").glob("architect-three-*.min.js")).name
    fill = {"STYLE": file("styles.css"), "SECTION": section[0].replace('class="panel"', 'class="panel active"'), "SAID": json.dumps(said, separators=(",", ":")).replace("</", "<\\/"),
            "UI": file("ui.js"), "SCRIPTS": "".join(f"<script>{file(name)}</script>\n" for name in [f"vendor/{three}", *SCRIPTS])}
    parts = re.split(r"/\*(STYLE|SECTION|SAID|UI|SCRIPTS)\*/", PAGE)
    return "".join(fill[part] if n % 2 else part for n, part in enumerate(parts))


PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>An architect's building in 3D, to try</title>
<meta name="claude:search" content="A try-out of one page of a campus app: an architect's floor plans with water pipes, drains and wiring as a building in 3D. Turn it, walk in it, switch layers on and off, press a pipe to see what it is, cut it open, measure. Also a 3D model and 360 degree pictures joined by points. The house is invented." />
<style>/*STYLE*/
body { overflow: auto; } main { margin: 0 auto; }
.file-button:not(:has(#archLocal)), [data-act="renameArch"], [data-act="deleteArch"], [data-act="archPicture"], #archList > section:first-child { display: none !important; }
</style>
</head>
<body>
<main id="main"><p class="notice">An invented house, to try the page <strong>From an architect</strong>. Everything here only looks: nothing is sent and nothing can be saved. Under <strong>Back to all buildings</strong> you can open a GLB file of your own; it stays on your device.</p>
/*SECTION*/
</main>
<div id="toast" class="toast hidden" role="status" aria-live="polite"></div>
<script>
/* What the rest of the app gives to this page, and the answers of OmniSpace about the invented house. Nothing leaves this page. */
const said = /*SAID*/;
const state = { tenantId: "try", role: "", authUser: null };
const sections = {};
const here = () => state.tenantId;
const whichBranch = () => ({});
const errorText = (status, body) => body?.detail || "That did not work.";
async function api(url, opts = {}) {
  const [, , sheet] = /\\/sheets\\/([\\w-]+)$/.exec(url) ? [0, 0, url.split("/").pop()] : [];
  if (!opts.method) return structuredClone(sheet ? said.sheets[sheet] : url.endsWith(said.house.project_id) ? said.house : said.list);
  throw Object.assign(new Error("This page is only to look around. Nothing is saved."), { status: 400 });
}
window.fetch = async (url) => {
  const { type, data } = said.files[String(url).split("/").pop()];
  return new Response(Uint8Array.from(atob(data), (c) => c.charCodeAt(0)), { headers: { "Content-Type": type } });
};
</script>
<script>/*UI*/</script>
/*SCRIPTS*/
<script>sections["tab-architect"]().then(() => actions.openArch({ id: said.house.project_id }));</script>
</body>
</html>
"""


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    target = Path(sys.argv[1])
    target.write_text(page(answers()), encoding="utf-8")
    print(f"{target}: {target.stat().st_size // 1024} KB")

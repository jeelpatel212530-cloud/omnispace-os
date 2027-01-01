#!/usr/bin/env python3
"""
Makes one file with the page Branches and the rooms of sixteen invented branches in it. It opens without a server and without an account: to
try it on a phone or computer. It is the real page with answers that a real server gave; nothing in it can be saved.

    python scripts/make_branches_tryout.py try_the_branches.html
"""

from __future__ import annotations

import base64
import gzip
import json
import os
import random
import re
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests import worldwide  # noqa: E402 - from this folder

MAIN, NAME = worldwide.MAIN, "Riverbank University"
HOME = {"name": "Ahmedabad", "city": "Ahmedabad", "country": "IN", "timezone": "Asia/Kolkata", "latitude": 23.03, "longitude": 72.51, "rest_days": [6]}
PLACES = (
    ("Mumbai", "IN", "Asia/Kolkata", 19.07, 72.88, [6]), ("Bengaluru", "IN", "Asia/Kolkata", 12.97, 77.59, [6]), ("Dubai", "AE", "Asia/Dubai", 25.2, 55.27, [6]),
    ("Riyadh", "SA", "Asia/Riyadh", 24.71, 46.68, [4, 5]), ("London", "GB", "Europe/London", 51.51, -0.13, [5, 6]), ("Berlin", "DE", "Europe/Berlin", 52.52, 13.4, [5, 6]),
    ("Nairobi", "KE", "Africa/Nairobi", -1.29, 36.82, [6]), ("Lagos", "NG", "Africa/Lagos", 6.52, 3.38, [6]), ("New York", "US", "America/New_York", 40.71, -74.01, [5, 6]),
    ("Toronto", "CA", "America/Toronto", 43.65, -79.38, [5, 6]), ("Sao Paulo", "BR", "America/Sao_Paulo", -23.55, -46.63, [5, 6]), ("Singapore", "SG", "Asia/Singapore", 1.35, 103.82, [5, 6]),
    ("Tokyo", "JP", "Asia/Tokyo", 35.68, 139.69, [6]), ("Sydney", "AU", "Australia/Sydney", -33.87, 151.21, [5, 6]), ("Kathmandu", "NP", "Asia/Kathmandu", 27.72, 85.32, [5]))
DEPARTMENTS = ("Computer Science", "Mechanical Engineering", "Business", "Law", "Medicine", "Design", "Physics", "Economics")
HOUSES = ("River House", "Banyan Block", "North Wing", "Library Court", "Science Hall", "Market Building", "Garden House", "Harbour Block", "Station Hall", "Hill House")


def make_different(database: str, branches: Dict[str, str]) -> None:
    """The copies of one campus get other names, and some buildings less."""
    db, rnd = sqlite3.connect(database), random.Random(7)  # noqa: S311
    for tenant in branches.values():
        rows = db.execute("SELECT record_id, body FROM omnispace_records WHERE tenant_id = ? AND collection = 'buildings' AND body IS NOT NULL", (tenant,)).fetchall()
        names, gone = rnd.sample(HOUSES, len(rows)), {r[0] for r in rnd.sample(rows, rnd.choice((0, 0, 1, 2)))}
        for (building_id, body), name in zip(rows, names, strict=True):
            db.execute("UPDATE omnispace_records SET body = ? WHERE tenant_id = ? AND collection = 'buildings' AND record_id = ?", (json.dumps({**json.loads(body), "name": name}), tenant, building_id))
        rooms = {r for r, body in db.execute("SELECT record_id, body FROM omnispace_records WHERE tenant_id = ? AND collection = 'spaces'", (tenant,)).fetchall() if json.loads(body)["building_id"] in gone}
        for collection, record_id, body in db.execute("SELECT collection, record_id, body FROM omnispace_records WHERE tenant_id = ? AND body IS NOT NULL", (tenant,)).fetchall():
            if collection in worldwide.COPIED and (json.loads(body).get("building_id") in gone or json.loads(body).get("space_id") in rooms):
                db.execute("DELETE FROM omnispace_records WHERE tenant_id = ? AND collection = ? AND record_id = ?", (tenant, collection, record_id))
            elif collection == "spaces":
                db.execute("UPDATE omnispace_records SET body = ? WHERE tenant_id = ? AND collection = 'spaces' AND record_id = ?", (json.dumps({**json.loads(body), "code": json.loads(body)["code"].split("/")[0]}), tenant, record_id))
    db.commit()
    db.close()


def answers() -> Dict[str, Any]:
    """What a real server says about the invented organisation, for its admin."""
    folder, rnd = tempfile.mkdtemp(prefix="omnispace-tryout-"), random.Random(3)  # noqa: S311
    shutil.copytree(ROOT / "scripts", f"{folder}/scripts")
    for name in ("backend", "frontend", "db"):
        os.symlink(ROOT / name, f"{folder}/{name}")
    server, _ = worldwide.start(folder)
    try:
        admin = worldwide.Person("institution-owner")
        admin.ask("PATCH", f"/api/v1/branches/{MAIN}/{MAIN}", HOME)
        branches = {}
        for name, country, zone, lat, lon, off in PLACES:
            place = {"name": name, "city": name, "country": country, "timezone": zone, "latitude": lat, "longitude": lon, "rest_days": off}
            branches[name] = admin.ask("POST", f"/api/v1/branches/{MAIN}", place)[0]["tenant_id"]
        for tenant in (MAIN, *branches.values()):
            for department in rnd.sample(DEPARTMENTS, rnd.randint(2, 5)):
                admin.ask("POST", f"/api/v1/campus/{tenant}/disciplines", {"tenant_id": tenant, "role": "", "name": department, "code": department[:3].upper()}, tenant)
        worldwide.stop(server)
        worldwide.fill(f"{folder}/data/test_campus.db", list(branches.values()), 1)
        make_different(f"{folder}/data/test_campus.db", branches)
        server, _ = worldwide.start(folder)
        admin, said = worldwide.Person("institution-owner"), {}
        everywhere = (MAIN, *branches.values())
        for tenant in everywhere:
            for path in (f"/api/v1/state?classes=false&tenant_id={tenant}", f"/api/v1/animations/{tenant}", f"/api/v1/branches/{tenant}", f"/api/v1/institution/{tenant}/look", f"/api/v1/org/{tenant}/vertical-profile", f"/api/v1/platform-access/{tenant}?role=CENTRAL_ADMIN"):
                said[path] = admin.ask("GET", path, None, tenant)[0]
        for path in ("/api/auth/me", "/api/v1/governance/badges"):
            said[path] = admin.ask("GET", path)[0]
        return said
    finally:
        worldwide.stop(server)
        shutil.rmtree(folder, ignore_errors=True)


def page(said: Dict[str, Any]) -> str:
    text = json.dumps({**said, "/api/v1/governance/badges": {"badges": {}}}, separators=(",", ":")).replace("Test Campus University", NAME)
    packed = base64.b64encode(gzip.compress(text.encode(), 9, mtime=0)).decode()
    world = (ROOT / "frontend" / "world.json").read_text(encoding="utf-8")
    html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")

    def file(name: str) -> str:
        return (ROOT / "frontend" / name).read_text(encoding="utf-8").replace("</script", "<\\/script")

    html = re.sub(r'<link rel="(?:manifest|icon)"[^>]*>', "", html)
    html = re.sub(r'<link rel="stylesheet" href="/static/([\w.]+)\?v=\w+" />', lambda m: f"<style>{file(m[1])}{ONLY}</style>", html)
    html = re.sub(r'<script type="text/plain"[^>]*></script>', '<script type="text/plain" id="voiceScript"></script>', html, count=0).replace('id="voiceScript"></script>', '></script>', html.count('type="text/plain"') - 1)
    html = re.sub(r'<script src="/static/([\w.]+)\?v=\w+"></script>', lambda m: f"<script>{file(m[1])}</script>", html)
    html = re.sub(r'if \("serviceWorker" in navigator\)[^\n]*', "", html)
    html = re.sub(r"(<main[^>]*>)", r'\1<p class="notice">An invented university, to try the branches. Press a dot or <strong>Open</strong> to go to a branch. Nothing can be saved here.</p>', html, count=1)
    html = html.replace("<script>", PLAY.replace("PACKED", packed).replace("WORLD", world.replace("</", "<\\/")) + "<script>", 1).replace("</title>", ", branches to try</title>" + ABOUT, 1)
    pictures = {p.name: "data:image/svg+xml;base64," + base64.b64encode(p.read_bytes()).decode() for p in (ROOT / "frontend" / "badges").glob("*.svg")}
    return re.sub(r"/static/badges/([\w-]+\.svg)", lambda m: pictures.get(m[1], ""), html)


ABOUT = """<meta name="claude:search" content="A demo of a campus app: one invented university with sixteen branches on a dark world map, each with its local time, buildings and rooms. Press a dot or a card to open a branch and see its rooms. Also known as multi-campus overview, branch switcher or world clock map.">"""
ONLY = """
#phaseTabs .tab:not([data-tab="tab-command"], [data-tab="tab-branches"]), #voiceTopbarBtn, #sseLiveBadge, #viewAs, #btnSignOut, .panel [data-act="section"] { display: none !important; }
"""
PLAY = """<script>
/* The answers of a real server to the invented organisation. Nothing leaves this page, and nothing in it can be saved. */
(() => {
  for (const name of ["sessionStorage", "localStorage"]) { // a page inside another one may not have them
    try { window[name].length; } catch {
      const kept = new Map();
      Object.defineProperty(window, name, { value: { getItem: (k) => kept.get(k) ?? null, setItem: (k, v) => kept.set(k, String(v)), removeItem: (k) => kept.delete(k), clear: () => kept.clear() } });
    }
  }
  for (const name of ["pushState", "replaceState"]) {
    const real = history[name].bind(history);
    history[name] = (...a) => { try { real(...a); } catch { /* the address of an embedded page cannot change */ } };
  }
  const world = WORLD;
  const answers = new Response(new Blob([Uint8Array.from(atob("PACKED"), (c) => c.charCodeAt(0))]).stream().pipeThrough(new DecompressionStream("gzip"))).json();
  const answer = (body, status = 200) => ({ ok: status < 400, status, headers: new Headers(), json: async () => body });
  const missing = window.unanswered = [];
  window.fetch = async (url, opts = {}) => {
    if (String(url).startsWith("/static/world.json")) return answer(world);
    const all = await answers;
    if ((opts.method || "GET") === "GET" && all[url]) return answer(structuredClone(all[url]));
    if ((opts.method || "GET") === "GET") missing.push(url);
    return answer({ detail: "This page is only to look around. Nothing is saved." }, 409);
  };
  window.EventSource = class { addEventListener() {} close() {} };
  location.hash ||= "#tab-branches";
})();
</script>
"""


if __name__ == "__main__":
    target = Path(sys.argv[1])
    target.write_text(page(answers()), encoding="utf-8")
    print(f"{target}: {target.stat().st_size // 1024} KB")

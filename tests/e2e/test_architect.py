#!/usr/bin/env python3
"""
From an architect, in a real browser: the drawings of an invented house become a building in 3D, a model and pictures are shown as they came. On a laptop
and on a phone.

    python tests/e2e/test_architect.py                     all checks
    python tests/e2e/test_architect.py phone               only those with this in their name
    PICTURES=folder python tests/e2e/test_architect.py     and keep pictures of what was seen
"""

from __future__ import annotations

import hashlib
import importlib.util
import os
import sys
import tempfile
import time
import traceback
from pathlib import Path
from typing import Any

from playwright.sync_api import Browser, Page, expect, sync_playwright

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import test_daily_jobs as jobs  # noqa: E402 - from this folder

from scripts import architect_sample, architect_sample_3d  # noqa: E402

# This browser has no graphics chip. These switches let its processor do the work instead, as Chrome does on old computers
WITH_3D = ["--enable-unsafe-swiftshader", "--use-angle=swiftshader", "--ignore-gpu-blocklist"]
GROUND = ["kingfisher_ground_floor_architecture.dxf", "kingfisher_ground_floor_water_and_drainage.dxf", "kingfisher_ground_floor_electrical.dxf"]
files = Path()


def picture(page: Page, name: str) -> None:
    if folder := os.environ.get("PICTURES"):
        Path(folder).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=f"{folder}/architect_{name}.png")


def nothing_lies_on_another(page: Page) -> None:
    """No button, field or tick box under the picture covers another one. What a label says counts too."""
    found = page.evaluate("""() => {
      const all = [...document.querySelectorAll('#archTools button, #archTools input, #archTools label, #archPictureTools button, #archPictureTools input, #archPictureTools label')].filter((e) => e.getClientRects().length);
      const place = (e) => { if (e.tagName !== 'LABEL') return e.getBoundingClientRect(); const r = document.createRange(); r.selectNodeContents(e); return r.getBoundingClientRect(); };
      return all.flatMap((a, n) => all.slice(n + 1).filter((b) => !a.contains(b) && !b.contains(a)).filter((b) => {
        const [p, q] = [place(a), place(b)];
        return Math.min(p.right, q.right) - Math.max(p.left, q.left) > 1 && Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top) > 1;
      }).map((b) => [a.id || a.textContent.trim(), b.id || b.textContent.trim()]));
    }""")
    assert not found, found


def begun(browser: Browser, name: str, size: dict | None = None) -> tuple[jobs.Window, Page]:
    w = jobs.Window(browser, "institution-owner", size)
    page = w.open("tab-architect")
    page.fill("#archNew [name=name]", name)
    page.click("#archNew button")
    expect(page.locator("#archTitle")).to_have_text(name)
    return w, page


def bring_drawings(page: Page, names: list[str]) -> None:
    before = page.evaluate("() => architectPage.project.sheets.length")
    page.set_input_files("#archDrawings", [files / n for n in names])
    page.wait_for_function("(n) => architectPage.project.sheets.length === n && document.getElementById('archLook').dataset.shown === `drawings ${architectPage.project.version}`", arg=before + len(names), timeout=60000)
    assert not page.inner_text("#archDrawingsSay"), page.inner_text("#archDrawingsSay")


def bring_file(page: Page, name: str) -> dict[str, Any]:
    page.set_input_files("#archFiles", files / name)
    page.wait_for_function("(n) => architectPage.project.files.some((f) => f.filename === n && f.ready && document.getElementById('archLook').dataset.shown === f.file_id)", arg=name, timeout=60000)
    return dict(page.evaluate("(n) => architectPage.project.files.find((f) => f.filename === n)", name))


def press(page: Page, place: list[float]) -> str:
    """Presses a place in the building, in metres, and gives what the card says."""
    page.locator(".arch-stage").scroll_into_view_if_needed()
    at = page.evaluate("([x, y, z]) => architectPage.space.onScreen(x, y, z)", place)
    (page.mouse.click if page.viewport_size["width"] > 600 else page.touchscreen.tap)(at["x"], at["y"])
    page.wait_for_timeout(150)
    return page.inner_text("#archInfo")


def middle_of_longest(page: Page, kind: str) -> list[float]:
    return list(page.evaluate("""(kind) => {
      const all = architectPage.space.shown.meshes.filter((m) => m.key === kind).flatMap((m) => m.owners.map((o) => ({ o, p: m.part.points })));
      const { o, p } = all.sort((a, b) => (b.o.info.long || 0) - (a.o.info.long || 0))[0];
      const sum = [0, 0, 0];
      for (let i = o.from * 9; i < o.from * 9 + 72; i += 1) sum[i % 3] += p[i] / 24;
      return sum; }""", kind))


def drawings_become_a_building(browser: Browser, size: dict | None = None) -> None:
    w, page = begun(browser, "Kingfisher House", size)
    expect(page.locator("#archEmpty")).to_be_visible()
    bring_drawings(page, GROUND)
    picture(page, f"drawings_{'phone' if size else 'laptop'}")
    for wide in (320, 375, 412) if size else (1280, 900):
        page.set_viewport_size({"width": wide, "height": 812})
        nothing_lies_on_another(page)
    page.set_viewport_size(size or jobs.LAPTOP)
    assert page.evaluate("() => architectPage.space.numbers().triangles") > 5000
    wide = page.evaluate("() => ['min', 'max'].map((k) => ['x', 'z'].map((a) => architectPage.space.shown.meshes.filter((m) => m.key === 'walls').reduce((v, m) => { m.mesh.geometry.computeBoundingBox(); return Math[k](v, m.mesh.geometry.boundingBox[k][a]); }, k === 'min' ? 1e9 : -1e9)))")
    assert abs(wide[1][0] - wide[0][0] - 16.3) < 0.03 and abs(wide[1][1] - wide[0][1] - 10.3) < 0.03, wide  # as large as in the drawing

    page.get_by_role("button", name="Only water and drains").click()
    assert page.evaluate("() => architectPage.space.groups().filter((g) => g.on && ['power', 'lighting', 'data', 'furniture'].includes(g.key)).length") == 0
    said = press(page, middle_of_longest(page, "cold_water"))
    for part in ("Cold water", "Ø25 CW AT +2700 AFFL", "4.9 m", "25 mm across", "2.7 m", "from the drawing", "P-DOMW-COLD"):
        assert part in said, f"{part!r} is not in {said!r}"
    picture(page, f"pipe_{'phone' if size else 'laptop'}")
    page.get_by_role("button", name="Only electricity").click()
    expect(page.locator("#archInfo")).to_be_hidden()  # it was about a pipe that is not shown any more
    said = press(page, middle_of_longest(page, "power"))
    assert "Power and sockets" in said and "assumed" in said, said

    page.get_by_role("button", name="Everything").click()
    page.locator("#archLayers [data-layer=walls]").uncheck()
    assert page.evaluate("() => architectPage.space.shown.meshes.filter((m) => m.key === 'walls').every((m) => !m.mesh.visible)")
    page.locator("#archLayers [data-layer=walls]").check()
    page.locator("#archCut").fill("50")
    page.locator("#archCut").fill("100")

    page.get_by_role("button", name="Measure", exact=True).click()
    floor = page.evaluate("() => { const f = architectPage.space.shown.meshes.find((m) => m.key === 'floor_plate').mesh.geometry; f.computeBoundingBox(); return f.boundingBox; }")
    page.evaluate("() => architectPage.space.only(['floor_plate'])")
    press(page, [floor["min"]["x"] + 3, 0, floor["min"]["z"] + 3])
    press(page, [floor["min"]["x"] + 6, 0, floor["min"]["z"] + 7])
    expect(page.locator("#archSays")).to_contain_text("Level")
    long = float(page.inner_text("#archSays").split(" m")[0])
    assert abs(long - 5) < 0.12, page.inner_text("#archSays")  # 3, 4, 5
    page.get_by_role("button", name="Everything").click()

    page.get_by_role("button", name="Walk", exact=True).click()
    feet = page.evaluate("() => architectPage.space.feet")
    assert abs(feet["y"]) < 0.05, feet
    there = page.evaluate("""async () => { const s = architectPage.space; s.hold('forward', true); await new Promise((r) => setTimeout(r, 4000)); s.hold('forward', false); return s.feet; }""")
    assert abs(there["x"] - feet["x"]) + abs(there["z"] - feet["z"]) > 0.4, there
    assert wide[0][0] < there["x"] < wide[1][0] and wide[0][1] < there["z"] < wide[1][1], f"walked through the wall: {there}"
    expect(page.locator("#archPad")).to_be_visible()
    picture(page, f"walk_{'phone' if size else 'laptop'}")
    page.locator("#archTools").get_by_role("button", name="Large", exact=True).click()
    stage = page.locator("#archCanvas").bounding_box()
    assert stage and stage["height"] > page.viewport_size["height"] * 0.5, stage
    assert page.evaluate(jobs.TOO_WIDE) == {"page": 0, "found": []}
    picture(page, f"large_{'phone' if size else 'laptop'}")
    page.keyboard.press("Escape")
    assert not page.evaluate("() => document.body.classList.contains('has-large')")
    page.get_by_role("button", name="See all of it").click()
    expect(page.locator("#archPad")).to_be_hidden()
    assert page.evaluate(jobs.TOO_WIDE) == {"page": 0, "found": []}
    assert not w.errors, w.errors


def drawings_on_a_phone(browser: Browser) -> None:
    drawings_become_a_building(browser, jobs.PHONE)


def a_person_says_what_a_drawing_does_not(browser: Browser) -> None:
    w, page = begun(browser, "Heron House")
    bring_drawings(page, GROUND[2:])
    page.locator("#archNotes select").select_option("gas")
    page.wait_for_function("() => architectPage.space.groups().some((g) => g.key === 'gas' && g.length > 1)")
    said = press(page, middle_of_longest(page, "gas"))
    assert "Gas" in said and "assumed" in said, said
    page.locator("#archInfo").get_by_role("button", name="Change this layer").click()
    page.fill("dialog:modal [name=height]", "1.1")
    page.fill("dialog:modal [name=size]", "32")
    page.locator("dialog:modal").get_by_role("button", name="Keep it").click()
    expect(page.locator("dialog:modal")).to_have_count(0)
    page.wait_for_function("() => document.getElementById('archLook').dataset.shown === `drawings ${architectPage.project.version}`")
    said = press(page, middle_of_longest(page, "gas"))
    assert "32 mm across" in said and "1.1 m" in said and "you said it" in said, said
    page.locator("#archSheets [data-act=archFloor]").click()
    page.fill("dialog:modal [name=storey]", "4")
    page.locator("dialog:modal").get_by_role("button", name="Keep it").click()
    expect(page.locator("#archSheets")).to_contain_text("4 m from floor to floor, you said it")
    page.locator("#archSheets [data-act=archFloor]").click()
    page.fill("dialog:modal [name=storey]", "")
    page.locator("dialog:modal").get_by_role("button", name="Keep it").click()
    expect(page.locator("#archSheets")).to_contain_text("3.2 m from floor to floor, assumed")
    page.locator("#archSheets [data-act=archSheet]").click()
    page.fill("dialog:modal [name=level]", "2")
    page.locator("dialog:modal").get_by_role("button", name="Keep it").click()
    expect(page.locator("#archSheets")).to_contain_text("Floor 2")
    page.locator("#archSheets [data-act=archSheetGone]").click()
    page.locator("dialog:modal").get_by_role("button", name="Remove it").click()
    expect(page.locator("#archEmpty")).to_be_visible()
    page.set_input_files("#archDrawings", {"name": "plan.dwg", "mimeType": "application/octet-stream", "buffer": b"AC1032" + bytes(200)})
    expect(page.locator("#archDrawingsSay")).to_contain_text("DXF")
    page.click("[data-act=deleteArch]")
    page.locator("dialog:modal").get_by_role("button", name="Delete it").click()
    expect(page.locator("#archList")).to_be_visible()
    expect(page.locator("#archProjects")).not_to_contain_text("Heron House")
    assert [e for e in w.errors if not e.startswith("400 POST")] == [], w.errors  # only the DWG was refused


def a_model_as_it_came(browser: Browser) -> None:
    w, page = begun(browser, "Garden Pavilion")
    about = bring_file(page, "pavilion.glb")
    assert page.evaluate("() => architectPage.space.numbers().textures") >= 2
    sizes = page.evaluate("() => architectPage.space.shown.meshes.flatMap((m) => [m.mesh.material].flat()).filter((m) => m.map).map((m) => m.map.image.naturalWidth || m.map.image.width)")
    assert sizes and set(sizes) == {1024}, sizes  # the pictures on its surfaces have every point
    page.evaluate("() => architectPage.space.only(['Furniture'])")
    at = page.evaluate("() => { const m = architectPage.space.shown.meshes.find((m) => m.name === 'Table').mesh; m.geometry.computeBoundingBox(); const b = m.geometry.boundingBox.clone().applyMatrix4(m.matrixWorld); return [(b.min.x + b.max.x) / 2, b.max.y, (b.min.z + b.max.z) / 2]; }")
    assert "Table" in press(page, at)
    page.get_by_role("button", name="Walk", exact=True).click()
    picture(page, "model_walk")
    with page.expect_download() as saved:
        page.locator("#archFileList [data-act=archFileSave]").click()
    got = Path(saved.value.path()).read_bytes()
    assert hashlib.sha256(got).hexdigest() == about["sha256"] == hashlib.sha256((files / "pavilion.glb").read_bytes()).hexdigest()
    if importlib.util.find_spec("ifcopenshell") is None:
        page.set_input_files("#archFiles", files / "house.ifc")
        expect(page.locator("#archFilesSay")).to_contain_text("Export the model as GLB")
        print("    an IFC was refused kindly, because ifcopenshell is not installed here", flush=True)
        return
    bring_file(page, "house.ifc")
    assert [f["name"] for f in page.evaluate("() => architectPage.space.floors()")] == ["Ground Floor", "First Floor"]
    counts = lambda: page.evaluate("() => Object.fromEntries([...document.querySelectorAll('#archLayers li')].map((li) => [li.querySelector('[data-layer]').dataset.layer, parseInt(li.querySelector('.small').textContent) || 0]))")
    shown = lambda: page.evaluate("() => architectPage.space.shown.meshes.filter((m) => m.mesh.visible).reduce((n, m) => ({ ...n, [m.key]: (n[m.key] || 0) + 1 }), {})")
    whole = counts()
    assert whole == shown(), (whole, shown())
    for floor in ("Ground Floor", "First Floor"):  # the list says how much there is of what one sees, not of the whole building
        page.locator("#archFloors").get_by_role("button", name=floor, exact=True).click()
        assert {k: n for k, n in counts().items() if n} == shown(), (floor, counts(), shown())
        assert counts().keys() == whole.keys() and sum(counts().values()) < sum(whole.values()), (floor, counts(), whole)
    page.locator("#archFloors").get_by_role("button", name="All floors").click()
    assert counts() == whole, (counts(), whole)
    page.get_by_role("button", name="Only water and drains").click()
    picture(page, "ifc_water")
    page.click("[data-act=closeArch]")
    w.asked.clear()
    page.set_input_files("#archLocal", files / "pavilion.glb")  # only looked at: nothing is sent
    page.wait_for_function("() => architectPage.space?.shown && document.getElementById('archLook').dataset.shown === 'local'")
    expect(page.locator("#archNote")).to_contain_text("stays on your device")
    assert not [u for u in w.asked if "/architect/" in u], w.asked
    assert not w.errors, w.errors


def what_is_sent_stays_with_its_building(browser: Browser) -> None:
    """Somebody adds files, closes the building while they are on their way, and opens another one."""
    w, page = begun(browser, "Stork House")
    held: list[Any] = []
    waits = True
    def hold(route: Any) -> None:
        held.append(route) if waits else route.continue_()
    def on_its_way(where: str) -> None:
        for _ in range(100):
            if held:
                return
            page.wait_for_timeout(50)
        raise AssertionError(f"nothing was sent to {where}")
    def go_on(field: str) -> None:
        nonlocal waits
        waits = False
        while held:
            held.pop().continue_()
        expect(page.locator(field)).to_be_enabled(timeout=60000)
        waits = True

    page.route("**/drawings", hold)
    page.set_input_files("#archDrawings", [files / n for n in GROUND[:2]])
    on_its_way("drawings")
    page.click("[data-act=closeArch]")
    page.fill("#archNew [name=name]", "Ibis House")
    page.click("#archNew button")
    expect(page.locator("#archTitle")).to_have_text("Ibis House")
    expect(page.locator("#archDrawingsSay")).to_contain_text("on their way to Stork House")
    go_on("#archDrawings")
    expect(page.locator("#toast")).to_contain_text("Stork House")
    expect(page.locator("#archTitle")).to_have_text("Ibis House")  # nobody is taken back to the other building
    assert page.evaluate("() => architectPage.project.sheets.length") == 0, "a drawing of Stork House is in Ibis House"
    expect(page.locator("#archDrawingsSay")).to_have_text("")

    page.unroute("**/drawings")
    page.route("**/pieces/0", hold)
    page.set_input_files("#archFiles", files / "pavilion.glb")
    on_its_way("pieces")
    page.click("[data-act=closeArch]")
    sent: list[str] = []
    page.on("request", lambda r: sent.append(r.url) if "/files/" in r.url else None)
    mine = page.evaluate("() => { const was = state.tenantId; state.tenantId = 'another-branch'; return was; }")  # and somebody looks at another branch meanwhile
    with page.expect_response("**/done"):
        waits = False
        held.pop().continue_()
    assert sent and all(f"/architect/{mine}/" in url for url in sent), sent
    page.evaluate("(was) => { state.tenantId = was; }", mine)
    page.wait_for_function("() => !document.getElementById('archFiles').disabled")
    page.evaluate("() => sections['tab-architect']()")
    go_on("#archFiles")
    expect(page.locator("#archProjects li", has_text="Ibis House")).to_contain_text("1 3D model")  # it has arrived, although the building was closed
    page.locator("#archProjects li", has_text="Stork House").get_by_role("button", name="Open").click()
    page.wait_for_function("() => architectPage.project?.name === 'Stork House' && architectPage.project.sheets.length === 2 && architectPage.project.files.length === 0")

    page.set_input_files("#archDrawings", {"name": "broken.dxf", "mimeType": "application/octet-stream", "buffer": b"hello"})
    expect(page.locator("#archDrawingsSay")).to_contain_text("broken.dxf")
    page.click("[data-act=closeArch]")
    page.locator("#archProjects li", has_text="Ibis House").get_by_role("button", name="Open").click()
    expect(page.locator("#archTitle")).to_have_text("Ibis House")
    expect(page.locator("#archDrawingsSay")).to_have_text("")  # that was about the other building
    assert [e for e in w.errors if not e.startswith("400 POST") and "another-branch" not in e] == [], w.errors


def pictures_to_stand_in(browser: Browser, size: dict | None = None) -> None:
    w, page = begun(browser, "Pictures", size)
    bring_drawings(page, GROUND[:1])
    bring_file(page, "studio_360.jpg")
    now = page.evaluate("() => architectPage.pictures.numbers()")
    assert (now["w"], now["h"], now["of"]) == (8192, 4096, 32), now
    for _ in range(4):
        page.locator("#archPictureTools").get_by_role("button", name="Closer").click()
    page.wait_for_function("() => architectPage.pictures.numbers().pieces >= 2", timeout=15000)  # from near, the full picture is there
    picture(page, f"around_{'phone' if size else 'laptop'}")
    bring_file(page, "outside.jpg")
    assert page.evaluate("() => { const i = document.querySelector('#archAround img'); return [i.naturalWidth, i.naturalHeight]; }") == [6000, 4000]
    page.get_by_role("button", name="Add a point").click()
    page.locator("#archAround").scroll_into_view_if_needed()
    box = page.locator("#archAround").bounding_box()
    assert box
    (page.touchscreen.tap if size else page.mouse.click)(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.locator("dialog:modal [name=to]").select_option(label="studio_360")
    page.locator("dialog:modal").get_by_role("button", name="Put it there").click()
    spot = page.get_by_role("button", name="To studio_360")
    expect(spot).to_be_visible()
    point = page.evaluate("() => architectPage.project.points[0]")
    assert abs(point["x"] - 0.5) < 0.02 and abs(point["y"] - 0.5) < 0.02, point
    spot.click()
    page.wait_for_function("() => architectPage.pictures.numbers()?.w === 8192")
    page.click("#archPlaceIt")  # where in the building it was taken
    page.wait_for_function("() => document.getElementById('archLook').dataset.shown.startsWith('drawings')")
    page.evaluate("() => architectPage.space.only(['floor_plate'])")
    page.wait_for_timeout(200)
    press(page, [4, 0, 4])
    page.wait_for_function("() => architectPage.project.files.find((f) => f.filename === 'studio_360.jpg').place")
    page.wait_for_function("() => document.getElementById('archLook').dataset.shown === `drawings ${architectPage.project.version}`")
    place = page.evaluate("() => architectPage.project.files.find((f) => f.filename === 'studio_360.jpg').place")
    assert place["level"] == 0 and abs(place["x"] - 4) < 0.25 and abs(place["y"] - 4) < 0.25, place
    picture(page, f"place_{'phone' if size else 'laptop'}")
    press(page, [place["x"], 1.55, place["y"]])  # the blue sign opens it
    page.wait_for_function("() => architectPage.pictures.numbers()?.w === 8192")
    assert page.evaluate(jobs.TOO_WIDE) == {"page": 0, "found": []}
    assert not w.errors, w.errors


def pictures_on_a_phone(browser: Browser) -> None:
    pictures_to_stand_in(browser, jobs.PHONE)


def with_the_keyboard_alone(browser: Browser) -> None:
    """Points in a picture, where a picture was taken and what a part is: everything that a press in the picture does also goes without a mouse."""
    w, page = begun(browser, "Keyboard")
    bring_drawings(page, GROUND[:1])
    keys = page.keyboard
    cross = page.locator("#archAround .arch-cross")

    def point(says: str, *way: tuple[str, int]) -> dict[str, Any]:
        page.get_by_role("button", name="Add a point").focus()
        keys.press("Enter")
        expect(cross).to_be_visible()
        expect(page.locator("#archAround")).to_be_focused()
        expect(page.locator("#archSays")).to_contain_text("Enter")
        for key, times in way:
            for _ in range(times):
                keys.press(key)
        if says == "right":
            picture(page, "keyboard_cross")
        keys.press("Enter")
        page.locator("dialog:modal [name=text]").fill(says)
        keys.press("Enter")
        expect(page.locator("dialog:modal")).to_have_count(0)
        expect(page.get_by_role("button", name=says, exact=True).first).to_be_attached()
        expect(cross).to_be_hidden()
        return dict(page.evaluate("(says) => architectPage.project.points.find((p) => p.text === says)", says))

    def drawn_at(says: str) -> list[float]:
        page.evaluate("() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))")
        return list(page.evaluate("""(says) => { const at = document.getElementById("archAround").getBoundingClientRect(); const s = [...document.querySelectorAll("#archAround .spot")].find((b) => b.getAttribute("aria-label") === says).getBoundingClientRect();
          return [(s.left + s.width / 2 - at.left) / at.width, (s.top + s.height / 2 - at.top) / at.height]; }""", says))

    bring_file(page, "studio_360.jpg")
    middle = point("middle")
    assert abs(middle["x"] - 0.5) < 0.02 and abs(middle["y"] - 0.5) < 0.02, middle
    right = point("right", ("ArrowRight", 10), ("ArrowUp", 4))
    assert 0.5 < right["x"] < 0.75 and 0.3 < right["y"] < 0.5, right
    assert drawn_at("right")[0] > 0.6 and drawn_at("right")[1] < 0.5, drawn_at("right")  # the sign is where the cross was
    behind = point("behind", ("ArrowRight", 110))  # the picture comes along when the cross has reached the edge
    assert behind["x"] > 0.8 or behind["x"] < 0.4, behind
    page.get_by_role("button", name="Add a point").focus()
    keys.press("Enter")
    keys.press("Escape")
    expect(cross).to_be_hidden()
    assert not page.evaluate("() => architectPage.pictures.choosing")

    bring_file(page, "outside.jpg")
    corner = point("corner", ("ArrowLeft", 90), ("ArrowDown", 90))
    assert 0 <= corner["x"] < 0.03 and 0.97 < corner["y"] <= 1, corner  # every place of it can be reached, and none beside it

    page.locator("#archPlaceIt").focus()
    keys.press("Enter")
    page.wait_for_function("() => document.getElementById('archLook').dataset.shown.startsWith('drawings')")
    page.evaluate("() => architectPage.space.only(['floor_plate'])")
    page.locator("#archCanvas").focus()
    expect(page.locator("#archCanvas + .arch-cross")).to_be_visible()
    eye = page.evaluate("() => architectPage.space.looksAt()")
    keys.down("d")  # the letters move, the arrows turn
    page.wait_for_function("(was) => { const at = architectPage.space.looksAt(); return Math.hypot(at.x - was.x, at.z - was.z) > 1; }", arg=eye, timeout=10000)
    keys.up("d")
    keys.press("Enter")
    page.wait_for_function("() => architectPage.project.files.find((f) => f.filename === 'outside.jpg').place", timeout=10000)
    page.wait_for_function("() => document.getElementById('archLook').dataset.shown === `drawings ${architectPage.project.version}`")
    page.locator("#archCanvas").focus()
    keys.press("Enter")
    expect(page.locator("#archInfo")).to_be_visible()  # what is in the middle
    assert not w.errors, w.errors


def nobody_else_has_the_page(browser: Browser) -> None:
    for who in ("student", "teacher", "manager"):
        w = jobs.Window(browser, who)
        assert "tab-architect" not in w.sections(), who
        assert w.page.evaluate("async () => (await fetch(`/api/v1/architect/${here()}`)).status") == 403, who
        w.close()


CHECKS = [drawings_become_a_building, drawings_on_a_phone, a_person_says_what_a_drawing_does_not, a_model_as_it_came, what_is_sent_stays_with_its_building, pictures_to_stand_in, pictures_on_a_phone, with_the_keyboard_alone, nobody_else_has_the_page]


def main() -> int:
    global files
    wanted = [c for c in CHECKS if not sys.argv[1:] or any(word in c.__name__ for word in sys.argv[1:])]
    failed = 0
    with tempfile.TemporaryDirectory() as folder:
        files = Path(folder) / "files"
        files.mkdir()
        for name, data in architect_sample.files().items():
            (files / name).write_bytes(data)
        if any(w.__name__.startswith(("pictures", "a_model", "what_is_sent", "with_the_keyboard")) for w in wanted):
            for name, data in {"pavilion.glb": architect_sample_3d.as_glb(1024), "house.ifc": architect_sample_3d.as_ifc(), **{n: d for n, d in architect_sample_3d.files().items() if n.endswith(".jpg")}}.items():
                (files / name).write_bytes(data)
        server = jobs._start(folder, port := jobs._free_port())
        jobs.base = f"http://localhost:{port}"
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(executable_path=os.environ.get("CHROME_PATH") or None, args=WITH_3D)
                for check in wanted:
                    began = time.time()
                    try:
                        check(browser)
                        print(f"  [PASS] {check.__name__} ({time.time() - began:.0f}s)", flush=True)
                    except Exception:
                        failed += 1
                        print(f"  [FAIL] {check.__name__}: {traceback.format_exc()[-1500:]}", flush=True)
                        for page in [page for context in browser.contexts for page in context.pages]:
                            print("         the page says:", page.evaluate("() => ['archSays', 'archDrawingsSay', 'archFilesSay', 'archInfo'].map((i) => document.getElementById(i)?.innerText || '').join(' | ').slice(0, 900)"), flush=True)
                            picture(page, f"failed_{check.__name__}")
                    for context in browser.contexts:
                        context.close()
                browser.close()
        finally:
            server.terminate()
            server.wait(timeout=15)
    print(f"From an architect: {len(wanted) - failed}/{len(wanted)} passed.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""
The detailed 3D view of a building in a real browser: it draws, on a laptop and on a phone, one can walk in it, nothing comes from another
place, and where it cannot be, the simple view is there. Also how fast it is on a computer without a graphics chip, which is slower than any phone.

    python tests/e2e/test_detailed_3d.py                 all checks
    python tests/e2e/test_detailed_3d.py speed           only those with this in their name
    PICTURES=folder python tests/e2e/test_detailed_3d.py and keep pictures of what was seen
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path
from typing import Any

from playwright.sync_api import Browser, Page, expect, sync_playwright

sys.path.insert(0, os.path.dirname(__file__))
import test_daily_jobs as jobs  # noqa: E402 - from this folder

# This browser has no graphics chip. These switches let its processor do the work instead, as Chrome does on old computers
ROOT = Path(__file__).resolve().parents[2]
WITH_3D = ["--enable-unsafe-swiftshader", "--use-angle=swiftshader", "--ignore-gpu-blocklist"]
WORDS = "Three-floor block called Raman Block with 4 classrooms on each floor, two computer labs, a chemistry lab, a library for 60, 3 offices, a meeting room, a canteen for 60, two staircases, a lift and 2 entrances"
LARGE = "Six-floor block called Bhabha Block with 14 classrooms for 60 on each floor, 4 offices on each floor, 2 laboratories on each floor, four staircases, two lifts, 4 entrances"
WANTS_IT = "try { localStorage.setItem('omnispace_simple_3d', '0'); } catch {}"  # whoever chose the detailed view keeps it, however slow it is


def published(browser: Browser, words: str) -> None:
    admin = jobs.Window(browser, "institution-owner")
    admin.page.evaluate("""async (text) => {
      const at = (rest = "") => `/api/v1/building-plans/${here()}${rest}`;
      const plan = await send("POST", at(), { text });
      await send("POST", at(`/${plan.plan_id}/publish`), { version: plan.version });
    }""", words)
    admin.close()


def picture(page: Page, name: str) -> None:
    folder = os.environ.get("PICTURES")
    if folder:
        Path(folder).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=f"{folder}/{name}.png")
    if name.startswith(("best", "file", "failed")):
        import base64
        print(f"PIC {name} " + base64.b64encode(page.screenshot(type="jpeg", quality=45)).decode(), flush=True)


def colours(page: Page, what: str) -> int:
    """How many different colours a piece of the page has: an empty canvas has one."""
    shot = page.locator(what).screenshot()
    return int(page.evaluate("""async (bytes) => {
      const image = await createImageBitmap(new Blob([new Uint8Array(bytes)], { type: "image/png" }));
      const c = Object.assign(document.createElement("canvas"), { width: image.width, height: image.height }).getContext("2d");
      c.drawImage(image, 0, 0);
      const d = c.getImageData(0, 0, image.width, image.height).data;
      const all = new Set();
      for (let n = 0; n < d.length; n += 28) all.add((d[n] >> 2) << 12 | (d[n + 1] >> 2) << 6 | d[n + 2] >> 2);
      return all.size;
    }""", list(shot)))


def still(page: Page, view: str = "way") -> dict[str, Any]:
    """Waits until the view does not move any more, and gives its numbers."""
    page.wait_for_timeout(600)
    before = ""
    for _ in range(60):
        now = page.evaluate("(v) => { planView.views[v].detailed.paint(); return JSON.stringify(planView.views[v].detailed.look); }", view)
        if now == before:
            break
        before = now
        page.wait_for_timeout(300)
    return dict(page.evaluate("(v) => ({ ...planView.views[v].detailed.stats })", view))


def way_to(browser: Browser, building: str, size: dict | None = None, before: str = WANTS_IT) -> jobs.Window:
    w = jobs.Window(browser, "student", size)
    w.page.add_init_script(before)
    w.page.evaluate(before)
    page = w.open("tab-wayfinding")
    page.locator("#wayfindingBuildingStrip button", has_text=building).click()
    expect(page.locator("#waySvg .part").first).to_be_visible()
    return w


def detailed(browser: Browser, building: str = "Raman Block", size: dict | None = None) -> jobs.Window:
    w = way_to(browser, building, size)
    w.page.click('#buildingPlan [data-view="3d"]')
    expect(w.page.locator("#wayDetail")).to_be_visible(timeout=60000)
    expect(w.page.locator("#wayCanvas")).to_be_hidden()
    return w


# ---- the checks ----------------------------------------------------------------------------------------
def a_student_looks_at_a_building_and_walks_in_it(browser: Browser) -> None:
    w = way_to(browser, "Raman Block")
    page = w.page
    assert not [u for u in w.asked if "building_3d" in u or "three-" in u], "loaded before anybody opened it"
    page.click('#buildingPlan [data-view="3d"]')
    expect(page.locator("#wayDetail")).to_be_visible(timeout=60000)
    stats = still(page)
    assert stats["triangles"] > 5000, stats
    assert colours(page, "#wayDetail") > 300
    expect(page.locator("#waySays")).to_contain_text("made up")
    expect(page.locator("#wayMore [data-does=outside]")).to_have_attribute("aria-pressed", "true")
    page.locator("#wayDetail").scroll_into_view_if_needed()
    picture(page, "laptop_outside")
    # A room upstairs: its floor opens, with the way in it
    upstairs = page.evaluate("() => state.data.spaces.find((s) => s.building_name === 'Raman Block' && /2/.test(s.floor_name)).space_id")
    page.select_option("#wayTo", upstairs)
    expect(page.locator("#waySteps")).to_contain_text("up to Floor 2")
    expect(page.locator("#wayMore [data-does=outside]")).to_have_attribute("aria-pressed", "false")
    page.locator("#wayFloors button", has_text="Floor 2").click()
    assert still(page)["triangles"] > stats["triangles"], "no furniture"
    assert colours(page, "#wayDetail") > 300
    picture(page, "laptop_floor")
    # Stand in it, look around, walk, and come back
    code = page.evaluate("(id) => roomById(id).code", upstairs)
    page.locator("#wayMore [data-does=inside]").click()
    expect(page.locator("#waySays")).to_contain_text(f"You are in {code}")
    still(page)
    assert colours(page, "#wayDetail") > 200
    picture(page, "laptop_inside")
    page.locator("#wayDetail").focus()
    for key in ("ArrowUp", "ArrowUp", "ArrowLeft", "ArrowRight", "ArrowDown"):
        page.keyboard.press(key)
    page.locator("#wayMore [data-does=inside]").click()
    expect(page.locator("#waySays")).to_contain_text("made up")
    # Turned with the mouse, and by a press on a room that room is looked for
    box = page.locator("#wayDetail").bounding_box()
    middle = (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    yaw = page.evaluate("() => planView.views.way.detailed.look.yaw")
    page.mouse.move(*middle)
    page.mouse.down()
    page.mouse.move(middle[0] + 120, middle[1], steps=6)
    page.mouse.up()
    assert abs(page.evaluate("() => planView.views.way.detailed.look.yaw") - yaw) > 0.5
    still(page)
    before = page.input_value("#wayTo")
    for part in (0.5, 0.42, 0.58, 0.35, 0.65):
        page.mouse.click(box["x"] + box["width"] * part, box["y"] + box["height"] * 0.42)
        page.wait_for_timeout(700)
        if page.input_value("#wayTo") != before:
            break
    assert page.input_value("#wayTo") != before, "a press on a room does nothing"
    # Large, and back with Escape
    page.locator("#waySolid [data-does=large]").click()
    large = page.locator("#buildingPlan").bounding_box()
    assert large["width"] >= 1350 and large["height"] >= 890, large
    assert page.locator("#wayDetail").bounding_box()["height"] > 600
    still(page)
    picture(page, "laptop_large")
    page.keyboard.press("Escape")
    expect(page.locator("#buildingPlan")).not_to_have_class(re.compile("is-large"))
    # The simple drawing is one tick away, and stays chosen on this device
    page.locator("#waySimple").check()
    expect(page.locator("#wayCanvas")).to_be_visible()
    assert page.evaluate("() => localStorage.getItem('omnispace_simple_3d')") == "1"
    assert not [u for u in w.asked if not u.startswith("/") and not u.startswith("data:") and not u.startswith("blob:")], "something came from another place"
    assert not w.errors, w.errors


def the_same_on_a_phone(browser: Browser) -> None:
    w = detailed(browser, size=jobs.PHONE)
    page = w.page
    still(page)
    page.locator("#wayDetail").scroll_into_view_if_needed()
    assert colours(page, "#wayDetail") > 200
    picture(page, "phone_outside")
    assert page.evaluate("() => document.documentElement.scrollWidth - innerWidth") <= 1, "wider than the phone"
    page.locator("#waySolid [data-does=large]").click()
    page.locator("#wayFloors button").first.click()
    still(page)
    picture(page, "phone_large")
    box = page.locator("#wayDetail").bounding_box()
    assert box["height"] > 380, box
    # two fingers
    zoom = page.evaluate("() => planView.views.way.detailed.look.zoom")
    cdp = page.context.new_cdp_session(page)
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    fingers = lambda far: [{"x": x - far, "y": y, "id": 0}, {"x": x + far, "y": y, "id": 1}]  # noqa: E731
    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": fingers(40)})
    for far in (50, 65, 80, 100):
        cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": fingers(far)})
        page.wait_for_timeout(60)
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    assert page.evaluate("() => planView.views.way.detailed.look.zoom") > zoom * 1.5, "two fingers do not bring it closer"
    still(page)
    page.locator("#wayMore [data-does=inside]").click()
    expect(page.locator("#waySays")).to_contain_text("You are in")
    still(page)
    picture(page, "phone_inside")
    page.locator("#waySolid [data-does=large]").click()
    assert not w.errors, w.errors


def a_plan_that_is_being_drawn(browser: Browser) -> None:
    a = jobs.Window(browser, "institution-owner")
    a.page.evaluate(WANTS_IT)
    page = a.open("tab-building-plans")
    page.fill("#designWords [name=text]", "Two-floor block called Sketch Block with 3 classrooms on each floor, one office and a lift")
    page.get_by_role("button", name="Draw it").click()
    expect(page.locator("#designTitle")).to_have_text("Sketch Block")
    page.click('#designPlan [data-view="3d"]')
    expect(page.locator("#designDetail")).to_be_visible(timeout=60000)
    assert still(page, "design")["triangles"] > 3000
    page.locator("#designFloors button", has_text="Floor 2").click()
    still(page, "design")
    box = page.locator("#designDetail").bounding_box()
    for part in (0.5, 0.4, 0.6, 0.3, 0.7):
        page.mouse.click(box["x"] + box["width"] * part, box["y"] + box["height"] * 0.42)
        page.wait_for_timeout(500)
        if page.locator("#designPartForm [name=name]").count():
            break
    page.fill("#designPartForm [name=name]", "Raman seminar")
    page.click("#designPartForm [type=submit]")
    expect(page.locator("#designVersions")).to_contain_text("described")
    assert still(page, "design")["triangles"] > 3000
    picture(page, "planner")
    page.click("#designUndo")
    expect(page.locator("#designRedo")).to_be_enabled()
    page.click('#designPlan [data-view="flat"]')
    expect(page.locator("#designSvg")).to_be_visible()
    # Nobody else sees a plan that is not published, in 3D no more than before
    s = jobs.Window(browser, "student")
    there = s.open("tab-wayfinding")
    expect(there.locator("#wayfindingBuildingStrip")).not_to_contain_text("Sketch Block")
    assert not a.errors and not s.errors, (a.errors, s.errors)


def where_it_cannot_be_the_simple_view_is_there(browser: Browser) -> None:
    none = "(() => { const own = HTMLCanvasElement.prototype.getContext; HTMLCanvasElement.prototype.getContext = function (kind, ...more) { return /webgl/.test(kind) ? null : own.call(this, kind, ...more); }; })()"
    w = way_to(browser, "Raman Block", before=none)
    page = w.page
    page.click('#buildingPlan [data-view="3d"]')
    expect(page.locator("#waySays")).to_contain_text("cannot draw the detailed view")
    expect(page.locator("#wayCanvas")).to_be_visible()
    expect(page.locator("#waySimple")).to_be_disabled()
    assert colours(page, "#wayCanvas") > 20
    page.locator('#waySolid [data-move="left"]').click()
    assert not w.errors, w.errors
    # The files do not come
    w = jobs.Window(browser, "student")
    page = w.open("tab-wayfinding")
    page.evaluate("() => { document.querySelector('script.for-3d').dataset.src = '/static/vendor/not-there.js'; }")
    page.locator("#wayfindingBuildingStrip button", has_text="Raman Block").click()
    page.click('#buildingPlan [data-view="3d"]')
    expect(page.locator("#waySays")).to_contain_text("could not be loaded")
    expect(page.locator("#wayCanvas")).to_be_visible()
    assert colours(page, "#wayCanvas") > 20
    # The graphics chip gives up in the middle of it
    w = detailed(browser)
    page = w.page
    still(page)
    page.evaluate("() => document.getElementById('wayDetail').getContext('webgl2').getExtension('WEBGL_lose_context').loseContext()")
    expect(page.locator("#waySays")).to_contain_text("has stopped", timeout=15000)
    expect(page.locator("#wayCanvas")).to_be_visible()
    assert not w.errors, w.errors


def settled(page: Page, view: str) -> dict[str, Any]:
    """As still(), for a view that is not one of the app's own."""
    page.wait_for_timeout(500)
    page.wait_for_function(f"() => {{ const now = JSON.stringify([...{view}.look ? Object.values({view}.look) : [], {view}.isInside()]); const same = now === window.was; window.was = now; return same; }}", polling=400, timeout=60000)
    page.wait_for_timeout(1500)
    return dict(page.evaluate(f"() => {{ {view}.paint(); return {{ ...{view}.stats }}; }}"))


def with_all_details(browser: Browser) -> None:
    """A computer without a graphics chip is given the fast level by the view itself, so here the best one is asked for: on the page of the app, with its rules
    for scripts, and in the file that everybody can open with a double click (scripts/make_3d_tryout.py)."""
    w = detailed(browser)
    page = w.page
    said: list[str] = []
    page.on("console", lambda m: said.append(m.text) if m.type in ("error", "warning") else None)
    page.evaluate("""async () => {
      const { model } = await api(`/api/v1/buildings/${encodeURIComponent(state.data.buildings.find((b) => b.name === "Raman Block").building_id)}/model?tenant_id=${here()}`);
      const box = Object.assign(document.createElement("div"), { id: "finest" });
      box.style.cssText = "position: fixed; inset: 0; z-index: 9999; background: #000";
      for (const id of ["finest3d", "finestNames"]) { // not as text: the page allows no style in it
        const canvas = Object.assign(document.createElement("canvas"), { id });
        canvas.style.cssText = "position: absolute; inset: 0; width: 100%; height: 100%";
        box.append(canvas);
      }
      document.body.append(box);
      window.seen = { floor: 1, outside: true };
      window.finest = building3d.solid(document.getElementById("finest3d"), document.getElementById("finestNames"), () => ({ parts: model.parts, storey: model.storey, floors: model.floors.length, size: model.size, title: "Raman Block", lines: [], chosen: "", ...window.seen }), () => {}, () => {}, { level: 0, fixed: true });
      window.finest.draw();
      window.parts = model.parts;
    }""")
    outside = settled(page, "window.finest")
    assert outside["level"] == 0 and outside["triangles"] > 60000, outside
    picture(page, "best_outside")
    assert (many := colours(page, "#finest")) > 1500, many
    for kind in ("library", "classroom", "corridor"):
        page.evaluate("(kind) => { const p = window.parts.find((q) => q.kind === kind); window.seen = { floor: p.floor, outside: false }; window.finest.draw(); window.finest.stand(p); }", kind)
        inside = settled(page, "window.finest")
        assert inside["triangles"] > 60000, (kind, inside)
        picture(page, f"best_{kind}")
        assert (many := colours(page, "#finest")) > 1000, (kind, many)
    page.evaluate("() => window.finest.dispose()")
    assert not said and not w.errors, (said[:5], w.errors)
    # The file to try it, without a server
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "try.html"
        subprocess.run([sys.executable, str(ROOT / "scripts" / "make_3d_tryout.py"), str(file)], check=True, timeout=60)
        alone = browser.new_page(viewport={"width": 1280, "height": 760})
        wrong: list[str] = []
        alone.on("pageerror", lambda e: wrong.append(str(e)))
        alone.on("console", lambda m: wrong.append(m.text) if m.type in ("error", "warning") else None)
        alone.on("request", lambda r: wrong.append(f"asked for {r.url}") if not r.url.startswith(("file:", "data:", "blob:")) else None)
        alone.goto(file.as_uri())
        expect(alone.locator("#says")).to_contain_text("The buildings are invented", timeout=60000)
        for level, least in (("0", 60000), ("3", 5000)):
            alone.select_option("#level", level)
            assert settled(alone, "view")["triangles"] > least
            assert colours(alone, "#stage") > 300
        for building in ("hostel", "hall", "campus"):
            alone.select_option("#which", building)
            settled(alone, "view")
            assert colours(alone, "#stage") > 300, building
        alone.locator("#floors button", has_text="Floor 2").click()
        settled(alone, "view")
        alone.click("#inside")
        expect(alone.locator("#says")).to_contain_text("You are in")
        settled(alone, "view")
        picture(alone, "file_to_try")
        alone.close()
        assert not wrong, wrong[:5]


def speed_without_a_graphics_chip(browser: Browser) -> None:
    """Numbers for docs/building_design.md. The processor draws everything here, which a phone leaves to its graphics chip. The last two columns slow down only what the page itself does, not the drawing."""
    print("\n    | Building | Seen | Triangles | Calls | Made ready | One picture | 4 times slower | 6 times slower |")
    for name in ("Raman Block", "Bhabha Block"):
        w = detailed(browser, name, jobs.PHONE)
        page = w.page
        cdp = page.context.new_cdp_session(page)
        for seen in ("outside", "one floor", "inside"):
            if seen == "one floor":
                page.locator("#wayFloors button").first.click()
            if seen == "inside":
                page.locator("#wayMore [data-does=inside]").click()
            stats = still(page)
            took = []
            for slower in (1, 4, 6):
                cdp.send("Emulation.setCPUThrottlingRate", {"rate": slower})
                took.append(min(page.evaluate("() => planView.views.way.detailed.measure()") for _ in range(4)))
            cdp.send("Emulation.setCPUThrottlingRate", {"rate": 1})
            print(f"    | {name} | {seen} | {stats['triangles']:,} | {stats['calls']} | {stats['built']:.0f} ms | {took[0]:.0f} ms | {took[1]:.0f} ms | {took[2]:.0f} ms |  level {stats['level']}, {stats['chip'][:60]}", flush=True)
            assert stats["built"] < 6000, stats
        w.close()


CHECKS = [a_student_looks_at_a_building_and_walks_in_it, the_same_on_a_phone, a_plan_that_is_being_drawn, where_it_cannot_be_the_simple_view_is_there, with_all_details, speed_without_a_graphics_chip]


def main() -> int:
    wanted = [c for c in CHECKS if not sys.argv[1:] or any(word in c.__name__ for word in sys.argv[1:])]
    failed = 0
    with tempfile.TemporaryDirectory() as folder:
        port = jobs._free_port()
        server = jobs._start(folder, port)
        jobs.base = f"http://localhost:{port}"
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(executable_path=os.environ.get("CHROME_PATH") or None, args=WITH_3D)
                published(browser, WORDS)
                published(browser, LARGE)
                for check in wanted:
                    began = time.time()
                    try:
                        check(browser)
                        print(f"  [PASS] {check.__name__} ({time.time() - began:.0f}s)", flush=True)
                    except Exception:
                        failed += 1
                        print(f"  [FAIL] {check.__name__}: {traceback.format_exc()[-1500:]}", flush=True)
                        for context in browser.contexts:
                            for page in context.pages:
                                print("         the page says:", page.locator("#waySays").text_content(), flush=True)
                                picture(page, f"failed_{check.__name__}")
                    for context in browser.contexts:
                        context.close()
                browser.close()
        finally:
            server.terminate()
            server.wait(timeout=15)
    print(f"Detailed 3D view: {len(wanted) - failed}/{len(wanted)} passed.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())

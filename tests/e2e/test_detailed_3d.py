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

from playwright.sync_api import Browser, Locator, Page, expect, sync_playwright

sys.path.insert(0, os.path.dirname(__file__))
import test_daily_jobs as jobs  # noqa: E402 - from this folder

# This browser has no graphics chip. These switches let its processor do the work instead, as Chrome does on old computers
ROOT = Path(__file__).resolve().parents[2]
MEASURES = "GPU stall due to ReadPixels"  # the view waits for one picture at the beginning, on purpose, to find out how long it takes; Chrome remarks on it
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
    assert stats["ratio"] >= 1, f"coarse although nobody moves: {stats}"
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


def me(page: Page, view: str = "planView.views.way.detailed") -> dict[str, Any]:
    """Where the person stands: {x, y, floor, yaw}."""
    return dict(page.evaluate(f"() => ({{ ...{view}.here() }})"))


def push_the_stick(page: Page, seconds: float) -> None:
    """The round pad with a thumb, forward."""
    box = page.locator(".play-stick").bounding_box()
    assert box and box["width"] >= 80, f"the pad for the thumb is not there or too small: {box}"
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    cdp = page.context.new_cdp_session(page)
    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y, "id": 0}]})
    for far in (10, 25, 45):
        cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x, "y": y - far, "id": 0}]})
        page.wait_for_timeout(50)
    page.wait_for_timeout(int(seconds * 1000))
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    page.wait_for_timeout(300)


def laid_out(page: Page) -> None:
    """What lies over the picture is inside it, large enough for a finger, and nothing lies on something else that can be pressed."""
    found = page.evaluate("""() => {
      const over = document.querySelector(".play");
      const stage = over.parentElement.getBoundingClientRect();
      const seen = (e) => e.checkVisibility({ visibilityProperty: true, opacityProperty: true }) && e.getBoundingClientRect().width > 0;
      const box = (e) => { const r = e.getBoundingClientRect(); return { name: (e.innerText || e.className).trim().slice(0, 30), x: r.x, y: r.y, r: r.right, b: r.bottom }; };
      const pieces = [...document.querySelectorAll(".play-where, .play-tool, .play-stick, .play-act, .play-card, .play-edit")].filter(seen).map(box);
      const wrong = [];
      for (const p of pieces) if (p.x < stage.x - 1 || p.r > stage.right + 1 || p.y < stage.y - 1 || p.b > stage.bottom + 1) wrong.push(`${p.name} is not inside: ${JSON.stringify(p)} in ${JSON.stringify(stage)}`);
      for (const [n, a] of pieces.entries()) for (const b of pieces.slice(n + 1)) if (Math.min(a.r, b.r) - Math.max(a.x, b.x) > 2 && Math.min(a.b, b.b) - Math.max(a.y, b.y) > 2) wrong.push(`${a.name} lies on ${b.name}: ${JSON.stringify([a, b])}`);
      for (const e of [...over.parentElement.querySelectorAll(".play button, .play-edit button")].filter(seen)) { const r = e.getBoundingClientRect(); if (r.height < 32 || r.width < 32) wrong.push(`${box(e).name} is only ${Math.round(r.width)} by ${Math.round(r.height)}`); }
      return { wrong, pieces: pieces.map((p) => `${p.name} ${[p.x, p.y, p.r, p.b].map(Math.round).join(" ")}`), stage: [stage.x, stage.y, stage.right, stage.bottom].map(Math.round) };
    }""")
    if found["wrong"]:
        print("         laid out:", found["stage"], found["pieces"], flush=True)
    assert not found["wrong"], found["wrong"][:6]


def go_to(page: Page, room: str) -> None:
    """With the list, as everybody can who does not want to steer."""
    page.locator(".play-tool", has_text="Go to").click()
    page.locator(".play-card input").fill(room)
    page.locator(".play-card .play-list button", has_text=room).first.click()


def somebody_walks_and_uses_things(browser: Browser) -> None:
    w = detailed(browser)
    page = w.page
    page.locator("#waySolid [data-does=large]").click()
    page.locator("#wayMore [data-does=inside]").click()
    expect(page.locator(".play-where")).to_be_visible()
    still(page)
    before = me(page)
    page.locator("#wayDetail").focus()
    page.keyboard.down("w")
    page.wait_for_function("(b) => { const h = planView.views.way.detailed.here(); return Math.hypot(h.x - b.x, h.y - b.y) > 0.6; }", arg=before, timeout=20000)
    page.keyboard.up("w")
    after = me(page)
    assert abs(after["x"] - before["x"]) + abs(after["y"] - before["y"]) > 0.5, (before, after)
    # to another floor, without steering, and the room says what the app knows about it
    code = page.evaluate("() => state.data.spaces.find((s) => s.building_name === 'Raman Block' && /2/.test(s.floor_name)).code")
    go_to(page, code)
    page.wait_for_function("() => planView.views.way.detailed.here()?.floor === 2 && !planView.views.way.detailed.live.isFollowing()", timeout=150000)
    expect(page.locator(".play-where")).to_contain_text(code)
    page.locator(".play-where").click()
    expect(page.locator(".play-card")).to_be_visible()
    expect(page.locator(".play-card")).to_contain_text(code)
    still(page)
    laid_out(page)
    picture(page, "walk_room_card")
    page.keyboard.press("Escape")
    expect(page.locator(".play-card")).to_be_hidden()
    page.locator(".play-tool", has_text="What is here").click()
    page.locator(".play-card .play-list button", has_text="Board").first.click()
    expect(page.locator(".play-card")).to_contain_text(code, timeout=60000)
    still(page)
    laid_out(page)
    picture(page, "walk_board")
    expect(page.locator(".play-tool", has_text="Change it")).to_be_hidden()  # a student changes nothing
    assert not w.errors, w.errors


def every_part(page: Page, edit: Locator) -> None:
    """One window from the list with the keyboard, a wall by pressing it, all lamps in words, and the sky from outside. Saved for everybody."""
    looks = "() => planView.views.way.editor.draft.looks"
    edit.get_by_role("button", name="Back").click()
    edit.get_by_role("button", name="Every part of this room").click()
    laid_out(page)
    picture(page, "parts_list")
    edit.get_by_role("button", name=re.compile("^Lamp")).first.click()
    expect(edit.locator(".edit-title")).to_contain_text("Lamp")
    edit.get_by_role("button", name="Size: more").focus()
    page.keyboard.press("Enter")
    page.keyboard.press("Enter")
    made = page.evaluate(looks)
    assert made and made[-1]["what"] == "lamp" and made[-1]["set"]["size"] > 1.05, made  # the same button had the focus still
    edit.locator("input[type=color]").first.evaluate("(e) => { e.value = '#ffb347'; e.dispatchEvent(new Event('change', { bubbles: true })); }")
    still(page)
    laid_out(page)
    picture(page, "parts_lamp")
    box = page.locator("#wayDetail").bounding_box()
    assert box
    page.mouse.click(box["x"] + box["width"] * 0.8, box["y"] + box["height"] * 0.45)
    expect(edit.locator(".edit-title")).to_be_visible()
    assert page.evaluate("() => planView.views.way.editor.parts.now?.id"), "a press in the picture chooses nothing"
    laid_out(page)
    picture(page, "parts_pressed")
    edit.get_by_role("button", name="All parts").click()
    edit.get_by_role("button", name="Back").click()
    edit.locator("textarea").fill("make all windows on floor 1 wider and make it evening")
    edit.get_by_role("button", name="Do it for me").click()
    expect(edit).to_contain_text("width", timeout=60000)
    page.locator("#wayMore [data-does=inside]").evaluate("(e) => e.click()")  # out of the building, with the editor open
    expect(edit.get_by_role("button", name="Every part you see from outside")).to_be_visible(timeout=20000)
    still(page)
    laid_out(page)
    picture(page, "parts_outside")
    edit.get_by_role("button", name="Every part you see from outside").click()
    edit.get_by_role("button", name=re.compile("^Lamp post")).first.click()
    before = page.evaluate(looks)
    edit.get_by_role("button", name="Take it away").click()
    edit.get_by_role("button", name="Bring it back").dblclick()  # the second press must not move the slider that is there now
    page.wait_for_timeout(300)
    assert page.evaluate(looks) == before, page.evaluate(looks)
    edit.get_by_role("button", name="Size: more").dblclick()  # but + goes on answering as fast as somebody presses
    made = page.evaluate(looks)
    assert made[-1]["set"]["size"] > 1.05, made
    edit.get_by_role("button", name="Undo").dblclick()
    assert page.evaluate(looks) == before, page.evaluate(looks)
    edit.get_by_role("button", name="All parts").click()
    page.mouse.click(box["x"] + box["width"] * 0.75, box["y"] + box["height"] * 0.5)
    expect(edit.locator(".edit-title")).to_be_visible()
    made = page.evaluate(looks)
    assert {"sky", "window", "lamp"} <= {one["what"] for one in made}, made
    edit.get_by_role("button", name="Save for everybody").click()
    expect(edit).to_contain_text("aved", timeout=20000)
    page.locator("#wayMore [data-does=inside]").evaluate("(e) => e.click()")


def an_institution_makes_a_building_its_own(browser: Browser) -> None:
    """The admin says what they would like, sends a video, writes a rule by pressing, and saves. A student sees it, and finds the building by its tag."""
    a = jobs.Window(browser, "institution-owner")
    a.page.evaluate(WANTS_IT)
    page = a.open("tab-wayfinding")
    page.locator("#wayfindingBuildingStrip button", has_text="Raman Block").click()
    page.click('#buildingPlan [data-view="3d"]')
    expect(page.locator("#wayDetail")).to_be_visible(timeout=60000)
    page.locator("#wayMore [data-does=inside]").click()
    page.locator(".play-tool", has_text="Change it").click()
    edit = page.locator(".play-edit")
    edit.get_by_role("button", name="Pictures, videos and sounds").click()
    edit.locator("input[type=file]").set_input_files(str(ROOT / "scripts" / "tryout_3d" / "welcome.mp4"))
    expect(edit).to_contain_text("welcome is here", timeout=60000)
    edit.get_by_role("button", name="Back").click()
    edit.locator("textarea").fill('play the welcome video in the hall, put two sofas in the library and when somebody enters the library show "Please speak quietly"')
    edit.get_by_role("button", name="Do it for me").click()
    expect(edit).to_contain_text("only a draft", timeout=60000)
    still(page)
    laid_out(page)
    picture(page, "own_draft")
    edit.get_by_role("button", name="Welcome, doors, outside, name and tags").click()
    edit.locator("textarea").first.fill("Good to see you. The library is on this floor.")
    edit.locator("textarea").first.press("Tab")
    edit.get_by_role("button", name="Save for everybody").click()
    expect(edit).to_contain_text("aved", timeout=20000)
    laid_out(page)
    picture(page, "own_editor")
    every_part(page, edit)
    edit.locator(".play-close").first.click()
    page.locator("#waySolid [data-does=large]").click()
    # said to the assistant: it offers to try it, and the draft opens in 3D. Closed without saving, nothing of it is left
    page.evaluate("() => { window.askedIn3d = actions.tryInside({ building: state.data.buildings.find((b) => b.name === 'Raman Block').building_id, text: 'put three plants in the hall' }); }")
    expect(edit).to_contain_text("only a draft", timeout=60000)
    page.evaluate("() => window.askedIn3d")
    edit.get_by_role("button", name="Undo").click()
    edit.locator(".play-close").first.click()
    assert not a.errors, a.errors
    w = detailed(browser, size=jobs.PHONE)
    page = w.page
    page.locator("#waySolid [data-does=large]").click()
    page.locator("#wayMore [data-does=inside]").click()
    expect(page.locator(".play-card")).to_contain_text("Good to see you", timeout=20000)
    still(page)
    laid_out(page)
    picture(page, "own_phone_welcome")
    page.locator(".play-card .play-close").click()
    assert page.evaluate("() => planView.views.way.detailed.plan().looks.list.length") > 2, "what the admin has changed is not there for a student"
    push_the_stick(page, 1.0)
    page.locator(".play-tool", has_text="What is here").click()
    page.locator(".play-card .play-list button", has_text=re.compile("welcome", re.IGNORECASE)).first.click()
    page.wait_for_function("() => !planView.views.way.detailed.live.isFollowing()", timeout=60000)
    page.wait_for_timeout(2500)
    still(page)
    laid_out(page)
    picture(page, "own_phone_video")
    page.keyboard.press("Escape")
    go_to(page, "ibrary")
    expect(page.locator(".play-card")).to_contain_text("speak quietly", timeout=150000)
    page.wait_for_timeout(1000)
    laid_out(page)
    picture(page, "own_phone_library")
    assert page.evaluate("() => document.documentElement.scrollWidth - innerWidth") <= 1, "wider than the phone"
    assert not w.errors, w.errors


A_BRANCH = """async ({ words, name }) => {
  const at = `/api/v1/branches/${here()}`;
  await send("PATCH", `${at}/${here()}`, { name: "Ahmedabad", country: "IN", city: "Ahmedabad", timezone: "Asia/Kolkata" });
  const festival = () => {
    const day = campusParts().date;  // Ahmedabad and London can be on different dates.
    return send("POST", `/api/v1/animations/${here()}/runs`, { scene: "kites", words: "Happy Uttarayan", strip: true, doors: true, opening: true, first_day: day, last_day: day });
  };
  await festival();
  const { tenant_id: branch } = await send("POST", at, { name, country: "GB", city: "London" });
  await openBranch(branch, name);
  await festival();
  const plan = await send("POST", `/api/v1/building-plans/${here()}`, { text: words });
  const { building_id: building } = await send("POST", `/api/v1/building-plans/${here()}/${plan.plan_id}/publish`, { version: plan.version });
  const c = Object.assign(document.createElement("canvas"), { width: 320, height: 200 });
  const g = c.getContext("2d");
  g.fillStyle = "#2563eb"; g.fillRect(0, 0, 320, 200); g.fillStyle = "#fbbf24"; g.fillRect(40, 60, 240, 80);
  const { file_id: file } = await send("POST", `/api/v1/interiors/${here()}/files`, { name: "River.png", file_base64: c.toDataURL("image/png").split(",")[1] });
  const part = plan.layout.parts.find((p) => p.kind === "library").id;
  await send("PUT", `/api/v1/interiors/${here()}/buildings/${building}`, { version: 0, content: { items: [{ id: "a", kind: "picture", part, file, name: "River" }, { id: "b", kind: "text", part, title: "By the river" }] } });
  return { branch, file };
}"""


def hidden_or_covered(page: Page, where: str) -> list[str]:
    """The buttons and texts of one place that somebody cannot see completely, or that lie under something else."""
    return list(page.evaluate("""(where) => [...document.querySelectorAll(where)].filter((e) => e.getClientRects().length).flatMap((e) => {
      const r = e.getBoundingClientRect();
      const bad = [[r.left + 3, r.top + 3], [r.right - 3, r.top + 3], [r.left + 3, r.bottom - 3], [r.right - 3, r.bottom - 3]].filter(([x, y]) => { const on = document.elementFromPoint(x, y); return !on || !(e.contains(on) || on.contains(e)); });
      return bad.length ? [`${e.textContent.slice(0, 40)}: ${bad.length} of 4 corners`] : [];
    })""", where))


def somebody_makes_it_their_own_on_a_phone(browser: Browser) -> None:
    """What counts for one part stays when many are changed, "Saved" is only there while it is true, and the question at the end can be read and answered."""
    a = jobs.Window(browser, "institution-owner", jobs.PHONE)
    a.page.evaluate(WANTS_IT)
    page = a.open("tab-wayfinding")
    page.locator("#wayfindingBuildingStrip button", has_text="Raman Block").click()
    page.click('#buildingPlan [data-view="3d"]')
    expect(page.locator("#wayDetail")).to_be_visible(timeout=60000)
    page.locator("#wayMore [data-does=inside]").click()
    go_to(page, "Library")
    expect(page.locator(".play-says")).to_contain_text("You are at", timeout=150000)
    page.locator("#wayMore [data-does=inside]").evaluate("(e) => e.click()")  # out, and in again by the entrance
    page.locator("#wayMore [data-does=inside]").evaluate("(e) => e.click()")
    expect(page.locator(".play-where")).not_to_contain_text("Library")
    expect(page.locator(".play-says")).not_to_contain_text("You are at")  # nor does a screen reader hear the room from before
    page.locator(".play-tool", has_text="Change it").click()
    edit = page.locator(".play-edit")
    edit.get_by_role("button", name="Every part of this room").click()
    edit.get_by_role("button", name=re.compile("^Lamp")).first.click()
    scope, kind = edit.locator(".edit-scope"), edit.locator("label", has=page.locator("span", has_text=re.compile("^Kind$"))).locator("select")
    options = kind.locator("option").evaluate_all("(all) => all.map((o) => o.value).filter(Boolean)")
    one = str(scope.locator("option").first.get_attribute("value"))
    scope.select_option(one)
    kind.select_option(options[0])
    scope.select_option("building")
    assert kind.input_value() == "", "one lamp speaks for all"
    kind.select_option(options[1])
    expect(edit).to_contain_text("They keep them")
    scope.select_option(one)
    assert kind.input_value() == options[0], "the lamp has lost what was chosen for it alone"
    scope.select_option("building")
    edit.get_by_role("button", name="Make them all the same").click()
    expect(edit).not_to_contain_text("They keep them")
    scope.select_option(one)
    assert kind.input_value() == options[1]
    edit.get_by_role("button", name="Save for everybody").click()
    expect(edit.locator(".edit-says")).to_contain_text("Saved", timeout=20000)
    kind.select_option(options[0])
    expect(edit.locator(".edit-says")).not_to_contain_text("Saved")
    edit.locator(".play-close").first.click()
    expect(edit).to_contain_text("nobody else can see yet")
    for size in ("large", "as it stands in the page"):
        edit.scroll_into_view_if_needed()
        edit.evaluate("(e) => e.scrollIntoView({ block: 'end' })")
        still(page)
        picture(page, f"own_phone_question_{size[:5].strip()}")
        room = page.evaluate("() => document.querySelector('.edit-body').clientHeight")
        assert room > 200, (size, room)  # enough to change something
        assert not (bad := hidden_or_covered(page, ".edit-body p, .edit-body button")), (size, bad)
        if size == "large":
            page.locator("#waySolid [data-does=large]").evaluate("(e) => e.click()")
    edit.get_by_role("button", name="Go on changing").click()
    expect(edit.get_by_role("button", name="Undo")).to_be_visible()
    edit.locator(".play-close").first.click()
    edit.get_by_role("button", name="Throw them away").click()
    expect(edit).to_have_count(0)
    assert not a.errors, a.errors


def a_building_of_a_branch_abroad_on_a_festival(browser: Browser) -> None:
    """A branch in London has its own picture in its own building. A guest from the main branch, on a phone and on a day with an animation, walks there and changes nothing."""
    a = jobs.Window(browser, "institution-owner")
    made = a.page.evaluate(A_BRANCH, {"words": "Two-floor block called River Wing with 3 classrooms on each floor, a library for 40, a staircase, 1 entrance", "name": "London"})
    assert not a.errors, a.errors
    a.close()
    w = jobs.Window(browser, "student", jobs.PHONE)
    page = w.page
    expect(page.locator("#festiveOpening")).to_be_visible(timeout=15000)
    page.keyboard.press("Escape")
    expect(page.locator("#festiveOpening")).to_have_count(0)
    page.evaluate(WANTS_IT)
    page.evaluate("(id) => openBranch(id, 'London')", made["branch"])
    expect(page.locator("#branchButton")).to_contain_text("London")
    w.open("tab-wayfinding")
    page.locator("#wayfindingBuildingStrip button", has_text="River Wing").click()
    page.click('#buildingPlan [data-view="3d"]')
    expect(page.locator("#wayDetail")).to_be_visible(timeout=60000)
    expect(page.locator("#festive")).to_be_visible()
    expect(page.locator("#festive")).to_contain_text("Uttarayan")
    page.locator("#waySolid [data-does=large]").click()
    page.locator("#wayMore [data-does=inside]").click()
    expect(page.locator(".play-tool", has_text="What is here")).to_be_visible(timeout=20000)
    expect(page.locator(".play-tool", has_text="Change it")).to_be_hidden()
    on_top = "() => { const r = document.getElementById('wayDetail').getBoundingClientRect(); return !document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)?.closest('.festive, .festive-behind'); }"
    assert page.evaluate(on_top), "the animation lies over the building"
    page.locator(".play-tool", has_text="What is here").click()
    expect(page.locator(".play-card")).to_contain_text("Way out")
    expect(page.locator(".play-card")).not_to_contain_text("River")  # the list is about the room in which somebody stands, and the picture hangs in the library
    page.keyboard.press("Escape")
    go_to(page, "ibrary")
    page.wait_for_function("() => { const l = planView.views.way.detailed.live; return l.roomNow()?.kind === 'library' && !l.isFollowing(); }", timeout=150000)
    page.locator(".play-tool", has_text="What is here").click()
    page.locator(".play-card .play-list button", has_text="River").first.click()
    page.wait_for_function("() => !planView.views.way.detailed.live.isFollowing()", timeout=60000)
    still(page)
    laid_out(page)
    picture(page, "branch_guest")
    assert any(f"/interiors/{made['branch']}/files/{made['file']}" in u for u in w.asked), "the picture of the branch was not fetched"
    page.keyboard.press("Escape")
    page.locator("#waySolid [data-does=large]").click()
    expect(page.locator("#festive")).to_be_visible()
    page.evaluate("(id) => openBranch(id, 'Ahmedabad')", page.evaluate("() => state.authUser.tenant_id"))
    w.open("tab-wayfinding")
    expect(page.locator("#wayfindingBuildingStrip button", has_text="Raman Block")).to_be_visible()
    expect(page.locator("#wayfindingBuildingStrip button", has_text="River Wing")).to_have_count(0)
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
    page.wait_for_function("() => typeof buildingSurfaces !== 'object' || !buildingSurfaces.working()", polling=500, timeout=180000)  # its surfaces become finer
    page.wait_for_timeout(1500)
    return dict(page.evaluate(f"() => {{ {view}.paint(); return {{ ...{view}.stats }}; }}"))


def with_all_details(browser: Browser) -> None:
    """A computer without a graphics chip is given the fast level by the view itself, so here the best one is asked for: on the page of the app, with its rules
    for scripts, and in the file that everybody can open with a double click (scripts/make_3d_tryout.py)."""
    w = detailed(browser)
    page = w.page
    said: list[str] = []
    page.on("console", lambda m: said.append(m.text) if m.type in ("error", "warning") and MEASURES not in m.text else None)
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
    for kind in ("library", "classroom", "corridor"):  # from one room into the next without going out
        page.evaluate("(kind) => { const p = window.parts.find((q) => q.kind === kind); window.seen = { floor: p.floor, outside: false }; window.finest.draw(); window.finest.stand(p); }", kind)
        inside = settled(page, "window.finest")
        assert inside["triangles"] > 60000, (kind, inside)
        picture(page, f"best_{kind}")
        assert (many := colours(page, "#finest")) > 1000, (kind, many)
    page.evaluate("() => window.finest.dispose()")
    assert not said and not w.errors, (said[:5], w.errors)


def the_file_to_try(browser: Browser) -> None:
    """The one that everybody can open without a server, on a phone and on a laptop (scripts/make_3d_tryout.py)."""
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "try.html"
        subprocess.run([sys.executable, str(ROOT / "scripts" / "make_3d_tryout.py"), str(file)], check=True, timeout=60)
        assert file.stat().st_size < 2_000_000, "too heavy for a phone"
        for size, touch in ((jobs.PHONE, True), ({"width": 1280, "height": 760}, False)):
            context = browser.new_context(viewport=size, has_touch=touch, is_mobile=touch)
            alone = context.new_page()
            wrong: list[str] = []
            alone.on("pageerror", lambda e, wrong=wrong: wrong.append(str(e)))
            alone.on("console", lambda m, wrong=wrong: wrong.append(m.text) if m.type in ("error", "warning") and MEASURES not in m.text else None)
            alone.on("request", lambda r, wrong=wrong: wrong.append(f"asked for {r.url}") if not r.url.startswith(("file:", "data:", "blob:")) else None)
            alone.goto(file.as_uri())
            expect(alone.locator("#inside")).to_be_visible(timeout=60000)
            try:
                try_the_file(alone, "phone" if touch else "laptop")
            except Exception:
                print("         the view:", alone.evaluate("() => JSON.stringify([view.here(), view.stats, view.live.isFollowing()])"), flush=True)
                print("         the file says:", wrong[:5], alone.evaluate("() => document.body.innerText.slice(0, 1500)").replace("\n", " / "), flush=True)
                picture(alone, "failed_file")
                raise
            context.close()
            assert not wrong, wrong[:5]


def try_the_file(page: Page, on: str) -> None:
    page.wait_for_function("() => typeof view === 'object' && view", timeout=60000)
    settled(page, "view")
    assert colours(page, "#stage") > 300
    assert page.evaluate("() => document.documentElement.scrollWidth - innerWidth") <= 1, "wider than the screen"
    picture(page, f"file_{on}_outside")
    page.click("#inside")
    expect(page.locator(".play-card")).to_contain_text("invented", timeout=20000)
    settled(page, "view")
    laid_out(page)
    picture(page, f"file_{on}_welcome")
    page.locator(".play-card .play-close").click()
    before = me(page, "view")
    if on == "phone":
        push_the_stick(page, 1.2)
    else:
        page.locator("#a").focus()
        page.keyboard.down("ArrowUp")
        page.wait_for_timeout(1200)
        page.keyboard.up("ArrowUp")
    after = me(page, "view")
    assert abs(after["x"] - before["x"]) + abs(after["y"] - before["y"]) > 0.4, (before, after)
    settled(page, "view")
    laid_out(page)
    picture(page, f"file_{on}_walked")
    page.locator(".play-tool", has_text="What is here").click()
    page.locator(".play-card .play-list button", has_text="Welcome").first.click()
    page.wait_for_function("() => !view.live.isFollowing()", timeout=60000)
    page.wait_for_timeout(2500)
    laid_out(page)
    picture(page, f"file_{on}_video")
    page.keyboard.press("Escape")
    go_to(page, "Canteen")
    for _ in range(60):
        page.wait_for_timeout(2000)
        now = page.evaluate("() => ({ kind: view.live.roomNow()?.kind, goes: view.live.isFollowing(), here: view.here() })")
        if now["kind"] == "canteen" and not now["goes"]:
            break
    assert now["kind"] == "canteen", now
    settled(page, "view")
    laid_out(page)
    picture(page, f"file_{on}_canteen")
    page.locator(".play-tool", has_text="What is here").click()
    page.locator(".play-card .play-list button", has_text="ounter").first.click()
    expect(page.locator(".play-card")).to_contain_text("What would you like?", timeout=60000)
    laid_out(page)
    picture(page, f"file_{on}_counter")
    page.locator(".play-card .play-close").click()
    page.locator(".play-tool", has_text="Change it").click()
    edit = page.locator(".play-edit")
    edit.get_by_role("button", name="Every part of this room").click()
    laid_out(page)
    picture(page, f"file_{on}_parts")
    edit.get_by_role("button", name=re.compile("^Window")).first.click()
    edit.get_by_role("button", name="Width: more").click()
    settled(page, "view")
    laid_out(page)
    picture(page, f"file_{on}_window")
    edit.get_by_role("button", name="All parts").click()
    edit.get_by_role("button", name="Back").click()
    edit.get_by_role("button", name=re.compile("Add something in")).click()
    laid_out(page)
    picture(page, f"file_{on}_editor")
    edit.get_by_role("button", name="Plant", exact=True).click()
    edit.get_by_role("button", name="Save for everybody").click()
    expect(edit).to_contain_text("aved")
    settled(page, "view")
    laid_out(page)
    picture(page, f"file_{on}_saved")
    edit.locator(".play-close").first.click()
    page.click("#inside")
    for building in ("hostel", "hall", "campus") if on == "laptop" else ("hostel",):
        page.select_option("#which", building)
        settled(page, "view")
        assert colours(page, "#stage") > 300, building
    for level, least in (("0", 60000), ("4", 5000)) if on == "laptop" else ():
        page.select_option("#level", level)
        assert settled(page, "view")["triangles"] > least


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


CHECKS = [a_student_looks_at_a_building_and_walks_in_it, the_same_on_a_phone, somebody_walks_and_uses_things, an_institution_makes_a_building_its_own, somebody_makes_it_their_own_on_a_phone, a_building_of_a_branch_abroad_on_a_festival, a_plan_that_is_being_drawn, where_it_cannot_be_the_simple_view_is_there, with_all_details, the_file_to_try, speed_without_a_graphics_chip]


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
                                print("         the page says:", page.evaluate("() => ['waySays', 'says'].map((i) => document.getElementById(i)?.textContent || '').join(' ') + [...document.querySelectorAll('.play-card:not([hidden]), .play-edit, .play-says')].map((e) => ' | ' + e.innerText).join('').slice(0, 900)"), flush=True)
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

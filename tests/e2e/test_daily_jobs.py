#!/usr/bin/env python3
"""
The daily jobs of each role, in a real browser, against the test institution with login switched on.

    python tests/e2e/test_daily_jobs.py            all checks
    python tests/e2e/test_daily_jobs.py booking    only the checks with this in their name

Each check gets a browser window of its own. The institution is made once, in a temporary folder.
"""

from __future__ import annotations

import base64
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.request
from datetime import date, timedelta
from pathlib import Path

from playwright.sync_api import Browser, Page, expect, sync_playwright

ROOT = Path(__file__).resolve().parent.parent.parent
LAPTOP, PHONE = {"width": 1360, "height": 900}, {"width": 390, "height": 844}
ROLES = ("student", "teacher", "manager", "institution-owner", "platform-owner")
base = ""


class Window:
    """One person at one screen. Collects everything that goes wrong on the way."""

    def __init__(self, browser: Browser, who: str = "", size: dict | None = None, path: str = "/") -> None:
        size = size or LAPTOP
        phone = size["width"] < 600
        self.context = browser.new_context(viewport=size, has_touch=phone, is_mobile=phone, accept_downloads=True)
        self.page = self.context.new_page()
        self.errors: list[str] = []
        self.asked: list[str] = []
        self.page.on("pageerror", lambda e: self.errors.append(f"script: {e}"))
        self.page.on("response", lambda r: self.errors.append(f"{r.status} {r.request.method} {r.url}") if r.status >= 400 else None)
        self.page.on("request", lambda r: self.asked.append(r.url.replace(base, "")))
        if who:
            self.page.goto(f"{base}/test-login/{who}")
            if path != "/":
                self.page.goto(base + path)
            expect(self.page.locator("#phaseTabs .tab.active")).to_be_attached(timeout=10000)
            if who not in ("platform-owner", "master-admin"):
                expect(self.page.locator("#roomMap .room").first).to_be_attached(timeout=10000)

    def open(self, section: str) -> Page:
        if self.page.locator("#btnMenu").is_visible():
            self.page.click("#btnMenu")
        self.page.click(f'#phaseTabs [data-tab="{section}"]')
        expect(self.page.locator(f"#{section}")).to_be_visible()
        return self.page

    def sections(self) -> list[str]:
        return [t.get_attribute("data-tab") for t in self.page.locator("#phaseTabs .tab:not(.hidden)").all()]

    def room(self, live_state: str) -> str:
        """The code of a room in this state."""
        return self.page.locator(f"#roomMap .room.{live_state} strong").first.inner_text()

    def close(self) -> None:
        self.context.close()


def panel(page: Page):
    return page.locator("#roomInspector")


# ---- signing in and out ---------------------------------------------------------------
def signed_out_shows_and_asks_nothing(browser: Browser) -> None:
    w = Window(browser)
    w.page.goto(base)
    expect(w.page.get_by_role("link", name="Sign in with Google")).to_be_visible()
    w.page.wait_for_timeout(1500)
    api = [u for u in w.asked if u.startswith("/api/")]
    assert api == ["/api/auth/me"], f"asked for more than who is signed in: {api}"
    text = w.page.locator("body").inner_text()
    for word in ("Horizon", "Apex", "Admin"):
        assert word not in text, f"a signed-out visitor sees {word!r}"
    assert not w.errors, w.errors


def every_role_loads_only_its_own_institution(browser: Browser) -> None:
    for who in ROLES:
        w = Window(browser, who)
        for section in w.sections():
            w.open(section)
            w.page.wait_for_timeout(500)
        assert not w.errors, f"{who}: {w.errors}"
        if who != "platform-owner":
            foreign = [u for u in w.asked if "horizon-univ" in u or "apex-coaching" in u]
            assert not foreign, f"{who} asked for another institution: {foreign}"
        w.close()


def slow_sign_in_still_gives_the_right_page(browser: Browser) -> None:
    w = Window(browser)
    w.page.route("**/api/auth/me", lambda route: (time.sleep(1.3), route.continue_()))
    w.page.goto(f"{base}/test-login/institution-owner")
    expect(w.page.locator("#sseLiveBadge")).to_have_text("Live", timeout=10000)
    w.open("tab-devops")
    expect(w.page.locator("#verticalActiveBadge")).to_contain_text("Academic")
    assert not [u for u in w.asked if "horizon" in u], "asked for the demo institution"
    assert not w.errors, w.errors


def each_role_sees_what_it_can_use(browser: Browser) -> None:
    everybody = {"tab-command", "tab-qr", "tab-scheduler", "tab-year", "tab-exams", "tab-wayfinding", "tab-assets", "tab-ai", "tab-spatial-stage5", "tab-org-vault"}
    want = {
        "student": everybody,
        "teacher": everybody | {"tab-vertical-ops"},
        "manager": everybody | {"tab-tasks", "tab-foresight", "tab-allocation", "tab-agent", "tab-vertical-ops", "tab-telemetry", "tab-devops"},
        "institution-owner": everybody | {"tab-tasks", "tab-foresight", "tab-allocation", "tab-agent", "tab-vertical-ops", "tab-telemetry", "tab-devops", "tab-governance", "tab-attendance", "tab-building-plans", "tab-architect"},
        "platform-owner": {"tab-governance", "tab-devops"},
    }
    for who, sections in want.items():
        w = Window(browser, who)
        assert set(w.sections()) == sections, f"{who} sees {w.sections()}"
        w.close()
    w = Window(browser, "student")
    w.open("tab-scheduler").click('[data-view="book"]')
    expect(w.page.get_by_role("button", name="Show free rooms")).to_be_visible()
    expect(w.page.get_by_role("button", name="Book the room")).to_be_hidden()
    w = Window(browser, "manager")
    w.open("tab-scheduler").click('[data-view="book"]')
    expect(w.page.get_by_role("button", name="Book the room")).to_be_visible()


def signing_out_leaves_nothing(browser: Browser) -> None:
    w = Window(browser, "manager")
    w.page.click("#btnSignOut")
    expect(w.page.get_by_role("link", name="Sign in with Google")).to_be_visible(timeout=10000)
    text = w.page.locator("body").inner_text()
    for word in ("A101", "Vikram", "Test Campus"):
        assert word not in text, f"{word!r} is still on the screen"
    w.page.wait_for_timeout(1500)
    assert not [u for u in w.asked[-20:] if "/stream/" in u and w.asked.index(u) > w.asked.index("/api/auth/logout")], "live updates after signing out"


# ---- the screen itself --------------------------------------------------------------------
TOO_WIDE = """() => {
  const wide = document.documentElement.clientWidth, found = [];
  for (const el of document.querySelectorAll('body *')) {
    const box = el.getBoundingClientRect();
    if (!box.width || box.right <= wide + 1 || el.closest('.side') || el.closest('.skip-link')) continue;
    let p = el.parentElement;  // inside something that scrolls by itself, such as a table, is fine
    while (p && p !== document.body && getComputedStyle(p).overflowX === 'visible') p = p.parentElement;
    if (!p || p === document.body) found.push(`${el.tagName}#${el.id}.${el.className} ${Math.round(box.right)}`);
  }
  const over = () => document.documentElement.scrollWidth - wide;
  const page = over();
  if (page > 0 && !found.length) {  // text or something placed freely: go down to the innermost thing without which the page fits
    let el = document.body;
    for (let next = el; next;) {
      el = next;
      next = [...el.children].find((child) => {
        const was = child.style.getPropertyValue('display');
        child.style.setProperty('display', 'none', 'important');
        const fits = over() < page;
        child.style.setProperty('display', was);
        return fits;
      });
    }
    found.push(`without it the page fits: ${el.outerHTML.slice(0, 300)} | ${JSON.stringify(el.getBoundingClientRect())} | in ${el.parentElement?.outerHTML.slice(0, 200)}`);
  }
  return { page, found: found.slice(0, 5) };
}"""
TOO_LOW = """() => [...document.querySelectorAll('main button, main select, main a.btn, main input, .topbar button')]
  .filter((el) => el.offsetParent && !['checkbox', 'radio', 'range'].includes(el.type) && !el.classList.contains('link') && el.getBoundingClientRect().height < 39.5)
  .map((el) => `${el.tagName} ${el.id} ${el.textContent.trim().slice(0, 30)} ${el.getBoundingClientRect().height}`).slice(0, 5)"""
NO_LABEL = """() => [...document.querySelectorAll('input, select, textarea')]
  .filter((el) => el.type !== 'hidden' && !el.labels?.length && !el.getAttribute('aria-label') && !el.closest('.hidden'))
  .map((el) => el.id || el.name || el.outerHTML.slice(0, 80))"""


def nothing_is_too_wide_on_a_phone(browser: Browser) -> None:
    for who in ROLES:
        w = Window(browser, who, PHONE)
        for section in w.sections():
            w.open(section)
            w.page.evaluate("() => document.querySelectorAll('details').forEach((d) => { d.open = true; })")
            w.page.wait_for_timeout(600)
            wide = w.page.evaluate(TOO_WIDE)
            assert wide["page"] <= 0 and not wide["found"], f"{who}, {section}: {wide}"
            low = w.page.evaluate(TOO_LOW)
            assert not low, f"{who}, {section}: too low to press with a finger: {low}"
            bare = w.page.evaluate(NO_LABEL)
            assert not bare, f"{who}, {section}: fields without a label: {bare}"
        w.close()


def first_room_is_on_the_first_phone_screen(browser: Browser) -> None:
    w = Window(browser, "student", PHONE)
    box = w.page.locator("#roomMap .room").first.bounding_box()
    assert box and box["y"] + box["height"] < PHONE["height"], f"the first room is {box}"


def the_counters_add_up(browser: Browser) -> None:
    w = Window(browser, "teacher")
    counts = [int(n) for n in w.page.locator("#kpiRow .val").all_inner_texts()]
    rooms = w.page.locator("#roomMap .room").count()
    assert len(counts) == 5 and sum(counts) == rooms, f"{counts} for {rooms} rooms"
    booked = w.page.locator("#roomMap .room.BOOKED").first
    assert "until" in booked.inner_text(), "a booked room says what is on and until when"
    w.page.locator("#kpiRow .kpi.AVAILABLE").click()
    assert w.page.locator("#roomMap .room").count() == counts[0], "the counter shows only its rooms"


def works_with_the_keyboard(browser: Browser) -> None:
    w = Window(browser, "student", PHONE)
    page = w.page
    room = page.locator("#roomMap .room").nth(2)
    code = room.locator("strong").inner_text()
    room.focus()
    page.keyboard.press("Enter")
    expect(page.locator("#roomPanel")).to_be_visible()
    expect(panel(page)).to_contain_text(code)
    page.keyboard.press("Escape")
    expect(page.locator("#roomPanel")).to_be_hidden()
    assert page.evaluate("() => document.activeElement.textContent").strip().startswith(code), "the focus is back on the room"
    page.evaluate("() => refreshOmniSpaceState()")
    page.wait_for_timeout(1200)
    assert page.evaluate("() => document.activeElement.textContent").strip().startswith(code), "an update does not take the focus away"


# ---- rooms ---------------------------------------------------------------------------------
def teacher_uses_and_frees_a_room(browser: Browser) -> None:
    w = Window(browser, "teacher")
    code = w.room("AVAILABLE")
    w.page.fill("#roomSearch", code)
    w.page.locator("#roomMap .room").first.click()
    before = len(w.asked)
    panel(w.page).get_by_role("button", name=re.compile("^(Use this room now|Check in)")).click()
    expect(w.page.locator("#toast")).to_contain_text("checked in")
    expect(panel(w.page)).to_contain_text("In use")
    w.page.wait_for_timeout(1500)
    asked = [u for u in w.asked[before:] if u.startswith("/api/")]
    assert len(asked) <= 5, f"one check-in asks {len(asked)} times: {asked}"
    panel(w.page).get_by_role("button", name="Finished: free the room").click()
    if w.page.locator("dialog.window").count():
        w.page.get_by_role("button", name="Free the room", exact=True).click()
    expect(panel(w.page).locator(".badge").first).to_have_text("Free")
    assert not w.errors, w.errors


def a_room_in_use_is_asked_for(browser: Browser) -> None:
    teacher, colleague, manager = Window(browser, "teacher", PHONE), Window(browser, "teacher-2"), Window(browser, "manager")
    code = teacher.page.evaluate("""() => {  // the one that stays free for the longest time
      const until = (s) => (s.next ? new Date(s.next.start_time) : Infinity);
      return state.data.spaces.filter((s) => s.live_state === "AVAILABLE" && s.type !== "wet_lab").sort((a, b) => until(b) - until(a))[0].code; }""")
    teacher.page.fill("#roomSearch", code)
    teacher.page.locator("#roomMap .room").first.click()
    panel(teacher.page).get_by_role("button", name="Use this room now").click()
    expect(teacher.page.locator("#toast")).to_contain_text("checked in")

    def try_to_book(w: Window, name: str) -> None:
        page = w.open("tab-scheduler")
        page.click('[data-view="book"]')
        start, end, today = page.evaluate("() => { const at = (m) => campusParts(new Date(Date.now() + m * 60000)); return [at(2).time, at(32).time, at(2).date]; }")
        form = page.locator("#bookingForm")
        form.locator('[name="date"]').fill(today)
        form.locator('[name="start"]').fill(start)
        form.locator('[name="end"]').fill(end)
        form.locator('[name="people"]').fill("5")
        form.locator('[name="title"]').fill(name)
        form.locator('[name="room"]').select_option(page.evaluate("(code) => state.data.spaces.find((s) => s.code === code).space_id", code))
        form.locator('button[type="submit"]').click()

    # Another teacher is refused, sees free rooms, and the one inside is told at once, on their phone, without a name.
    try_to_book(colleague, "Tutorial")
    out = colleague.page.locator("#bookingResult")
    expect(out).to_contain_text(f"Somebody else is using {code} now. We told them that you would like it.")
    expect(out.locator('[data-act="bookThis"]').first).to_be_visible()
    told = teacher.page.locator("#roomInspector .notice")  # the room's window is still open on the phone
    expect(told).to_contain_text(f"A colleague would like {code}")
    assert teacher.page.evaluate("() => document.documentElement.scrollWidth <= innerWidth")
    told.get_by_role("button", name="I still need it").click()
    expect(told).to_have_count(0)
    teacher.page.locator("#roomPanel").get_by_role("button", name="Close").click()
    told = teacher.page.locator("#roomWishes")
    expect(told).to_be_hidden()
    # The facility manager is asked, and can say no or yes.
    try_to_book(manager, "Inspection")
    question = manager.page.locator("dialog.window")
    expect(question).to_contain_text(f"Somebody is in {code} now, without a booking.")
    question.get_by_role("button", name="Keep it as it is").click()
    expect(manager.page.locator("#bookingResult")).to_contain_text("Nothing was booked.")
    try_to_book(manager, "Inspection")
    question.get_by_role("button", name="Book it anyway").click()
    expect(manager.page.locator("#bookingResult h3")).to_contain_text(f"Booked: Inspection, {code}")
    expect(told).to_contain_text(f"{code} is booked now")
    manager.page.get_by_role("button", name="Cancel this booking").click()
    manager.page.locator("dialog.window").get_by_role("button", name="Cancel the booking").click()
    for w in (teacher, colleague, manager):
        w.errors = [e for e in w.errors if not (e.startswith("409") and e.endswith("/scheduler/book"))]
        assert not w.errors, w.errors


def door_code_opens_the_room_on_a_phone(browser: Browser) -> None:
    admin = Window(browser, "institution-owner")
    code = admin.room("BOOKED")
    ids = admin.page.evaluate("(code) => { const s = state.data.spaces.find((x) => x.code === code); return [s.space_id, state.tenantId]; }", code)
    svg = admin.page.request.get(f"{base}/api/v1/connectors/qr-plaque/{ids[0]}.svg?tenant_id={ids[1]}").text()
    token = re.search(r"PLQ-[\w-]+", svg).group(0)
    w = Window(browser, "student", PHONE, f"/?qr_room={ids[0]}&tenant={ids[1]}&plaque={token}")
    expect(w.page.locator("#roomPanel")).to_be_visible()
    expect(panel(w.page)).to_contain_text(code)
    box = w.page.locator("#roomTitle").bounding_box()
    assert box and box["y"] < 120, f"the room is not at the top: {box}"
    w.page.get_by_role("button", name="Check in", exact=True).click()
    expect(panel(w.page)).to_contain_text("In use")
    assert not w.errors, w.errors
    # without the code of the door, a student is told what to do
    other = Window(browser, "student")
    other.page.locator("#roomMap .room.BOOKED").first.click()
    expect(panel(other.page)).to_contain_text("scan the code on the room's door")
    expect(panel(other.page).get_by_role("button", name=re.compile("^Check in"))).to_have_count(0)


CAMERA = """(picture) => { // a camera that looks at this picture; without one it sees a white wall
    navigator.mediaDevices.getUserMedia = async () => {
        const canvas = Object.assign(document.createElement("canvas"), { width: 1280, height: 720 });
        const ctx = canvas.getContext("2d"), image = new Image();
        if (picture) { image.src = picture; await image.decode(); }
        const draw = () => { ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, 1280, 720); if (picture) ctx.drawImage(image, 420, 140, 440, 440); };
        draw(); window.cameraTimer = setInterval(draw, 100);
        window.camera = canvas.captureStream(10);
        return window.camera;
    };
}"""


def qr_codes_occupy_and_free_a_room(browser: Browser) -> None:
    admin = Window(browser, "institution-owner")
    free, booked = admin.room("AVAILABLE"), admin.room("BOOKED")
    admin.page.locator("#roomMap .room.AVAILABLE").first.click()
    panel(admin.page).get_by_role("button", name="QR code for the door").click()
    expect(admin.page.locator("#qrPreview")).to_have_attribute("alt", f"QR code for the door of {free}")
    assert admin.page.wait_for_function("() => document.querySelector('#qrPreview').naturalWidth > 0"), "the code is not shown"
    with admin.page.expect_download() as saved:
        admin.page.get_by_role("button", name="Save it as a picture").click()
    picture = saved.value.path()
    assert saved.value.suggested_filename.endswith(".png") and picture.read_bytes()[:4] == b"\x89PNG"
    with admin.page.expect_popup() as sheet:
        admin.page.click("#btnPrintAll")
    expect(sheet.value.locator("body")).to_contain_text(booked)
    codes = admin.page.evaluate("""async (codes) => Object.fromEntries(await Promise.all(codes.map(async (code) => {
        const room = state.data.spaces.find((s) => s.code === code);
        const png = await (await fetch(withRole(`/api/v1/connectors/qr-plaque/${room.space_id}.png`))).blob();
        return [code, await new Promise((done) => { const r = new FileReader(); r.onload = () => done(r.result); r.readAsDataURL(png); })];
    })))""", [free, booked])
    assert not admin.errors, admin.errors

    # A teacher occupies a free room with the camera, on the phone
    teacher = Window(browser, "teacher", PHONE)
    page = teacher.open("tab-qr")
    expect(page.locator("#qrMaker")).to_be_hidden()  # only the admin makes codes
    page.evaluate(CAMERA, codes[free])
    results = page.locator("#qrResults li")
    page.get_by_role("button", name="Start the camera").click()
    expect(results.first).to_contain_text(f"{free} is occupied", timeout=15000)
    assert page.evaluate("() => window.camera.getTracks().every((t) => t.readyState === 'ended')"), "the camera is still on"
    # and frees it with a picture
    page.get_by_role("button", name="Free the room", exact=True).click()
    page.fill("#qrTyped", "nonsense")
    page.get_by_role("button", name="Go", exact=True).click()
    expect(page.locator("#qrTypedForm .form-msg")).to_contain_text("not the code of a room")
    page.set_input_files("#qrPicture", str(picture))
    expect(results.first).to_contain_text(re.compile(rf"^{free} is free( until (today|tomorrow|\w+)[^()]* \([^()]+\))?\. "), timeout=15000)
    expect(page.locator("#qrTypedForm .form-msg")).to_have_count(0)  # that was about something else
    # something is broken in it
    page.get_by_role("button", name="Free it and report a fault").click()
    page.get_by_role("button", name="Start the camera").click()
    page.locator("dialog.window textarea").fill("The projector stays dark")
    page.get_by_role("button", name="Free the room and report it").click()
    expect(results.first).to_contain_text("The fault is reported as")
    # leaving the section switches the camera off
    page.evaluate(CAMERA, None)
    page.get_by_role("button", name="Start the camera").click()
    expect(page.get_by_role("button", name="Stop the camera")).to_be_visible()
    teacher.open("tab-scheduler")
    page.wait_for_function("() => window.camera.getTracks().every((t) => t.readyState === 'ended')")
    assert not teacher.errors, teacher.errors

    # A student needs the real code of the door
    student = Window(browser, "student")
    page = student.open("tab-qr")
    expect(page.get_by_role("button", name="Free the room", exact=True)).to_be_hidden()
    page.fill("#qrTyped", booked)
    page.get_by_role("button", name="Go", exact=True).click()
    expect(page.locator("#qrTypedForm")).to_contain_text("Scan the code on the room's door")
    page.evaluate(CAMERA, codes[booked])
    page.get_by_role("button", name="Start the camera").click()
    expect(page.locator("#qrResults li").first).to_contain_text(f"{booked} is occupied", timeout=15000)
    student.open("tab-command")
    page = student.open("tab-qr")
    page.evaluate(CAMERA, codes[free])
    page.get_by_role("button", name="Start the camera").click()
    expect(page.locator("#qrResults li").first).to_contain_text(f"{free} is occupied for one hour at most.", timeout=15000)  # a student cannot free it
    student.errors = [e for e in student.errors if not (e.startswith("403") and e.endswith("/connectors/qr-scan"))]
    assert not student.errors, student.errors


def nothing_from_the_data_runs_as_a_script(browser: Browser) -> None:
    w = Window(browser, "institution-owner")
    page = w.open("tab-wayfinding")
    page.click('#tab-wayfinding [data-act="addBuilding"]')
    page.fill('dialog input[name="name"]', "R&D <Annexe><img src=x onerror=window.broken=1>")
    page.get_by_role("button", name="Add the building").click()
    expect(page.locator("#wayfindingBldgTitle")).to_have_text("R&D <Annexe><img src=x onerror=window.broken=1>")
    for section in w.sections():
        w.open(section)
        page.wait_for_timeout(300)
    assert page.evaluate("() => window.broken") is None, "a building name ran a script"
    # Even if one ever got into a page, the browser runs only our own files.
    page.evaluate("() => { document.body.insertAdjacentHTML('beforeend', '<img src=x onerror=window.broken=1>'); }")
    page.wait_for_timeout(300)
    assert page.evaluate("() => window.broken") is None, "the browser runs scripts that are written into the page"
    page.add_init_script("window.print = () => { window.printed = 1; };")
    page.goto(f"{base}/api/v1/connectors/qr-plaques/sheet.html?tenant_id=test-campus-university")
    page.click("#print")
    assert page.evaluate("() => window.printed") == 1, "the button of the door signs does nothing"


# ---- timetable and booking --------------------------------------------------------------------
def classes_at_the_same_time_lie_side_by_side(browser: Browser) -> None:
    """An imported timetable may put two classes into one room at once. Both can be read and pressed, on a wide screen and on a phone."""
    w = Window(browser, "institution-owner")
    page = w.open("tab-scheduler")
    day = page.evaluate("() => addDays(campusParts().date, 11)")
    code = page.evaluate("() => state.data.spaces[0].code")
    times = {"Clash one": "06:00,07:30", "Clash two": "06:30,07:00", "Clash three": "06:00,07:00", "After them": "07:30,08:00"}
    page.evaluate("""async ([day, code, times]) => {
        const lines = Object.entries(times).map(([name, time]) => `${name},${code},${day},${time},`);
        await send("POST", "/api/v1/etl/sanitize-csv", { csv_text: ["course_code,room_code,date,start_time,end_time,day", ...lines].join("\\n"), first_day: day, last_day: day, apply: true }); }""", [day, code, times])
    for width in (1440, 390):
        page.set_viewport_size({"width": width, "height": 900})
        page.fill("#ttDate", day)
        page.locator("#ttDate").dispatch_event("change")
        boxes = {}
        for name in times:
            one = page.locator("#timetable .class", has_text=name)
            expect(one).to_have_count(1)
            boxes[name] = one.bounding_box()
            one.click()  # nothing lies over it
            expect(page.locator("dialog.window h2")).to_have_text(name)
            page.locator("dialog.window").get_by_role("button", name="Close").click()
        names = list(times)
        for i, one in enumerate(names):
            for other in names[i + 1:]:
                a, b = boxes[one], boxes[other]
                apart = a["x"] + a["width"] <= b["x"] + 1 or b["x"] + b["width"] <= a["x"] + 1 or a["y"] + a["height"] <= b["y"] + 1 or b["y"] + b["height"] <= a["y"] + 1
                assert apart, f"{one} and {other} lie over each other at {width}: {a} {b}"
    assert not w.errors, w.errors


def teachers_with_the_same_name(browser: Browser) -> None:
    """The timetable says who teaches. If one name is in two classes at once, the admin is told and types a short name for each, and students see those."""
    w = Window(browser, "institution-owner")
    page = w.open("tab-scheduler")
    day = page.evaluate("() => addDays(campusParts().date, 12)")
    page.evaluate("""async (day) => { const [a, b] = state.data.spaces.map((s) => s.code);
        await send("POST", "/api/v1/etl/sanitize-csv", { csv_text: ["course_code,room_code,date,start_time,end_time,day,teacher", `Waves,${a},${day},09:00,10:00,,R. Invented`,
            `Poems,${b},${day},09:30,10:30,,Dr. R. Invented`, `Maps,${b},${day},12:00,13:00,,K. Example`].join("\\n"), first_day: day, last_day: day, apply: true }); await refreshState(); }""", day)
    notice = page.locator("#sameNames .notice")
    expect(notice).to_contain_text("R. Invented may be two teachers with the same name.")
    notice.get_by_role("button", name="Give short names").click()
    dialog = page.locator("dialog.window")
    for course, short in (("Waves", "R.I. Physics"), ("Poems", "R.I. Physics")):
        dialog.locator("li", has_text=course).locator("input").fill(short)
    dialog.locator("li", has_text="Poems").locator("input").fill("Ravi I.")
    dialog.get_by_role("button", name="Save").click()
    expect(dialog).to_have_count(0)
    expect(notice).to_have_count(0)
    student = Window(browser, "student")
    for who, size in ((w, LAPTOP), (student, LAPTOP), (student, PHONE)):
        p = who.page if who is w else who.open("tab-scheduler")
        p.set_viewport_size(size)
        p.fill("#ttDate", day)
        p.locator("#ttDate").dispatch_event("change")
        for course, teacher in (("Waves", "R.I. Physics"), ("Poems", "Ravi I."), ("Maps", "K. Example")):
            one = p.locator("#timetable .class", has_text=course)
            expect(one.locator(".teacher")).to_have_text(teacher)
            assert one.evaluate("(e) => e.scrollHeight <= e.clientHeight + 1"), f"{course} is cut off at {size}"
        assert not p.evaluate("() => document.documentElement.scrollWidth > innerWidth + 1"), "the page is too wide"
    expect(student.page.locator("#sameNames")).to_be_empty()
    student.page.locator("#timetable .class", has_text="Waves").click()
    expect(student.page.locator("dialog.window .facts")).to_contain_text("R. Invented (R.I. Physics)")
    assert not w.errors and not student.errors, (w.errors, student.errors)


def a_cleared_short_name_is_not_done(browser: Browser) -> None:
    """The window stays open when a line is still without a short name. Its list must then not say "done" any more."""
    w = Window(browser, "institution-owner")
    page = w.open("tab-scheduler")
    day = page.evaluate("() => addDays(campusParts().date, 14)")
    page.evaluate("""async (day) => { const [a, b] = state.data.spaces.map((s) => s.code);
        await send("POST", "/api/v1/etl/sanitize-csv", { csv_text: ["course_code,room_code,date,start_time,end_time,teacher", `Tides,${a},${day},09:00,10:00,P. Twice`,
            `Verse,${b},${day},09:30,10:30,P. Twice`].join("\\n"), first_day: day, last_day: day, apply: true }); await refreshState(); }""", day)
    dialog = page.locator("dialog.window")
    chosen = dialog.locator("#sameName option:checked")

    def save(tides: str, verse: str) -> None:
        for course, short in (("Tides", tides), ("Verse", verse)):
            dialog.locator("li", has_text=course).locator("input").fill(short)
        dialog.get_by_role("button", name="Save").click()

    expect(page.locator("#sameNames")).to_contain_text("P. Twice")  # the list is asked for again after the import
    page.locator('#sameNames [data-act="shortNames"]').click()
    key = dialog.locator("#sameName option", has_text="P. Twice").get_attribute("value")

    def choose() -> None:
        if dialog.locator("#sameName").input_value() != key:
            dialog.locator("#sameName").select_option(key)
            page.wait_for_function("() => document.querySelectorAll('dialog.window').length === 1")  # the other window is closing

    choose()
    for left in (("", "PT Verse"), ("", "")):  # one line, then all lines
        save("PT Sea", "PT Verse")
        expect(dialog).to_have_count(0)
        page.locator('#sameNames [data-act="shortNames"]').click()
        choose()
        expect(chosen).to_have_text("P. Twice, done")
        save(*left)
        expect(dialog.locator(".form-msg")).to_contain_text("Some lines have no short name yet")
        expect(chosen).to_have_text("P. Twice")
        expect(dialog.locator("#sameName")).to_have_value(key)
    # An answer from before the names were given arrives after they were saved: what was saved counts.
    held = {"teachers": [], "classes": []}

    def until_held(what: str) -> None:
        for _ in range(100):
            if held[what]:
                return
            page.wait_for_timeout(100)
        raise AssertionError(f"the page did not ask for the {what} again")

    def old_names(route) -> None:
        if route.request.method == "GET" and not held["teachers"]:
            held["teachers"].append((route, route.fetch()))
        else:
            route.continue_()

    page.route(re.compile(r"/scheduler/teachers"), old_names)
    page.evaluate("() => { refreshState(); }")
    until_held("teachers")
    page.route(re.compile(r"/scheduler/classes\?"), lambda route: held["classes"].append(route))
    save("PT Sea", "PT Verse")
    until_held("classes")
    route, answer = held["teachers"][0]
    route.fulfill(response=answer)
    page.wait_for_timeout(500)
    page.unroute(re.compile(r"/scheduler/classes\?"))
    for route in held["classes"]:
        route.continue_()
    expect(dialog).to_have_count(0)
    page.unroute_all(behavior="ignoreErrors")
    assert not w.errors, w.errors


def a_changed_import_is_looked_at_again(browser: Browser) -> None:
    """What the page says about an import is about the rows in the form, and only what was looked at can be imported."""
    w = Window(browser, "institution-owner")
    page = w.open("tab-scheduler")
    page.click('[data-view="import"]')
    form, out = page.locator("#csvForm"), page.locator("#etlOutput")
    look, go = page.get_by_role("button", name="Look at it first"), page.get_by_role("button", name="Import this timetable")
    first, last, room = page.evaluate("() => [addDays(campusParts().date, 45), addDays(campusParts().date, 58), state.data.spaces[0].code]")
    head = "course_code,room_code,day,start_time,end_time\n"
    good, bad = f"{head}LOOK-1,{room},Mon,06:00,07:00", f"{head}LOOK-2,NOPE,Mon,06:00,07:00"

    def file(text: str) -> dict:
        return {"name": "t.csv", "mimeType": "text/csv", "buffer": text.encode()}

    form.locator('[name="first_day"]').fill(first)
    form.locator('[name="last_day"]').fill(last)
    for change in (lambda: form.locator('[name="csv_text"]').fill(bad), lambda: page.set_input_files("#csvFile", file(bad)), lambda: form.locator('[name="last_day"]').fill(first)):
        form.locator('[name="last_day"]').fill(last)
        form.locator('[name="csv_text"]').fill(good)
        look.click()
        expect(out).to_contain_text("to add")
        expect(go).to_be_visible()
        change()
        expect(out).to_be_hidden()
        expect(go).to_be_hidden()
    # The other way round: the faults of the old rows go too.
    form.locator('[name="last_day"]').fill(last)
    form.locator('[name="csv_text"]').fill(bad)
    look.click()
    expect(out).to_contain_text("NOPE")
    page.set_input_files("#csvFile", file(good))
    expect(out).to_be_hidden()
    # An answer that comes after the rows were changed is about the old rows.
    held = []
    page.route("**/etl/sanitize-csv", held.append)
    with page.expect_request("**/etl/sanitize-csv"):
        look.click()
    form.locator('[name="csv_text"]').fill(bad)
    page.wait_for_timeout(200)
    with page.expect_response("**/etl/sanitize-csv"):
        held[0].continue_()
    page.wait_for_timeout(300)
    expect(out).to_be_hidden()
    expect(go).to_be_hidden()
    page.unroute_all(behavior="ignoreErrors")
    # A file that is still being read while the old rows are looked at: its rows were not looked at.
    form.locator('[name="csv_text"]').fill(good)
    page.evaluate("() => { const real = File.prototype.arrayBuffer, text = File.prototype.text; const late = (f) => async function () { await new Promise((d) => setTimeout(d, 1200)); return f.call(this); }; File.prototype.arrayBuffer = late(real); File.prototype.text = late(text); const read = FileReader.prototype.readAsText; FileReader.prototype.readAsText = function (...a) { setTimeout(() => read.apply(this, a), 1200); }; }")
    page.set_input_files("#csvFile", file(bad))
    look.click()
    expect(go).to_be_visible()
    expect(form.locator('[name="csv_text"]')).to_have_value(bad)
    expect(go).to_be_hidden()
    expect(out).to_be_hidden()
    assert not w.errors, w.errors


def a_larger_room_takes_the_warning_away(browser: Browser) -> None:
    """How many people fit is about the chosen room. So the warning goes with the small room, whichever way the larger one is chosen."""
    w = Window(browser, "teacher")
    page = w.open("tab-scheduler")
    page.click('[data-view="book"]')
    small, large, seats = page.evaluate("""() => {
        const rooms = [...state.data.spaces].sort((a, b) => a.capacity - b.capacity);
        return [rooms[0].space_id, rooms.at(-1).space_id, rooms[0].capacity];
    }""")
    day = page.evaluate("() => addDays(campusParts().date, 46)")
    people, room = page.locator('#bookingForm [name="people"]'), page.locator("#bookRoom")
    warning, free = page.locator("#bookingForm .field-wrong"), page.get_by_role("button", name="Show free rooms")
    for name, value in (("date", day), ("start", "06:00"), ("end", "07:00"), ("people", str(seats + 1))):
        page.fill(f'#bookingForm [name="{name}"]', value)
    room.select_option(small)
    free.click()
    expect(warning).to_contain_text(str(seats))
    room.select_option(large)
    expect(warning).to_have_count(0)
    expect(people).not_to_have_attribute("aria-invalid", "true")
    free.click()
    expect(page.locator("#bookingResult")).to_contain_text("free")
    # a warning that is still right stays, whatever else is changed
    room.select_option(small)
    free.click()
    expect(warning).to_have_count(1)
    page.fill('#bookingForm [name="end"]', "07:30")
    expect(warning).to_have_count(1)
    # a room that is taken from the list of free rooms has its own number of seats
    people.fill(str(seats))
    free.click()
    page.fill('#bookingForm [name="title"]', "Choir")
    page.locator(f'#bookingResult [data-act="bookThis"][data-id="{large}"]').click()
    expect(page.locator("#bookingResult")).to_contain_text("Booked: Choir")
    people.fill(str(seats + 1))
    free.click()
    expect(warning).to_have_count(0)
    expect(page.locator("#bookingResult")).to_contain_text("free")


def a_list_of_free_rooms_is_about_the_form(browser: Browser) -> None:
    """ "Book" in the list takes the time of the form. So the list goes when another time is chosen, and stays while the name is typed."""
    w = Window(browser, "teacher")
    page = w.open("tab-scheduler")
    page.click('[data-view="book"]')
    day, other = page.evaluate("() => [addDays(campusParts().date, 47), addDays(campusParts().date, 48)]")
    for name, value in (("date", day), ("start", "06:00"), ("end", "07:00"), ("people", "5")):
        page.fill(f'#bookingForm [name="{name}"]', value)
    out, free = page.locator("#bookingResult"), page.get_by_role("button", name="Show free rooms")
    for name, value, back in (("date", other, day), ("end", "08:00", "07:00"), ("people", "6", "5")):
        free.click()
        expect(out).to_contain_text("free")
        page.fill('#bookingForm [name="title"]', f"Before {name}")
        expect(out).to_be_visible()
        page.fill(f'#bookingForm [name="{name}"]', value)
        expect(out).to_be_hidden()
        page.fill(f'#bookingForm [name="{name}"]', back)
    held = []
    page.route("**/scheduler/free-rooms?*", held.append)
    with page.expect_request("**/scheduler/free-rooms?*"):
        free.click()
    page.fill('#bookingForm [name="date"]', other)
    page.wait_for_timeout(200)
    with page.expect_response("**/scheduler/free-rooms?*"):
        held[0].continue_()
    page.wait_for_timeout(300)
    expect(out).to_be_hidden()
    page.unroute_all(behavior="ignoreErrors")
    page.fill('#bookingForm [name="title"]', "Botany walk")
    free.click()
    out.locator('[data-act="bookThis"]').first.click()
    expect(out).to_contain_text("Booked: Botany walk")
    page.fill('#bookingForm [name="date"]', day)  # what was booked stays true
    expect(out).to_contain_text("Booked: Botany walk")
    out.get_by_role("button", name="Cancel this booking").click()
    page.locator("dialog [data-yes]").click()
    expect(out).to_be_hidden()
    assert not w.errors, w.errors


def old_answers_go_when_the_form_changes(browser: Browser) -> None:
    """A list of students, a connected list, a calendar file and "What if": what was found is about the form as it was."""
    w = Window(browser, "institution-owner")
    page = w.open("tab-scheduler")
    page.click('[data-view="import"]')
    # A table, and which column is what.
    page.select_option('#sourceWhere [name="kind"]', "FILE")
    page.select_option('#sourceWhere [name="what"]', "ROOMS")
    page.set_input_files('#sourceWhere [name="file"]', _excel(("Rooms", [["Room No", "Seats", "Places"], ["Q-901", 30, 31], ["Q-902", 40, 41]])))
    page.click("#btnFindData")
    page.fill('#sourceColumns [name="building"]', "Quartz Block")
    show = page.get_by_role("button", name="Show what would happen")
    show.click()
    expect(page.locator("#sourceOutput")).to_contain_text("2 rooms to add")
    expect(page.locator("#sourceConnect")).to_be_visible()
    page.select_option('#sourceColumns [name="col_capacity"]', "Places")
    expect(page.locator("#sourceOutput")).to_be_hidden()
    expect(page.locator("#sourceConnect")).to_be_hidden()
    held = []
    page.route("**/preview*", held.append)
    with page.expect_request("**/preview*"):
        show.click()
    page.set_input_files('#sourceWhere [name="file"]', _excel(("Others", [["Room No", "Seats"], ["Q-903", 30]])))
    page.wait_for_timeout(200)
    with page.expect_response("**/preview*"):
        held[0].continue_()
    page.wait_for_timeout(300)
    for box in ("#sourceOutput", "#sourceConnect", "#sourceColumns"):
        expect(page.locator(box)).to_be_hidden()
    expect(page.locator("#sourceColumns .form-msg")).to_have_count(0)
    page.unroute_all(behavior="ignoreErrors")
    # A calendar file.
    event = "BEGIN:VCALENDAR\nVERSION:2.0\nBEGIN:VEVENT\nUID:old-1\nDTSTART:20270602T040000Z\nDTEND:20270602T050000Z\nSUMMARY:Ferns\nLOCATION:A103\nEND:VEVENT\nEND:VCALENDAR"
    page.set_input_files("#icsFile", {"name": "t.ics", "mimeType": "text/calendar", "buffer": event.encode()})
    expect(page.locator("#icsOutput")).to_contain_text("1 entry")
    page.set_input_files("#icsFile", [])
    expect(page.locator("#icsOutput")).to_be_hidden()
    # What if.
    page = w.open("tab-foresight")
    page.fill('#whatIfForm [name="more_students"]', "50")
    page.locator("#whatIfForm button[type=submit]").click()
    expect(page.locator("#whatIfOutput")).to_be_visible()
    page.fill('#whatIfForm [name="more_students"]', "60")
    expect(page.locator("#whatIfOutput")).to_be_hidden()
    # A building from words.
    page = w.open("tab-spatial-stage5")
    page.evaluate("() => document.querySelectorAll('#tab-spatial-stage5 details').forEach((d) => { d.open = true; })")
    page.fill('#planWordsForm [name="prompt"]', "A building called Opal Block with 2 classrooms")
    page.locator("#planWordsForm button[type=submit]").click()
    expect(page.locator("#s5PromptOutput")).to_contain_text("Add this to the campus", timeout=20000)
    page.fill('#planWordsForm [name="prompt"]', "A building called Opal Block with 3 classrooms")
    expect(page.locator("#s5PromptOutput")).to_be_hidden()
    assert not w.errors, w.errors


def shifts_and_breaks(browser: Browser) -> None:
    """The admin divides the day; everybody sees each shift with its breaks, also a night shift that goes on after midnight."""
    w = Window(browser, "institution-owner")
    page = w.open("tab-scheduler")
    expect(page.locator("#ttShift")).to_be_hidden()
    day = page.evaluate("() => addDays(campusParts().date, 11)")
    page.evaluate("""async (day) => { const [a] = state.data.spaces.map((s) => s.code);
        await send("POST", "/api/v1/etl/sanitize-csv", { csv_text: ["course_code,room_code,date,start_time,end_time,day", `Dawn,${a},${day},08:00,10:00,`, `Dew,${a},${day},10:20,11:30,`,
            `Stars,${a},${day},22:00,00:30,`, `Moon,${a},${day},23:59,00:10,`].slice(0, 4).join("\\n"), first_day: day, last_day: day, apply: true }); await refreshState(); }""", day)
    page.get_by_role("button", name="Shifts and breaks").click()
    dialog = page.locator("dialog.window")
    dialog.get_by_role("button", name="Morning, noon and night").click()
    dialog.locator("#planShifts li").nth(2).locator('[name="end"]').fill("02:00")
    for n, (name, start, end, shift) in enumerate((("Tea", "10:00", "10:20", ""), ("Supper", "00:30", "01:00", "Night"))):
        dialog.get_by_role("button", name="Add a break").click()
        line = dialog.locator("#planBreaks li").nth(n)
        line.locator('[name="name"]').fill(name)
        line.locator('[name="start"]').fill(start)
        line.locator('[name="end"]').fill(end)
        line.locator("select").select_option(shift)
    dialog.locator("#planShifts li").nth(2).locator('[name="name"]').fill("Late")  # its break goes with it
    dialog.locator("#planShifts li").nth(2).locator('[name="name"]').blur()
    expect(dialog.locator("#planBreaks li").nth(1).locator("select")).to_have_value("Late")
    dialog.get_by_role("button", name="Save").click()
    expect(page.locator("#dayPlanForm")).to_have_count(0)
    page.keyboard.press("Escape")
    student = Window(browser, "student")
    for size in (LAPTOP, PHONE):
        p = student.open("tab-scheduler")
        p.set_viewport_size(size)
        p.fill("#ttDate", day)
        p.locator("#ttDate").dispatch_event("change")
        expect(p.locator("#ttBreaks")).to_contain_text("Tea 10:00–10:20")
        p.locator("#ttShift").get_by_role("button", name="Morning").click()
        expect(p.locator("#timetable .class", has_text="Dawn")).to_be_visible()
        expect(p.locator("#timetable .class", has_text="Stars")).to_have_count(0)
        expect(p.locator("#ttBreaks")).not_to_contain_text("Supper")
        (expect(p.locator("#timetable .pause", has_text="Tea").first).to_be_visible if size is PHONE else expect(p.locator("#timetable .day-breaks span")).to_have_count)(*(() if size is PHONE else (1,)))
        p.locator("#ttShift").get_by_role("button", name="Late").click()
        stars = p.locator("#timetable .class", has_text="Stars")
        expect(stars).to_contain_text("22:00–00:30")
        expect(p.locator("#timetable .class", has_text="Dawn")).to_have_count(0)
        expect(p.locator("#ttBreaks")).to_contain_text("Supper 00:30–01:00")
        if size is LAPTOP:  # 22:00 to 00:30 in a shift from 18:00 to 02:00
            share = p.evaluate("""() => { const c = [...document.querySelectorAll("#timetable .class")].find((e) => e.textContent.includes("Stars")).closest("li"); return [parseFloat(c.style.left), parseFloat(c.style.width)]; }""")
            assert abs(share[0] - 50) < 0.1 and abs(share[1] - 31.25) < 0.1, share
        assert not p.evaluate("() => document.documentElement.scrollWidth > innerWidth + 1"), "the page is too wide"
        p.locator("#ttShift").get_by_role("button", name="Whole day").click()
        expect(p.locator("#timetable .class", has_text="Dawn")).to_be_visible()
        cut = p.evaluate("() => [...document.querySelectorAll('#timetable .class > span:not(.teacher)')].filter((e) => e.scrollWidth > e.clientWidth).map((e) => e.textContent)")
        assert not [c for c in cut if c in ("08:00–10:00", "10:20–11:30", "22:00–00:30")], f"these times are cut off at {size}: {cut}"
    expect(student.page.get_by_role("button", name="Shifts and breaks")).to_be_hidden()
    page.evaluate("async () => { await send('PUT', '/api/v1/scheduler/day-plan', { shifts: [], breaks: [] }); }")  # the other checks begin as before
    assert not w.errors and not student.errors, (w.errors, student.errors)


def every_subject_has_its_colour(browser: Browser) -> None:
    """The week of one class: each subject in its own colour. A teacher changes one, and cannot take the colour of another subject."""
    w = Window(browser, "institution-owner")
    page = w.open("tab-scheduler")
    day = page.evaluate("() => addDays(campusParts().date, 13)")
    page.evaluate("""async (day) => { const [a, b, c] = state.data.spaces.map((s) => s.code);
        await send("POST", "/api/v1/etl/sanitize-csv", { csv_text: ["course_code,room_code,date,start_time,end_time,group", `Rocks,${a},${day},08:00,09:00,Geo 1`, `Rivers,${b},${day},09:00,10:00,Geo 1`,
            `Clouds,${c},${day},10:00,11:00,Geo 1`, `Songs,${a},${day},12:00,13:00,Music 1`].join("\\n"), first_day: day, last_day: day, apply: true }); await refreshState(); }""", day)
    teacher = Window(browser, "teacher")
    p = teacher.open("tab-scheduler")
    p.fill("#ttDate", day)
    p.locator("#ttDate").dispatch_event("change")
    p.select_option("#ttGroup", "Geo 1")
    box = lambda on, name: on.locator("#timetable .class", has_text=name)  # noqa: E731
    expect(p.locator("#timetable .class")).to_have_count(3)
    paint = "(e) => getComputedStyle(e).backgroundColor"
    before = p.evaluate("""() => Object.fromEntries([...document.querySelectorAll("#timetable .class")].map((e) => [e.querySelector("strong").textContent.trim(), getComputedStyle(e).backgroundColor]))""")
    assert len(set(before.values())) == 3, before
    box(p, "Rocks").click()
    p.get_by_role("button", name="Change the colour").click()
    dialog = p.locator("dialog.window")
    expect(dialog.locator(".swatch")).to_have_count(24)
    expect(dialog.locator(".swatch:disabled")).to_have_count(2)
    expect(dialog.locator('.swatch[aria-label*="belongs to Rivers in Geo 1"]')).to_be_disabled()
    other = dialog.locator('.swatch:not(:disabled):not([aria-pressed="true"])').first
    wanted = other.evaluate(paint)
    other.click()
    expect(dialog).to_have_count(0)
    student = Window(browser, "student")
    for size in (LAPTOP, PHONE):
        s = student.open("tab-scheduler")
        s.set_viewport_size(size)
        s.fill("#ttDate", day)
        s.locator("#ttDate").dispatch_event("change")
        s.select_option("#ttGroup", "Geo 1")
        expect(box(s, "Rocks")).to_be_visible()
        expect(box(s, "Rocks")).to_have_css("background-color", wanted)
        expect(box(s, "Rivers")).to_have_css("background-color", before["Rivers"])
        if size is PHONE:  # the time on the left, and beside it the name with all the room there is. It waits, as the page may just be drawing again.
            s.wait_for_function("""() => { const box = [...document.querySelectorAll("#timetable .class")].find((e) => e.textContent.includes("Rivers")); if (!box) return false;
                const name = box.querySelector("strong"); return name.clientWidth > 180 && name.getBoundingClientRect().left >= box.querySelector("span").getBoundingClientRect().right; }""", timeout=5000)
        assert not s.evaluate("() => document.documentElement.scrollWidth > innerWidth + 1"), "the page is too wide"
        s.select_option("#ttGroup", "")
    box(s, "Rocks").first.click()
    expect(s.get_by_role("button", name="Change the colour")).to_have_count(0)
    assert not w.errors and not teacher.errors and not student.errors, (w.errors, teacher.errors, student.errors)


def a_late_answer_does_not_hide_a_new_role(browser: Browser) -> None:
    """The page asks for the roles again whenever something changes. An answer from before a role was made may arrive after it."""
    w = Window(browser, "institution-owner")
    page = w.open("tab-governance")
    page.locator("#extraRoles > summary").click()
    expect(page.get_by_role("button", name="Example: class representative")).to_be_visible()
    expect(page.locator("#crAssignRoleCheckboxes")).not_to_contain_text("Late Role")
    held = []

    def hold(route) -> None:
        if route.request.method == "GET" and not held:
            held.append((route, route.fetch()))  # the answer of now, for later
        else:
            route.continue_()

    page.route(re.compile(r"/custom-roles\?"), hold)
    page.evaluate("() => { refreshState(); }")
    for _ in range(100):  # the page asks for other things first, which takes longer on a slow computer
        if held:
            break
        page.wait_for_timeout(100)
    assert held, "the page did not ask for the roles again"
    page.get_by_role("button", name="Example: class representative").click()
    page.fill("#crRoleName", "Late Role")
    page.get_by_role("button", name="Make the role").click()
    expect(page.locator("#crAssignRoleCheckboxes")).to_contain_text("Late Role")
    held[0][0].fulfill(response=held[0][1])
    page.wait_for_timeout(500)
    expect(page.locator("#crAssignRoleCheckboxes")).to_contain_text("Late Role")
    page.unroute_all(behavior="ignoreErrors")
    # Somebody gets a new role while the page is still busy with making it: they keep it.
    waiting = []
    page.route(re.compile(r"/custom-roles/[^/]+/people"), waiting.append)
    page.get_by_role("button", name="Example: class representative").click()
    page.fill("#crRoleName", "Quick Role")
    page.get_by_role("button", name="Make the role").click()
    page.wait_for_timeout(700)
    give, has = ("""async () => { const at = `/api/v1/governance/org/${state.tenantId}`; const { roles, members } = await api(withRole(`${at}/custom-roles`));
        const role = roles.find((r) => r.name === "Quick Role"); const one = members.find((m) => m.role === "STANDARD_USER"); """ + then for then in (
        "await send('PUT', `${at}/members/${encodeURIComponent(one.member_id)}/custom-roles`, { custom_role_ids: [role.role_id] }); }",
        "await api(withRole(`${at}/custom-roles/${role.role_id}`), { method: 'DELETE' }); return one.custom_role_ids.includes(role.role_id); }"))
    page.evaluate(give)
    for route in waiting:
        route.continue_()
    expect(page.locator("#crRoleForm .form-msg")).to_contain_text("The role Quick Role is saved.")
    page.unroute_all(behavior="ignoreErrors")
    assert page.evaluate(has), "the new role was taken away again"
    page.evaluate("""async () => { const at = `/api/v1/governance/org/${state.tenantId}/custom-roles`; const { roles } = await api(withRole(at));
        await api(withRole(`${at}/${roles.find((r) => r.name === "Late Role").role_id}`), { method: "DELETE" }); }""")
    assert not w.errors, w.errors


def extra_roles_wait_for_their_list(browser: Browser) -> None:
    """Pressed before the list of rights was there, the example made a role that allows nothing."""
    w = Window(browser, "institution-owner")
    page = w.open("tab-governance")
    late = []
    page.route(re.compile(r"/custom-roles\?"), late.append)
    with page.expect_request(re.compile(r"/custom-roles\?")):
        page.reload()  # opens the section that was open before
    page.locator("#extraRoles > summary").click()
    example = page.get_by_role("button", name="Example: class representative")
    expect(page.locator("#rolesLoading")).to_be_visible()
    expect(example).to_be_hidden()
    page.wait_for_timeout(200)
    for route in late:
        route.continue_()
    page.unroute_all(behavior="ignoreErrors")
    example.click()
    expect(page.locator("#rolesLoading")).to_be_hidden()
    expect(page.locator("#crPermissionCategories .tick:checked")).to_have_count(3)
    assert not w.errors, w.errors


def booking_clash_and_cancel(browser: Browser) -> None:
    w = Window(browser, "teacher")
    page = w.open("tab-scheduler")
    expect(page.locator("#timetable .class").first).to_be_visible()
    page.click('[data-view="book"]')
    day = page.evaluate("() => addDays(campusParts().date, 3)")
    form = page.locator("#bookingForm")
    for name, value in (("date", day), ("start", "06:00"), ("end", "07:00"), ("people", "20"), ("title", "Exam revision")):
        form.locator(f'[name="{name}"]').fill(value)
    page.get_by_role("button", name="Show free rooms").click()
    expect(page.locator("#bookingResult h3")).to_contain_text("free")
    first = page.locator('#bookingResult [data-act="bookThis"]').first
    code = first.inner_text().removeprefix("Book ")
    first.click()
    expect(page.locator("#bookingResult h3")).to_contain_text(f"Booked: Exam revision, {code}")
    # the same room at the same time: what is in the way, and other rooms as buttons
    form.locator('[name="title"]').fill("Something else")
    form.locator('[name="start"]').fill("06:30")
    page.get_by_role("button", name="Book the room").click()
    expect(page.locator("#bookingResult")).to_contain_text(f"{code} is taken by Exam revision")
    offers = page.locator('#bookingResult [data-act="bookThis"]')
    assert 1 <= offers.count() <= 3, "up to three other rooms are offered"
    other = offers.first.inner_text().removeprefix("Book ")
    offers.first.click()
    expect(page.locator("#bookingResult h3")).to_contain_text(f"Something else, {other}")
    # a time that is over
    form.locator('[name="date"]').fill(page.evaluate("() => addDays(campusParts().date, -1)"))
    page.get_by_role("button", name="Book the room").click()
    expect(page.locator("#bookingResult")).to_contain_text("already passed")
    # my bookings, and cancelling asks first
    page.click('[data-view="mine"]')
    mine = page.locator("#timetable li", has_text="Exam revision")
    expect(mine).to_have_count(1)
    mine.get_by_role("button", name="Cancel it").click()
    page.get_by_role("button", name="Keep it as it is").click()
    expect(mine).to_have_count(1)
    mine.get_by_role("button", name="Cancel it").click()
    page.get_by_role("button", name="Cancel the booking").click()
    expect(mine).to_have_count(0)
    # The other one too: at some hours it is in a computer lab, and on some days in the week that looking_ahead_and_what_if counts
    left = page.locator("#timetable li", has_text="Something else")
    left.get_by_role("button", name="Cancel it").click()
    page.get_by_role("button", name="Cancel the booking").click()
    expect(left).to_have_count(0)
    assert [e for e in w.errors if not e.startswith("400 POST")] == [], w.errors


def timetable_by_day_and_week(browser: Browser) -> None:
    for size in (LAPTOP, PHONE):
        w = Window(browser, "student", size)
        page = w.open("tab-scheduler")
        expect(page.locator("#timetable .class").first).to_be_visible()
        everything = page.locator("#timetable .class").count()
        page.select_option("#ttBuilding", label="Library and Hub")
        expect(page.locator("#timetable .day-room")).to_have_count(6)
        assert page.locator("#timetable .class").count() < everything
        page.click('#ttSpan [data-span="week"]')
        expect(page.locator("#timetable .week section")).to_have_count(7)
        page.locator("#timetable .class").first.click()
        expect(page.locator("dialog.window")).to_contain_text("When")
        expect(page.locator("dialog.window").get_by_role("button", name="Cancel it")).to_have_count(0)
        page.keyboard.press("Escape")
        expect(page.locator("dialog.window")).to_have_count(0)
        assert not w.errors, w.errors
        w.close()


def a_holiday_makes_a_pause(browser: Browser) -> None:
    w = Window(browser, "manager")
    page = w.open("tab-scheduler")
    day = page.evaluate("() => addDays(campusParts().date, 9)")
    code = page.evaluate("() => state.data.spaces[0].code")
    page.evaluate("""async ([day, code]) => {
        const week = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"][(new Date(`${day}T12:00:00Z`).getUTCDay() + 6) % 7];
        await send("POST", "/api/v1/etl/sanitize-csv", { csv_text: `course_code,room_code,day,start_time,end_time\\nKite making,${code},${week},06:00,06:45`, first_day: day, last_day: addDays(day, 7), apply: true }); }""", [day, code])
    page.fill("#ttDate", day)
    page.locator("#ttDate").dispatch_event("change")
    expect(page.locator("#timetable")).to_contain_text("Kite making")
    page.get_by_role("button", name="Days without classes").click()
    dialog = page.locator("dialog.window").first
    expect(dialog).to_contain_text("None yet")
    dialog.locator('[name="name"]').fill("Uttarayan")
    expect(dialog.locator('[name="first_day"]')).to_have_value(day)
    dialog.get_by_role("button", name="Add it").click()
    expect(dialog.locator(".form-msg")).to_contain_text("Uttarayan is on the list. 1 class does not take place.")
    expect(dialog.locator("#dayOffList")).to_contain_text("Uttarayan")
    dialog.get_by_role("button", name="Close").click()
    expect(page.locator("#timetable .notice")).to_contain_text("Uttarayan. The weekly timetable makes a pause on this day.")
    expect(page.locator("#timetable")).not_to_contain_text("Kite making")
    student = Window(browser, "student", PHONE)
    phone = student.open("tab-scheduler")
    expect(phone.get_by_role("button", name="Days without classes")).to_be_hidden()
    phone.fill("#ttDate", day)
    phone.locator("#ttDate").dispatch_event("change")
    expect(phone.locator("#timetable .notice")).to_contain_text("Uttarayan")
    phone.click('#ttSpan [data-span="week"]')
    expect(phone.locator("#timetable")).to_contain_text("Uttarayan, no classes")
    phone = student.open("tab-ai")
    phone.fill("#chatPrompt", "when is the next holiday?")
    phone.press("#chatPrompt", "Enter")
    expect(phone.locator("#chatHistory")).to_contain_text("Uttarayan")
    page.get_by_role("button", name="Days without classes").click()
    page.get_by_role("button", name="Take Uttarayan off the list").click()
    page.locator("dialog").last.get_by_role("button", name="Take it off the list", exact=True).click()
    expect(page.locator("#toast")).to_contain_text("1 class takes place again")
    expect(page.locator("#dayOffList")).not_to_contain_text("Uttarayan")
    page.locator("dialog.window").first.get_by_role("button", name="Close").click()
    expect(page.locator("#timetable")).to_contain_text("Kite making")
    # Gemini, 28 December: a holiday stayed on the list, because newer data was not waited for while older data was on its way.
    assert page.evaluate("async () => { const old = state.data; refreshState(); await refreshState(); return state.data !== old; }")
    for x in (w, student):
        assert not x.errors, x.errors


def timetable_files_are_looked_at_first(browser: Browser) -> None:
    w = Window(browser, "institution-owner")
    page = w.open("tab-scheduler")
    page.click('[data-view="import"]')
    form = page.locator("#csvForm")
    first, last = page.evaluate("() => [addDays(campusParts().date, 30), addDays(campusParts().date, 43)]")
    form.locator('[name="csv_text"]').fill("course_code,room_code,day,start_time,end_time,expected_headcount,email\nBOT-101,A103,Mon,06:00,07:00,30,a@b.example\nBOT-102,NOPE,Tue,06:00,07:00,30,")
    form.locator('[name="first_day"]').fill(first)
    form.locator('[name="last_day"]').fill(last)
    page.get_by_role("button", name="Look at it first").click()
    out = page.locator("#etlOutput")
    expect(out).to_contain_text("2 classes to add")
    expect(out).to_contain_text("There is no room with the code 'NOPE'")
    expect(out).to_contain_text("Nothing has been imported yet")
    page.get_by_role("button", name="Import this timetable").click()
    expect(out).to_contain_text("2 classes added")
    text = form.locator('[name="csv_text"]')
    text.fill("course_code,room_code,day,start_time,end_time,expected_headcount\nBOT-101,A103,Mon,06:00,07:00,29")  # only the number of people is another one
    page.get_by_role("button", name="Look at it first").click()
    expect(out).to_contain_text("2 already there (2 to correct)")
    page.get_by_role("button", name="Import this timetable").click()
    expect(out).to_contain_text("2 already there (2 with corrections)")
    page.set_input_files("#icsFile", {"name": "t.ics", "mimeType": "text/calendar", "buffer": (
        "BEGIN:VCALENDAR\nVERSION:2.0\nBEGIN:VEVENT\nUID:e2e-1\nDTSTART:20270601T040000Z\nDTEND:20270601T050000Z\nSUMMARY:Botany\nLOCATION:A103\nEND:VEVENT\n"
        "BEGIN:VEVENT\nUID:e2e-2\nDTSTART:20270601T040000Z\nDTEND:20270601T050000Z\nSUMMARY:Lost\nLOCATION:Room 999\nEND:VEVENT\nEND:VCALENDAR").encode()})
    expect(page.locator("#icsOutput")).to_contain_text("2 entries")
    expect(page.locator("#icsOutput")).to_contain_text("Room 999")
    page.get_by_role("button", name="Import these classes").click()
    expect(page.locator("#icsOutput")).to_contain_text("1 class added")
    assert not w.errors, w.errors


# ---- repairs, buildings, visitors ------------------------------------------------------------------
def _excel(*sheets: tuple) -> dict:
    import io

    import openpyxl

    book, out = openpyxl.Workbook(), io.BytesIO()
    for title, rows in sheets:
        page = book.create_sheet(title)
        for row in rows:
            page.append(row)
    del book["Sheet"]
    book.save(out)
    return {"name": "college.xlsx", "mimeType": "application/octet-stream", "buffer": out.getvalue()}


def every_building_has_the_same_numbers(browser: Browser) -> None:
    w = Window(browser, "institution-owner")
    page = w.open("tab-scheduler")
    page.click('[data-view="import"]')
    out = page.locator("#sourceOutput")
    head = ["Room No", "Block", "Floor", "Seats"]

    def look(*rows: list) -> None:
        page.select_option('#sourceWhere [name="what"]', "ROOMS")
        page.set_input_files('#sourceWhere [name="file"]', _excel(("Rooms", [head, *rows])))
        page.click("#btnFindData")
        expect(page.locator('#sourceColumns [name="table"]')).to_have_value("Rooms")
        page.get_by_role("button", name="Show what would happen").click()

    look([301, "Yellow Block", 1, 40], [302, "Yellow Block", 1, 40])
    expect(out).to_contain_text("2 rooms to add")
    expect(out).not_to_contain_text("in front")
    expect(page.locator("#sameNumber")).to_be_hidden()
    page.get_by_role("button", name="Import it", exact=True).click()
    expect(out).to_contain_text("2 rooms added")
    look([301, "Green Block", 1, 30])  # another building with the same number: another room, unless somebody says that it moved
    expect(out).to_contain_text("301 in Yellow Block will be called YELLOW-301")
    expect(page.locator('#sameNumber select')).to_have_value("OTHER")
    page.select_option("#sameNumber select", "MOVED")
    expect(out).to_contain_text("The building changes for 301 from Yellow Block to Green Block.")
    page.select_option("#sameNumber select", "OTHER")
    expect(out).to_contain_text("1 room to add, 0 to change")
    page.get_by_role("button", name="Import it", exact=True).click()
    expect(out).to_contain_text("301 in Yellow Block is now called YELLOW-301")
    # One sheet for each building, and a list that says the building nowhere.
    page.select_option('#sourceWhere [name="what"]', "ROOMS")
    sheet = [["Room No", "Seats"], [101, 20], [103, 20]]
    page.set_input_files('#sourceWhere [name="file"]', _excel(("Red Block", sheet), ("Blue Block", sheet)))
    page.click("#btnFindData")
    expect(page.locator('#sourceColumns [name="table"] option:checked')).to_have_text("All 2 sheets together")
    page.get_by_role("button", name="Show what would happen").click()
    expect(out).to_contain_text("4 rooms to add")
    expect(out).to_contain_text("New buildings: Red Block, Blue Block.")
    page.select_option('#sourceColumns [name="table"]', "Blue Block")
    expect(page.locator('#wholeBuilding input')).to_have_value("Blue Block")
    page.fill('#wholeBuilding input', "Violet Block")
    page.get_by_role("button", name="Show what would happen").click()
    expect(out).to_contain_text("New buildings: Violet Block.")
    # A timetable says the building in its own column.
    page.select_option('#sourceWhere [name="what"]', "TIMETABLE")
    page.set_input_files('#sourceWhere [name="file"]', _excel(("Week", [["Subject", "Room No", "Block", "Day", "From", "To"], ["Weaving", 301, "Green", "Mon", "6:00", "7:00"], ["Dyeing", 301, "", "Mon", "6:00", "7:00"]])))
    page.click("#btnFindData")
    expect(page.locator('#sourceColumns [name="col_building"]')).to_have_value("Block")
    first, last = page.evaluate("() => [addDays(campusParts().date, 1), addDays(campusParts().date, 7)]")
    page.fill('#sourceColumns [name="first_day"]', first)
    page.fill('#sourceColumns [name="last_day"]', last)
    page.get_by_role("button", name="Show what would happen").click()
    expect(out).to_contain_text("1 class to add")
    expect(out).to_contain_text("301 is in more than one building: YELLOW-301 in Yellow Block, GREEN-301 in Green Block.")
    assert not w.errors, w.errors


def a_late_list_of_sources_leaves_the_form(browser: Browser) -> None:
    """Somebody already looks at a file when the list of connected places arrives. What was found stays, and can be used."""
    w = Window(browser, "institution-owner")
    page, held = w.page, []
    address = re.compile(r"/api/v1/sources/[^/?]+(\?|$)")
    page.route(address, lambda route: held.append(route))
    w.open("tab-scheduler")
    page.click('[data-view="import"]')
    page.select_option('#sourceWhere [name="what"]', "ROOMS")
    page.set_input_files('#sourceWhere [name="file"]', _excel(("Rooms", [["Room No.", "Block", "Floor", "Seating capacity"], ["Q-101", "Quiet Block", 1, 50]])))
    page.click("#btnFindData")
    expect(page.locator('#sourceColumns [name="table"]')).to_have_value("Rooms")
    assert held, "the page did not ask for the connected places"
    with page.expect_response(address):
        for route in held:
            route.continue_()
    page.unroute(address)
    page.wait_for_timeout(500)
    expect(page.locator("#sourceColumns")).to_be_visible()
    page.get_by_role("button", name="Show what would happen").click()
    expect(page.locator("#sourceOutput")).to_contain_text("1 room to add")
    assert not w.errors, w.errors


def own_data_is_found_and_brought_in(browser: Browser) -> None:
    w = Window(browser, "institution-owner")
    page = w.open("tab-scheduler")
    page.click('[data-view="import"]')
    book = _excel(
        ("Notes", [["Timetable of the college"], ["made by hand"]]),
        ("Rooms", [["Room No.", "Block", "Floor", "Seating capacity", "Caretaker name"], ["Z-101", "Zeta Block", "Ground", 50, "Mr. Patil"], ["Z-102", "Zeta Block", "1st", 30, "Mr. Patil"], ["A101", "Academic Block A", 1, 60, ""]]),
        ("B.Tech 4A", [["B.Tech CSE, 4A"], ["Day", "7:00-8:00", "8:00-9:00", "2:00-3:00"], ["Monday", "Compilers\nZ-101\nDr. Iyer", "Lunch", "Networks (Z-102)"], ["Friday", "", "Ethics Z-999", ""]]),
    )
    # First the rooms: the right sheet is chosen, and what looks personal is not even offered.
    page.select_option('#sourceWhere [name="what"]', "ROOMS")
    page.set_input_files('#sourceWhere [name="file"]', book)
    page.click("#btnFindData")
    expect(page.locator('#sourceColumns [name="table"]')).to_have_value("Rooms")
    expect(page.locator('#sourceColumns [name="col_code"]')).to_have_value("Room No.")
    page.get_by_role("button", name="Show what would happen").click()
    expect(page.locator("#sourceOutput")).to_contain_text("2 rooms to add")
    page.get_by_role("button", name="Import it", exact=True).click()
    expect(page.locator("#sourceOutput")).to_contain_text("Imported.")
    expect(page.locator("#sourceOutput")).to_contain_text("2 rooms added")
    # Then the timetable that somebody drew as a week. What was said about the rooms is gone.
    page.select_option('#sourceWhere [name="what"]', "TIMETABLE")
    expect(page.locator("#sourceWhere .form-msg")).to_have_count(0)
    page.set_input_files('#sourceWhere [name="file"]', book)
    page.click("#btnFindData")
    expect(page.locator('#sourceColumns [name="table"]')).to_have_value("B.Tech 4A")
    first, last = page.evaluate("() => [addDays(campusParts().date, 1), addDays(campusParts().date, 14)]")
    page.fill('#sourceColumns [name="first_day"]', first)
    page.fill('#sourceColumns [name="last_day"]', last)
    page.locator('#sourceColumns [name="col_teacher"]').uncheck()  # the admin does not want the names
    page.get_by_role("button", name="Show what would happen").click()
    out = page.locator("#sourceOutput")
    expect(out).to_contain_text("4 classes to add")
    expect(out).to_contain_text("read as afternoon")
    expect(out).to_contain_text("Compilers in Z-101, Monday 07:00 to 08:00, B.Tech 4A")
    expect(out).to_contain_text("Ethics")
    page.get_by_role("button", name="Import it", exact=True).click()
    expect(out).to_contain_text("4 classes added")
    assert "Dr. Iyer" not in page.content()
    taught = """async ([a, b]) => (await api(`/api/v1/scheduler/classes?${new URLSearchParams({ tenant_id: state.tenantId, start_time: `${a}T00:00`, end_time: `${b}T23:59` })}`))
        .classes.filter((c) => c.course_or_dept_code === "Compilers").flatMap((c) => c.teachers.map((t) => t.name))"""
    assert page.evaluate(taught, [first, last]) == [], "a name was read although the admin did not want it"
    # The same file again, now with who teaches.
    page.set_input_files('#sourceWhere [name="file"]', book)
    page.click("#btnFindData")
    page.fill('#sourceColumns [name="first_day"]', first)
    page.fill('#sourceColumns [name="last_day"]', last)
    page.locator('#sourceColumns [name="col_teacher"]').check()  # what the admin chose last time stays until they change it
    page.get_by_role("button", name="Show what would happen").click()
    page.get_by_role("button", name="Import it", exact=True).click()
    expect(out).to_contain_text("Imported.")
    assert set(page.evaluate(taught, [first, last])) == {"Dr. Iyer"}
    # One sheet for each section: all of them at once, and nobody else's classes are cancelled.
    week = lambda room, more: [["Day", "3:00-4:00", "4:00-5:00"], ["Tuesday", f"Networks {room}", "Seminar Z-101"], *more]  # noqa: E731
    page.select_option('#sourceWhere [name="kind"]', "FILE")
    page.set_input_files('#sourceWhere [name="file"]', _excel(("B.Tech 5A", week("Z-101", [])), ("B.Tech 5B", week("Z-102", [["Wednesday", "", "Yoga Z-999"]]))))
    page.click("#btnFindData")
    expect(page.locator('#sourceColumns [name="table"] option:checked')).to_have_text("All 2 sheets together")
    expect(page.locator("#sourceMeaning")).to_contain_text("B.Tech 5A, B.Tech 5B")
    page.fill('#sourceColumns [name="first_day"]', first)
    page.fill('#sourceColumns [name="last_day"]', last)
    page.get_by_role("button", name="Show what would happen").click()
    expect(out).to_contain_text("6 classes to add, 0 already there, 0 to cancel")
    expect(out).to_contain_text("B.Tech 5B: ")
    page.get_by_role("button", name="Import it", exact=True).click()
    expect(out).to_contain_text("6 classes added")
    # A newer list of 5B alone, in which its Networks is gone: that is said by name, and 5A keeps its own.
    page.set_input_files('#sourceWhere [name="file"]', _excel(("B.Tech 5B", [["Day", "3:00-4:00", "4:00-5:00"], ["Tuesday", "", "Seminar Z-101"], ["Friday", "Networks Z-102", ""]])))
    page.click("#btnFindData")
    page.fill('#sourceColumns [name="first_day"]', first)
    page.fill('#sourceColumns [name="last_day"]', last)
    page.get_by_role("button", name="Show what would happen").click()
    expect(out).to_contain_text("2 classes to add, 2 already there, 2 to cancel")
    expect(out).to_contain_text("Networks in Z-102, 2 times")
    # A database only the campus can reach.
    page.select_option('#sourceWhere [name="kind"]', "CAMPUS_PROGRAM")
    page.fill('#sourceWhere [name="name"]', "Our ERP")
    page.fill('#sourceWhere [name="first_day"]', first)
    page.fill('#sourceWhere [name="last_day"]', last)
    page.get_by_role("button", name="Prepare it").click()
    row = page.locator("#sourceList li", has_text="Our ERP")
    expect(row).to_contain_text("Waiting for its first data")
    with page.expect_download() as program:
        row.get_by_role("button", name="Save the program").click()
    assert program.value.suggested_filename == "omnispace_campus.py"
    # It sends its timetable, and later one that is empty: nothing is cancelled without a yes to exactly that.
    send = """async ([source, days]) => {
      const post = (path, body, more = {}) => fetch(path, { method: "POST", headers: { "Content-Type": "application/json", ...more }, body: JSON.stringify(body) }).then((r) => r.json());
      window.testKey ||= (await post(`/api/v1/connectors/${state.tenantId}/keys`, { label: "ERP", purpose: "lists" })).key;
      const lines = days ? [{ line: 1, course_code: "Robotics", room_code: "Z-101", day: days, start_time: "18:00", end_time: "19:00" }] : [];
      return (await post(`/api/v1/connectors/${state.tenantId}/source-lines`, { source_id: source, lines }, { "X-Connector-Key": window.testKey })).state;
    }"""
    source = row.locator("code").nth(2).inner_text()
    assert page.evaluate(send, [source, "Mon/Thu"]) == "OK"
    assert page.evaluate(send, [source, ""]) == "WAITING_FOR_YOU"
    page.click('[data-view="book"]')
    page.click('[data-view="import"]')
    expect(row).to_contain_text("Needs you")
    expect(row).to_contain_text("is empty now: all 4 coming classes")
    row.get_by_role("button", name="Look at it").click()
    dialog = page.locator("dialog.window")
    expect(dialog).to_contain_text("Cancel 4 classes?")
    expect(dialog).to_contain_text("Robotics in Z-101 (4 times)")
    dialog.get_by_role("button", name="Yes, take it over").click()
    expect(row).to_contain_text("Up to date")
    expect(row.get_by_role("button", name="Look at it")).to_have_count(0)
    row.get_by_role("button", name="Stop").click()
    page.locator("dialog").get_by_role("button", name="Stop it").click()
    expect(row).to_have_count(0)
    # A database that cannot be reached is explained, and nothing is saved.
    page.select_option('#sourceWhere [name="kind"]', "MYSQL")
    page.fill('#sourceWhere [name="host"]', "127.0.0.1")
    page.fill('#sourceWhere [name="database"]', "erp")
    page.fill('#sourceWhere [name="user"]', "reader")
    page.click("#btnFindData")
    expect(page.locator("#sourceWhere")).to_contain_text("is not allowed")
    w.errors = [e for e in w.errors if "/look" not in e]
    assert not w.errors, w.errors


def _students(count: int) -> str:
    names = ["Kabir Das", "Nisha Paul", "Dev Nair", "Zoya Khan", "Ravi Menon", "Meenal Joshi", "Arjun Pillai", "Sara Thomas"]
    lines = [f"{n + 1},22CS{n + 1:03d},{names[n % 8]}{'' if n < 8 else f' {n}'},{'student@test.invalid' if n == 0 else ''},98765432{n:02d},{'CSE 4A' if n < count else 'CSE 4B'}" for n in range(count + 3)]
    return "\n".join(["Sr,Enrollment No,Name of the Student,Email ID,Mobile,Section", *lines])


def settings_that_arrive_late_undo_nothing(browser: Browser) -> None:
    """Somebody ticks a box before the settings have arrived, or while the page draws itself again. The tick stays."""
    w = Window(browser, "institution-owner")
    page, held = w.page, []
    address = re.compile(r"/api/v1/attendance/[^/]+/settings")
    page.route(address, lambda route: held.append(route))
    w.open("tab-attendance")
    page.evaluate("() => actions.attendanceView({ view: 'settings' }) && undefined")
    form = page.locator("#attendanceSettings")
    expect(form).to_be_visible()
    box = form.locator('[name="by_itself"]')
    box.check()
    for route in held:
        route.continue_()
    page.unroute(address)
    expect(form.locator('[name="enough"]')).not_to_have_value("")
    expect(box).to_be_checked()
    page.evaluate("async () => { await refreshState(); }")
    page.wait_for_timeout(500)
    expect(box).to_be_checked()
    page.evaluate("() => actions.attendanceView({ view: 'settings' }) && undefined")  # opened anew without saving: as it is stored
    expect(box).not_to_be_checked()
    assert not w.errors, w.errors


def attendance_from_the_list_to_the_report(browser: Browser) -> None:
    # Off: nobody but the admin even sees the section.
    owner, teacher = Window(browser, "institution-owner"), Window(browser, "teacher", PHONE)
    assert "tab-attendance" in owner.sections() and "tab-attendance" not in teacher.sections()
    page = owner.open("tab-attendance")
    expect(page.locator("#attendanceSettings")).to_be_visible()
    page.check('#attendanceSettings [name="students"]')
    page.check('#attendanceSettings [name="staff"]')
    page.locator("#attendanceSettings").get_by_role("button", name="Save").click()
    # The list of the whole department in one file.
    page.click('[data-view="groups"]')
    out = page.locator("#studentsOutput")
    page.set_input_files('#studentsForm [name="file"]', {"name": "one.csv", "mimeType": "text/csv", "buffer": b"Roll No,Name\n1,Asha Verma"})  # it does not say which group
    page.click("#studentsForm button[type=submit]")
    expect(out).to_contain_text("does not say which group")
    expect(page.locator("#btnSaveStudents")).to_be_hidden()
    page.set_input_files('#studentsForm [name="file"]', {"name": "students.csv", "mimeType": "text/csv", "buffer": _students(12).encode()})
    page.click("#studentsForm button[type=submit]")
    expect(out).to_contain_text("15 students in 2 groups")
    page.fill('#studentsForm [name="group"]', "CSE 9Z")  # another group: what was found is not true any more
    expect(out).to_be_hidden()
    expect(page.locator("#btnSaveStudents")).to_be_hidden()
    page.fill('#studentsForm [name="group"]', "")
    page.click("#studentsForm button[type=submit]")
    expect(out).to_contain_text("15 students in 2 groups")
    assert "98765432" not in page.content()
    page.click("#btnSaveStudents")
    expect(page.locator("#groupList")).to_contain_text("CSE 4A")
    # A class that is on now, and the group gets its course.
    room = page.evaluate("() => state.data.spaces.find((s) => s.live_state === 'AVAILABLE').space_id")
    title = page.evaluate("""async (space) => { const now = campusParts().time; const later = campusParts(new Date(Date.now() + 40 * 6e4));
        await send("POST", "/api/v1/scheduler/book", { space_id: space, course_code: "Compilers", title: "Compilers", min_capacity: 12, start_time: null, end_time: null, preferred_space_id: space, priority_weight: 50 }); return "Compilers"; }""", room)
    page.locator("#groupList li", has_text="CSE 4A").get_by_role("button", name="Courses").click()
    page.locator(".course-line input").first.fill(title)
    page.locator(".course-line select").first.select_option(label="Meera Iyer")
    page.locator("dialog").get_by_role("button", name="Save").click()
    expect(page.locator("#groupList li", has_text="CSE 4A")).to_contain_text("Compilers (Meera Iyer)")
    # The teacher on a phone: here, then the class.
    teacher.page.reload()
    phone = teacher.open("tab-attendance")
    phone.get_by_role("button", name="I am here").click()
    expect(phone.locator("#hereState")).to_have_text("Here")
    phone.get_by_role("button", name="Take attendance").click()
    expect(phone.locator("#classList li")).to_have_count(12)
    phone.locator("#classList li", has_text="22CS002").get_by_role("button", name="Absent").click()
    phone.locator("#classList li", has_text="22CS003").get_by_role("button", name="Late").click()
    expect(phone.locator("#classCounts")).to_have_text("10 present, 1 late, 1 absent")
    assert phone.evaluate("() => document.documentElement.scrollWidth <= innerWidth"), "too wide"
    phone.locator("#classForm button[type=submit]").click()
    expect(phone.locator("#attendanceClasses")).to_contain_text("11 of 12 present")
    # Then a correction in words. Nothing is saved before "yes".
    phone = teacher.open("tab-ai")
    phone.fill("#chatPrompt", "roll number 5 is absent too")
    phone.press("#chatPrompt", "Enter")
    expect(phone.locator("#chatHistory")).to_contain_text("Save it?")
    expect(phone.locator("#chatHistory")).to_contain_text("Ravi Menon")
    phone.fill("#chatPrompt", "yes")
    phone.press("#chatPrompt", "Enter")
    expect(phone.locator("#chatHistory")).to_contain_text("Saved: Compilers, CSE 4A, 9 present, 1 late, 2 absent.")
    # A lecture for two groups together: one after the other, and the list says which one is still missing.
    page.evaluate("""async (room) => { const day = campusParts().date;
        const line = (group) => `Combined lecture,${room},${day},00:01,23:59,${group}`;
        await send("POST", "/api/v1/etl/sanitize-csv", { csv_text: ["course_code,room_code,date,start_time,end_time,group,day", line("CSE 4A") + ",", line("CSE 4B") + ","].join("\\n"), first_day: day, last_day: day, apply: true }); }""",
        page.evaluate("(id) => state.data.spaces.find((s) => s.space_id === id).code", room))
    phone = teacher.open("tab-attendance")
    phone.locator("#attendanceClasses summary").click()
    combined = phone.locator("#attendanceClasses li", has_text="Combined lecture")
    expect(combined).to_contain_text("2 groups")
    combined.get_by_role("button", name="Take attendance").click()
    expect(phone.locator("#classTitle")).to_have_text("Combined lecture, CSE 4A")
    phone.locator("#classForm button[type=submit]").click()
    expect(phone.locator("#classTitle")).to_have_text("Combined lecture, CSE 4B")
    # The save and every live update draw the section again. Only the open class may be seen then, not the list above it.
    phone.evaluate("async () => { await refreshState(); await refreshState(); }")
    phone.wait_for_timeout(500)
    expect(phone.locator("#classCard")).to_be_visible()
    expect(phone.locator("#classesCard")).to_be_hidden()
    expect(phone.locator("#hereCard")).to_be_hidden()
    expect(phone.locator("#classGroups")).to_contain_text("CSE 4A ✓")
    phone.get_by_role("button", name="Back to all classes").click()
    expect(phone.locator("#attendanceClasses details")).to_have_attribute("open", "")  # as the teacher left it
    expect(combined).to_contain_text("CSE 4B not taken yet")
    combined.get_by_role("button", name="Take attendance").click()
    expect(phone.locator("#classTitle")).to_have_text("Combined lecture, CSE 4B")
    phone.locator("#classForm button[type=submit]").click()
    phone.locator("#attendanceClasses summary").click()
    expect(combined).to_contain_text("15 of 15 present")
    # The student sees only their own.
    student = Window(browser, "student", PHONE)
    seen = student.open("tab-attendance")
    expect(seen.locator("#myAttendance")).to_contain_text("100%")
    assert "Nisha" not in seen.content()
    # What is worth a look: two were absent in the only class of this course.
    page.click('[data-view="insights"]')
    expect(page.locator("#insightList")).to_contain_text("Below 75% in a course")
    expect(page.locator("#insightList")).to_contain_text(re.compile("without a break bring them to 75%|not enough for 75%"))  # depends on how many classes are left in the calendar
    # The admin: who is here, and the report.
    page.click('[data-view="staff"]')
    expect(page.locator("#staffList li", has_text="Meera Iyer")).to_contain_text("Here")
    page.click('[data-view="reports"]')
    expect(page.locator("#reportTable")).to_contain_text("2 students below 75%")
    with page.expect_download() as saved:
        page.get_by_role("button", name="Save the percentages").click()
    assert "22CS002" in Path(saved.value.path()).read_text()
    manager = Window(browser, "manager")
    office = manager.open("tab-attendance")
    office.click('[data-view="staff"]')
    expect(office.locator("#staffList")).to_contain_text("Meera Iyer")
    assert not office.locator('[data-view="reports"]').is_visible()
    # And off again: everything is gone.
    page.click('#attendanceViews [data-view="settings"]')
    page.get_by_role("button", name="Delete all attendance data").click()
    page.locator("dialog").get_by_role("button", name="Delete everything").click()
    expect(page.locator('#attendanceSettings [name="students"]')).not_to_be_checked()
    for w in (owner, teacher, student, manager):
        assert not w.errors, w.errors


def parts_plan_and_look(browser: Browser) -> None:
    owner = Window(browser, "institution-owner")
    page = owner.open("tab-devops")
    boxes = page.locator("#partsList input")
    expect(boxes).to_have_count(11)
    try:
        for n in range(11):
            boxes.nth(n).uncheck()
        page.locator("#partsForm [type=submit]").click()
        expect(page.locator('#phaseTabs [data-tab="tab-exams"]')).to_be_hidden()
        # With everything switched off no screen asks for what is not there.
        refused = []
        page.on("response", lambda r: refused.append(f"{r.status} {r.url}") if r.status >= 400 else None)
        page.reload()
        page.wait_for_function("() => typeof state !== 'undefined' && state.data")
        for tab in page.locator("#phaseTabs .tab:not(.hidden)").evaluate_all("(all) => all.map((t) => t.dataset.tab)"):
            page.evaluate("(t) => openSection(t)", tab)
            page.wait_for_load_state("networkidle")
        assert not refused, refused
        assert not page.evaluate("() => may('chat')")
    finally:
        assert page.evaluate("async () => { await send('PUT', `/api/v1/institution/${here()}/parts`, { parts_off: [] }); await refreshState(); return may('chat'); }")
    page = owner.open("tab-org-vault")
    png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")
    page.set_input_files('#lookForm [name="logo"]', {"name": "logo.png", "mimeType": "image/png", "buffer": png})
    page.fill('#lookForm [name="colour"]', "#7a1fa2")
    page.locator("#lookForm [type=submit]").click()
    expect(page.locator("#tenantLogo")).to_be_visible()
    page.reload()
    page.wait_for_function("() => document.documentElement.style.getPropertyValue('--primary') === '#7a1fa2'")
    page = owner.open("tab-org-vault")
    page.get_by_role("button", name="Back to the look of OmniSpace").click()
    expect(page.locator("#tenantLogo")).to_be_hidden()
    # The platform owner sets a plan, and the institution sees it.
    platform = Window(browser, "platform-owner").open("tab-governance")
    tenant = page.evaluate("() => here()")
    platform.locator(f'[data-act="institutionPlan"][data-id="{tenant}"]').click()
    form = platform.locator("dialog.window form")
    form.locator('[name="name"]').fill("Campus")
    form.locator('[name="most_rooms"]').fill("5000")
    form.get_by_role("button", name="Save the plan").click()
    expect(platform.locator("dialog.window")).to_have_count(0)
    page = owner.open("tab-devops")
    expect(page.locator("#planUsed")).to_contain_text("of 5,000")


def tasks_of_several_steps(browser: Browser) -> None:
    owner = Window(browser, "institution-owner")
    # The assistant offers a task, a button starts it, and nothing is on the campus before the yes.
    page = owner.open("tab-ai")
    page.fill("#chatPrompt", "Create a new academic building called Banyan Block with two floors and 3 classrooms for 40 students on each floor")
    page.press("#chatPrompt", "Enter")
    page.get_by_role("button", name="Start the task").click()
    card = page.locator("#taskList section").first
    expect(card).to_contain_text("Needs a yes", timeout=20000)
    expect(card).to_contain_text("seats for 240 people")
    assert not page.evaluate("async () => (await api(`/api/v1/state?tenant_id=${here()}`)).buildings.some((b) => b.name === 'Banyan Block')")
    card.get_by_role("button", name="Yes, do it").click()
    page.locator("dialog [data-yes]").click()
    expect(card).to_contain_text("The building is on the campus")
    page.wait_for_function("() => state.data.buildings.some((b) => b.name === 'Banyan Block')")
    # The answer gets lost on the way: sending the same again makes no second task.
    count = "async () => (await api(`/api/v1/tasks/${here()}`)).tasks.length"
    before = page.evaluate(count)
    lost = []

    def lose(route) -> None:
        if route.request.method == "POST" and not lost:
            lost.append(route.fetch().status)
            route.abort()
        else:
            route.continue_()
    page.context.route("**/api/v1/tasks/*", lose)
    page.fill('#taskForm [name="text"]', "Generate an institutional performance report")
    page.get_by_role("button", name="Start", exact=True).click()
    page.wait_for_timeout(800)
    assert lost == [200] and page.input_value('#taskForm [name="text"]'), lost
    page.get_by_role("button", name="Start", exact=True).click()
    expect(page.locator("#taskList section").first).to_contain_text("Done", timeout=20000)
    page.context.unroute("**/api/v1/tasks/*")
    assert page.evaluate(count) == before + 1
    owner.errors.clear()
    # Something is missing, so it asks.
    page.fill('#taskForm [name="text"]', "Allocate classrooms for 60 students")
    page.get_by_role("button", name="Start", exact=True).click()
    card = page.locator("#taskList section").first
    expect(card).to_contain_text("Needs an answer from you")
    card.locator('[name="day"]').fill(page.evaluate("() => addDays(campusParts().date, 40)"))
    card.locator('[name="start"]').fill("06:00")
    card.locator('[name="end"]').fill("07:00")
    card.get_by_role("button", name="Go on").click()
    expect(card).to_contain_text("Needs a yes", timeout=20000)
    card.get_by_role("button", name="No, only keep the draft").click()
    expect(card).to_contain_text("It was not put into effect")
    # A report, on a phone too.
    page.fill('#taskForm [name="text"]', "Generate an institutional performance report")
    page.get_by_role("button", name="Start", exact=True).click()
    card = page.locator("#taskList section").first
    expect(card).to_contain_text("Every number is counted", timeout=20000)
    page.set_viewport_size(PHONE)
    assert page.evaluate("() => document.documentElement.scrollWidth <= innerWidth"), "too wide"
    page.set_viewport_size(LAPTOP)


def looking_ahead_and_what_if(browser: Browser) -> None:
    m = Window(browser, "manager")
    # A server that was started a minute ago has no past weeks, so they are given here; what is counted below is real.
    page = m.page
    from_day = lambda n: str(date(2026, 9, 7) + timedelta(weeks=n))  # noqa: E731
    past = [212, 220, 218, 231, 226, 235, 229, 240, 238, 244, 239, 246]
    sys.path.insert(0, str(ROOT))
    from backend.forecast import forecast

    comes = forecast(past, 6, 0, 0)
    comes["points"] = [{"from": from_day(len(past) + n), "booked": 250 if n < 2 else None, **p} for n, p in enumerate(comes["points"])]
    page.context.route("**/api/v1/foresight/*?*", lambda route: route.fulfill(json={
        "measure": "hours", "title": "Booked hours", "scope": "", "rooms": 40, "points": [{"from": from_day(n), "value": v} for n, v in enumerate(past)], "forecast": comes,
        "word": {"checked": 8, "held": 3, "enough": True, "drifted": True, "weeks": []}, "scopes": [{"id": "", "name": "The whole campus"}]}))
    m.open("tab-foresight")
    expect(page.locator("#aheadText")).to_contain_text("The next weeks: probably")
    expect(page.locator("#aheadChart .band")).to_have_count(1)
    expect(page.locator("#aheadWord")).to_contain_text("Do not trust this forecast")
    # An ordinary room, whichever is free now: a class in a computer lab needs another lab, and the rooms that are added below are none
    page.evaluate("""async () => { const day = addDays(campusParts().date, 7); const room = state.data.spaces.filter((s) => s.live_state === "AVAILABLE" && ["lecture_hall", "classroom", "seminar_room"].includes(s.type)).sort((a, b) => b.capacity - a.capacity)[0];
        await send("POST", "/api/v1/etl/sanitize-csv", { csv_text: `course_code,room_code,date,start_time,end_time,enrolled,day\nHydraulics,${room.code},${day},06:00,06:50,${room.capacity},`, first_day: day, last_day: day, apply: true }); }""")
    page.fill('#whatIfForm [name="more_students"]', "250")
    page.get_by_role("button", name="Count", exact=True).click()
    expect(page.locator("#whatIfOutput")).to_contain_text("would find no room")
    expect(page.locator("#whatIfOutput")).to_contain_text("Rooms that are missing")
    page.fill('#whatIfForm [name="count"]', "60")
    page.fill('#whatIfForm [name="seats"]', "5000")
    page.get_by_role("button", name="Count", exact=True).click()
    expect(page.locator("#whatIfOutput")).to_contain_text("classes would find a room")


def a_code_in_class_a_correction_and_a_forecast(browser: Browser) -> None:
    owner, s = Window(browser, "institution-owner"), Window(browser, "student", PHONE)
    page = owner.open("tab-attendance")
    # Two classes that are on now. In one of them the student was marked absent.
    page.evaluate("""async () => {
        const at = (rest) => `/api/v1/attendance/${here()}${rest}`;
        await send("PUT", at("/settings"), { students: true, staff: true });
        const students = ["Roll,Name,Email", ...Array.from({ length: 10 }, (_, n) => `77X${n},Student ${n},${n ? "" : "student@test.invalid"}`)].join("\\n");
        await send("POST", at("/students"), { file_name: "s.csv", file_base64: btoa(students), group: "Bio 1", apply: true });
        const g = (await api(at("/groups"))).groups.find((x) => x.name === "Bio 1");
        await send("PUT", at(`/groups/${g.group_id}`), { name: "Bio 1", department: "Life sciences", courses: [{ course: "Botany", teacher: "" }, { course: "Zoology", teacher: "" }] });
        const today = campusParts().date;
        const rooms = state.data.spaces.filter((x) => x.live_state === "AVAILABLE").slice(-2).map((x) => x.code);
        const lines = ["course_code,room_code,date,start_time,end_time,group,day", ...["Botany", "Zoology"].map((c, n) => `${c},${rooms[n]},${today},00:01,23:59,Bio 1,`)];
        await send("POST", "/api/v1/etl/sanitize-csv", { csv_text: lines.join("\\n"), first_day: today, last_day: today, apply: true });
        const zoology = (await api(at("/today"))).classes.find((x) => x.course === "Zoology");
        await send("PUT", at(`/classes/${encodeURIComponent(zoology.event_id)}`), { group_id: g.group_id, marks: { "77X0": "A" }, rest: "P" });
        await refreshState(); }""")
    page.locator('#attendanceViews [data-view="today"]').click()
    page.locator("#attendanceClasses li", has_text="Botany").get_by_role("button", name="Take attendance").click()
    page.get_by_role("button", name="Let students check in with a code").click()
    expect(page.locator("#codeCount")).to_have_text("0 of 10 have checked in")
    link = page.locator("#codePicture").get_attribute("data-link")
    # The student's phone opens the address in the code.
    phone = s.page
    phone.goto(link)
    expect(phone.locator("#toast")).to_contain_text("You are checked in: Botany")
    expect(page.locator("#codeCount")).to_have_text("1 of 10 have checked in", timeout=9000)
    page.locator("dialog").get_by_role("button", name="Stop and look at the list").click()
    expect(page.locator("#classInfo")).to_contain_text("from the code on the screen")
    page.locator("#classForm select").select_option("P")
    page.locator("#classForm button[type=submit]").click()
    # The student says that one class is wrong, and the admin corrects it.
    phone = s.open("tab-attendance")
    phone.get_by_text("My last classes").click()
    phone.locator("#myAttendance li", has_text="Absent").get_by_role("button", name="This is wrong").first.click()
    phone.locator("dialog").get_by_role("button", name="Ask my teacher").click()
    expect(phone.locator("#myAttendance")).to_contain_text("You asked")
    page.reload()
    page = owner.open("tab-attendance")
    expect(page.locator('[data-tab="tab-attendance"] .tab-count')).to_contain_text("1")
    expect(page.locator("#requestList")).to_contain_text('marked as absent, says "I was there"')
    page.locator("#requestList").get_by_role("button", name="Correct it").click()
    expect(page.locator("#requestsCard")).to_be_hidden()
    # A server that was started a minute ago has no past, so the numbers of the past weeks are given here; the forecast is the real one.
    sys.path.insert(0, str(ROOT))
    from backend.forecast import forecast

    past = [84, 82, 85, 80, 83, 81, 78, 82, 80, 77, 79, 78]
    day = lambda n: str(date(2026, 9, 7) + timedelta(weeks=n))  # noqa: E731
    comes = forecast(past, 4, 0, 0, 100)
    comes["points"] = [{"from": day(len(past) + n), **p} for n, p in enumerate(comes["points"])]
    page.context.route("**/over-time?*", lambda route: route.fulfill(json={
        "step": "week", "first": day(0), "last": "", "classes": 60, "percent": 80.8, "enough": 75, "points": [{"from": day(n), "classes": 5, "percent": v} for n, v in enumerate(past)], "forecast": comes}))
    page.locator('#attendanceViews [data-view="compare"]').click()
    page.select_option("#compareGroup", label="Bio 1")
    expect(page.locator("#forecastText")).to_contain_text("off by")
    expect(page.locator("#overTimeChart .band")).to_have_count(1)
    page.select_option('#compareForm [name="by"]', "department")
    expect(page.locator("#compareTable")).to_contain_text("Life sciences")


def own_storage_with_a_key_that_does_not_work(browser: Browser) -> None:
    """Section 3 of the live test: Gemini does not type into key fields. The key is invented."""
    w = Window(browser, "institution-owner")
    page = w.open("tab-devops")
    page.locator("summary", has_text="Connect your own storage").click()
    form = page.locator("#ovAddStorageForm")
    for name, value in (("name", "Test bucket"), ("bucket_or_container", "omnispace-invented-bucket"), ("region_or_acct", "ap-south-1"),
                        ("aws_access_key_id", "AKIAEXAMPLEEXAMPLE00"), ("aws_secret_access_key", "invented-and-of-no-use")):
        form.locator(f'[name="{name}"]').fill(value)
    form.get_by_role("button", name="Save the connection").click()
    row = page.locator("#ovStorageList li", has_text="Test bucket")
    expect(row).to_contain_text("Not tested")
    assert "invented-and-of-no-use" not in page.content() and "AKIAEXAMPLEEXAMPLE00" not in page.content()
    row.get_by_role("button", name="Keep a backup here every day").click()
    expect(page.locator("#toast")).to_contain_text(re.compile("does not answer|does not let OmniSpace write|does not accept the key"), timeout=60_000)
    expect(row).not_to_contain_text("Backup every day")
    row.get_by_role("button", name="Remove").click()
    page.locator("dialog").get_by_role("button", name="Remove", exact=True).click()
    expect(row).to_have_count(0)
    w.errors = [e for e in w.errors if "/backups" not in e]  # the refusal itself
    assert not w.errors, w.errors


def empty_rooms_are_freed_and_given_back(browser: Browser) -> None:
    owner = Window(browser, "institution-owner")
    page = owner.open("tab-wayfinding")
    page.select_option("#bldgModeSelect", "ACTIVE_RELEASE")
    page.get_by_role("button", name="Do the same in all buildings").click()
    page.locator("dialog").get_by_role("button", name="Yes, everywhere").click()
    expect(page.locator("#toast")).to_contain_text("Saved for")
    # Two classes that began a quarter of an hour ago. Meera Iyer teaches one of them. Sensors see nobody in both rooms.
    rooms = page.evaluate("""async () => {
      const [a, b] = state.data.spaces.filter((s) => s.live_state === "AVAILABLE" && s.type === "classroom").slice(0, 2);
      const stamp = (minutes) => new Date(Date.now() + minutes * 6e4).toISOString().replace(/[-:]|[.]\\d+/g, "");
      const event = (room, name) => ["BEGIN:VEVENT", `UID:${name}`, `DTSTART:${stamp(-17)}`, `DTEND:${stamp(20)}`, `SUMMARY:${name}`, `LOCATION:${room.code}`, "END:VEVENT"].join("\\n");
      const text = ["BEGIN:VCALENDAR", "VERSION:2.0", event(a, "Weaving"), event(b, "Pottery"), "END:VCALENDAR"].join("\\n");
      await send("POST", "/api/v1/connectors/calendar/ics-import", { ics_text: text });
      const at = (rest) => `/api/v1/attendance/${here()}${rest}`;
      await send("PUT", at("/settings"), { students: true });
      await send("POST", at("/groups"), { name: "Arts 1", courses: [{ course: "Pottery", teacher: "teacher@test.invalid" }] });
      for (const room of [a, b]) await api(`/test-sensor/${room.space_id}`, { method: "POST" });
      return [a, b].map((s) => s.code);
    }""")
    owner.open("tab-command").get_by_role("button", name="Find unused bookings").click()
    out = page.locator("#emptyRooms")
    expect(out.locator("h4", has_text="Freed now").locator("+ ul")).to_have_text(f"{rooms[0]}, Weaving")
    expect(out).not_to_contain_text("Pottery")  # its teacher is asked first
    # The teacher, on a phone: one class to answer for, and one room to take back.
    teacher = Window(browser, "teacher", PHONE)
    phone, notice = teacher.page, teacher.page.locator("#roomWishes")
    expect(notice).to_contain_text(f"Is your class in {rooms[1]}?")
    expect(notice).to_contain_text("Without an answer the room is given to others at")
    notice.get_by_role("button", name="We are here").click()
    expect(notice).not_to_contain_text("Is your class in")
    phone.evaluate("(code) => openRoom(state.data.spaces.find((s) => s.code === code).space_id)", rooms[0])
    expect(panel(phone)).to_contain_text("Nobody checked in to Weaving")
    phone.get_by_role("button", name="Weaving is here: give the room back").click()
    expect(panel(phone)).to_contain_text("In use")
    expect(panel(phone).locator("dl")).to_contain_text("Weaving")
    page.evaluate("async () => { await api(`/api/v1/attendance/${here()}/everything`, { method: 'DELETE' }); await send('PUT', '/api/v1/buildings/empty-rooms', { operational_mode: 'SHADOW_RECOMMEND' }); }")
    for w in (owner, teacher):
        assert not w.errors, w.errors


def student_reports_a_fault_and_staff_repair_it(browser: Browser) -> None:
    w = Window(browser, "student")
    code = w.page.locator("#roomMap").locator(".room.BOOKED, .room.GHOST_CANDIDATE").locator("strong").first.inner_text()
    w.page.fill("#roomSearch", code)
    w.page.locator("#roomMap .room").first.click()
    panel(w.page).get_by_role("button", name="Report a fault").click()
    w.page.fill("dialog textarea", "The window does not close")
    w.page.get_by_role("button", name="Report the fault").click()
    expect(w.page.locator("#toast")).to_contain_text("should be repaired by")
    expect(panel(w.page)).to_contain_text("Booked")  # reporting does not close or free the room
    assert not w.errors, w.errors
    m = Window(browser, "manager")
    page = m.open("tab-assets")
    ticket = page.locator("#workOrderList > li", has_text="The window does not close")
    expect(ticket.locator(".badge").first).to_contain_text(re.compile("^(Due|Late by)"))
    expect(ticket).to_contain_text("Normal")
    ticket.get_by_role("button", name="Take it on").click()
    expect(ticket).to_contain_text("taken on by")
    ticket.get_by_role("button", name="Repaired").click()
    page.get_by_role("button", name="Yes, it is repaired").click()
    expect(ticket).to_have_count(0)
    page.click('#repairFilter [data-open="false"]')
    expect(ticket).to_have_count(1)
    assert not m.errors, m.errors


def buildings_and_rooms_are_changed_and_deleted(browser: Browser) -> None:
    w = Window(browser, "institution-owner")
    page = w.open("tab-wayfinding")
    box = page.locator("#wayfindingMetaBox")
    expect(box).to_contain_text("Not entered yet")
    expect(box).to_contain_text("There is no map position")  # nothing is invented
    expect(box.locator("a")).to_have_count(0)
    page.click('#tab-wayfinding [data-act="addBuilding"]')
    page.fill('dialog [name="name"]', "Sports Hall")
    page.fill('dialog [name="position"]', "23.0300, 72.5800")
    page.fill('dialog [name="entrance_landmark"]', "Blue doors")
    page.get_by_role("button", name="Add the building").click()
    expect(page.locator("#wayfindingBldgTitle")).to_have_text("Sports Hall")
    expect(box).to_contain_text("Blue doors")
    expect(box.locator("a").first).to_have_attribute("href", re.compile("23.03"))
    expect(page.locator("#noBuildingPlan")).to_contain_text("walk in it in 3D")  # and where that begins
    page.locator("#noBuildingPlan").get_by_role("button", name="Plan a building").click()
    expect(page.locator("#tab-building-plans")).to_be_visible()
    page = w.open("tab-wayfinding")
    expect(page.locator("#wayfindingBldgTitle")).to_have_text("Sports Hall")
    page.click('#tab-wayfinding [data-act="addRoom"]')
    page.fill('dialog [name="code"]', "SH1")
    page.fill('dialog [name="name"]', "Main court")
    page.get_by_role("button", name="Add the room").click()
    expect(page.locator("#corridorMap")).to_contain_text("SH1")
    page.get_by_role("button", name="Change SH1").click()
    page.fill('dialog [name="capacity"]', "75")
    page.get_by_role("button", name="Save", exact=True).click()
    expect(page.locator("#manageBuilding")).to_contain_text("75")
    page.get_by_role("button", name="Delete Sports Hall").click()
    page.get_by_role("button", name="Delete the building").click()
    expect(page.locator("#toast")).to_contain_text("still has 1 room")
    page.get_by_role("button", name="Delete SH1").click()
    page.get_by_role("button", name="Delete the room").click()
    expect(page.locator("#corridorMap")).not_to_contain_text("SH1")
    page.get_by_role("button", name="Delete Sports Hall").click()
    page.get_by_role("button", name="Delete the building").click()
    expect(page.locator("#wayfindingBuildingStrip")).not_to_contain_text("Sports Hall")


def another_building_is_never_mixed_with_the_last(browser: Browser) -> None:
    """On a slow connection the last building must not look like the chosen one, or the wrong room is opened. What is late for the last one changes nothing."""
    w = Window(browser, "teacher")
    page = w.open("tab-wayfinding")
    cards, rooms, card = page.locator("#wayfindingBuildingStrip .bldg-card"), page.locator("#corridorMap .room"), page.locator("#buildingCard")
    expect(rooms.first).to_be_visible()
    expect(card).to_have_attribute("aria-busy", "false")
    first, second = (cards.nth(n).locator("strong").inner_text() for n in (0, 1))
    here, there = page.evaluate("() => state.data.buildings.filter((b) => state.data.spaces.some((s) => s.building_id === b.building_id)).slice(0, 2).map((b) => b.building_id)")
    title = page.locator("#wayfindingBldgTitle")
    expect(title).to_have_text(first)
    for part in ("wayfinding", "model"):  # either of the two answers is late
        held: list = []
        address = re.compile(rf"/buildings/{there}/{part}\?")
        page.route(address, held.append)
        cards.nth(1).click()
        expect(title).to_have_text(f"{second}, one moment …")
        expect(card).to_have_attribute("aria-busy", "true")
        assert card.evaluate("(e) => e.inert"), "a room of the last building can still be tapped"
        for _ in range(50):
            if held:
                break
            page.wait_for_timeout(100)
        cards.nth(0).click()  # back again, before the answer
        expect(title).to_have_text(first)
        expect(card).to_have_attribute("aria-busy", "false")
        before = rooms.first.inner_text()
        with page.expect_response(address):
            held[0].continue_()
        page.wait_for_timeout(400)
        expect(title).to_have_text(first)
        assert rooms.first.inner_text() == before
        assert page.evaluate("() => $('wayTo').options.length") > 0
        page.unroute(address)
        cards.nth(1).click()
        expect(title).to_have_text(second)
        rooms.first.click()
        room = page.locator('dialog.window [data-act="openRoom"]').get_attribute("data-id")
        assert page.evaluate("(id) => roomById(id).building_id", room) == there
        page.locator("dialog.window").get_by_role("button", name="Close").click()
        cards.nth(0).click()
        expect(title).to_have_text(first)
    assert here != there and not w.errors, w.errors


def places_are_added_found_and_booked(browser: Browser) -> None:
    """The admin adds a sports complex with courts and a parking place in one form each; a student finds them, and a teacher books a court."""
    owner = Window(browser, "institution-owner")
    page = owner.open("tab-wayfinding")
    page.click('#tab-wayfinding [data-act="addPlace"]')
    form = page.locator("dialog form")
    form.locator('[name="kind"]').select_option(label="Parking")
    expect(form.locator("[data-units]")).to_be_hidden()  # nothing to book there
    expect(form.locator("[data-floors]")).to_be_hidden()
    expect(form).to_contain_text("For how many parking places?")
    form.locator('[name="kind"]').select_option(label="Something else")
    expect(form.locator('[name="kind_name"]')).to_be_visible()
    form.locator('[name="kind"]').select_option(label="Sports complex")
    form.locator('[name="name"]').fill("Tagore Sports Complex")
    form.locator('[name="units"]').fill("2")
    form.locator('[name="opens"]').fill("00:00")
    form.locator('[name="closes"]').fill("00:00")
    form.locator('[name="position"]').fill("23.0310, 72.5810")
    page.get_by_role("button", name="Add the place").click()
    expect(page.locator("#wayfindingBldgTitle")).to_have_text("Tagore Sports Complex")
    expect(page.locator("#wayfindingMetaBox")).to_contain_text("every day, day and night")
    expect(page.locator("#wayfindingMetaBox")).to_contain_text("Open now")
    expect(page.locator("#corridorMap .room")).to_have_count(2)
    page.click('#tab-wayfinding [data-act="addPlace"]')
    form = page.locator("dialog form")
    form.locator('[name="kind"]').select_option(label="Parking")
    form.locator('[name="name"]').fill("North Gate Parking")
    form.locator('[name="holds"]').fill("80")
    page.get_by_role("button", name="Add the place").click()
    expect(page.locator("#wayfindingBldgTitle")).to_have_text("North Gate Parking")
    expect(page.locator("#wayInsideCard")).to_be_hidden()
    expect(page.locator("#roomsHere")).to_be_hidden()
    page.get_by_role("button", name="Change North Gate Parking").click()
    page.locator('dialog [name="holds"]').fill("90")
    page.get_by_role("button", name="Save", exact=True).click()
    expect(page.locator("#wayfindingMetaBox")).to_contain_text("for 90 parking places")

    student = Window(browser, "student")
    page = student.open("tab-wayfinding")
    expect(page.locator('#tab-wayfinding [data-act="addPlace"]')).to_be_hidden()
    page.fill("#wayfindingRoomSearch", "sports")
    page.locator("#wayfindingRoomResults li", has_text="Tagore Sports Complex").first.get_by_role("button", name="Show it").click()
    expect(page.locator("#wayfindingMetaBox a").first).to_have_attribute("href", re.compile("23.031"))
    assert "Parking" in page.evaluate("() => api('/api/v1/copilot/chat', { method: 'POST', body: JSON.stringify({ tenant_id: state.tenantId, role: '', prompt: 'Where can I park?' }) }).then((r) => r.response)")

    teacher = Window(browser, "teacher")
    page = teacher.open("tab-wayfinding")
    page.locator("#placeStrip button", has_text="Tagore Sports Complex").click()
    page.locator("#corridorMap .room").first.click()
    page.get_by_role("button", name="See when it is free").click()
    expect(page.locator("#roomInspector")).to_contain_text("Court 1")

    # A visitor parks there, from the request to the way out.
    page = owner.open("tab-vertical-ops")
    page.fill('#voGatepassForm [name="visitor_label"]', "Dr. Driver")
    page.select_option("#passParking", label="North Gate Parking (90 free)")
    page.get_by_role("button", name="Ask for the pass").click()
    row = page.locator("#voGatepassList > li", has_text="Dr. Driver")
    expect(row).to_contain_text("parks at North Gate Parking")
    row.get_by_role("button", name="Approve").click()
    row.get_by_role("button", name="Check in").click()
    tile = page.locator("#voGateTelemetry .fact-tile", has_text="North Gate Parking")
    expect(tile).to_contain_text("1 of 90")
    row.get_by_role("button", name="Check out").click()
    expect(tile).to_contain_text("0 of 90")

    # Away again, so that the next check finds the institution as it was.
    page = owner.open("tab-wayfinding")
    page.locator("#placeStrip button", has_text="North Gate Parking").click()
    page.get_by_role("button", name="Delete North Gate Parking").click()
    page.get_by_role("button", name="Delete the place").click()
    expect(page.locator("#placeStrip")).not_to_contain_text("North Gate Parking")


def shifts_equipment_and_walking_times(browser: Browser) -> None:
    w = Window(browser, "manager")
    page = w.open("tab-assets")
    page.get_by_role("button", name="Add equipment").click()
    page.fill('dialog [name="name"]', "Epson projector")
    page.fill('dialog [name="used"]', "1950")
    page.get_by_role("button", name="Add it").click()
    line = page.locator("#assetList li", has_text="Epson projector")
    expect(line).to_contain_text("1950 of 2000 hours")
    line.get_by_role("button", name="Serviced").click()
    page.get_by_role("button", name="Yes, it was serviced").click()
    expect(line).to_contain_text(re.compile(r"(?<!\d)0 of 2000 hours"))
    line.get_by_role("button", name="Remove").click()
    page.get_by_role("button", name="Remove it").click()
    expect(page.locator("#assetList")).to_contain_text("Nothing yet")

    w.open("tab-vertical-ops")
    shift = page.locator("#voRosterBox tr", has_text="Night Operations")
    shift.get_by_role("button", name="Remove the shift").click()
    page.locator("dialog.window").get_by_role("button", name="Remove the shift").click()
    expect(shift).to_have_count(0)

    w.open("tab-wayfinding")
    page.get_by_role("button", name="Enter walking times to other buildings").click()
    page.locator('dialog input[type="number"]').first.fill("7")
    page.locator("dialog.window").get_by_role("button", name="Save").click()
    expect(page.locator("#wayfindingTransitList")).to_contain_text("about 7 minutes")
    assert not w.errors, w.errors
    w = Window(browser, "teacher")
    for section, name in (("tab-assets", "Add equipment"), ("tab-vertical-ops", "Remove the shift"), ("tab-wayfinding", "Enter walking times to other buildings")):
        expect(w.open(section).get_by_role("button", name=name)).to_have_count(0) if section == "tab-vertical-ops" else expect(w.page.get_by_role("button", name=name)).to_be_hidden()
    assert not w.errors, w.errors


def visitor_from_request_to_leaving(browser: Browser) -> None:
    t = Window(browser, "teacher")
    page = t.open("tab-vertical-ops")
    page.fill('#voGatepassForm [name="visitor_label"]', "Dr. Guest")
    expect(page.locator("#passGate option")).to_have_count(2)
    page.get_by_role("button", name="Ask for the pass").click()
    expect(page.locator("#voGatepassList")).to_contain_text("Dr. Guest")
    assert not t.errors, t.errors
    m = Window(browser, "manager")
    page = m.open("tab-vertical-ops")
    row = page.locator("#voGatepassList > li", has_text="Dr. Guest")
    row.get_by_role("button", name="Approve").click()
    row.get_by_role("button", name="Check in").click()
    expect(row).to_contain_text("Inside")
    expect(page.locator("#voGateTelemetry")).to_contain_text("1 of")
    row.get_by_role("button", name="Check out").click()
    expect(row).to_have_count(0)
    page.fill('#voGatepassForm [name="visitor_label"]', "Mr. Late")
    page.get_by_role("button", name="Ask for the pass").click()
    row = page.locator("#voGatepassList > li", has_text="Mr. Late")
    row.get_by_role("button", name="Take back").click()
    page.get_by_role("button", name="Take it back").click()
    expect(row).to_have_count(0)
    assert "UTC" not in page.locator("main").inner_text()
    assert not m.errors, m.errors


def advanced_tools_answer_in_words(browser: Browser) -> None:
    w = Window(browser, "institution-owner")
    page = w.open("tab-telemetry")
    page.fill('#sensorKeyForm [name="label"]', "Collector")
    page.get_by_role("button", name="Make a key").click()
    key = page.locator("dialog .secret").inner_text()
    assert len(key) > 20
    page.get_by_role("button", name="I have saved it").click()
    expect(page.locator("dialog.window")).to_have_count(0)
    expect(page.locator("#sensorKeys")).to_contain_text("Collector")
    assert key not in page.content(), "the key is shown once"
    page.get_by_role("button", name="Send the reading").click()
    expect(page.locator("#testReadingForm .form-msg")).to_contain_text("in use")
    page.locator("#sensorKeys li", has_text="Collector").get_by_role("button", name="End this key").click()
    page.get_by_role("button", name="End the key", exact=True).click()
    expect(page.locator("#sensorKeys")).not_to_contain_text("Collector")
    w.open("tab-devops")
    page.get_by_role("button", name="Send a test message").click()
    expect(page.locator("#s6NotifyOutput")).to_contain_text("No way to send messages")
    with page.expect_download() as file:
        page.get_by_role("button", name="Make the file").click()
    assert file.value.suggested_filename.startswith("omnispace-move-")
    expect(page.locator("#migrationOutput .secret")).to_be_visible()
    page.get_by_role("button", name="Show the report").click()
    expect(page.locator("#pilotOutput")).to_contain_text("No visits")
    for box in page.locator(".result:visible:not(#migrationOutput)").all():  # that one holds a command for the new server
        text = box.inner_text()
        assert not re.search(r"\[object|[{}\[\]]|\b[A-Z]+_[A-Z]+", text), f"raw data on the screen: {text[:200]}"
    assert not w.errors, w.errors


def admin_runs_the_institution(browser: Browser) -> None:
    w = Window(browser, "institution-owner")
    page = w.open("tab-governance")
    page.fill('#govAddOrgMemberForm [name="display_name"]', "Ravi Kumar")
    page.fill('#govAddOrgMemberForm [name="email"]', "ravi@test.invalid")
    page.get_by_role("button", name="Invite", exact=True).click()
    row = page.locator("#govOrgMembersList > li", has_text="Ravi Kumar")
    expect(row).to_contain_text("invited, has not signed in yet")
    row.locator("select").select_option(label="Teacher")
    page.get_by_role("button", name="Change the role").click()
    expect(page.locator(".toast")).to_contain_text("Ravi Kumar is now teacher")
    page.locator("#extraRoles > summary").click()
    page.get_by_role("button", name="Example: class representative").click()
    page.get_by_role("button", name="Make the role").click()
    expect(page.locator("#crRoleList")).to_contain_text("Class representative")
    page.select_option("#crAssignMemberSelect", label="Ravi Kumar")
    page.locator("#crAssignRoleCheckboxes").get_by_label("Class representative").check()
    page.get_by_role("button", name="Save for this person").click()
    expect(page.locator("#assignForm .form-msg")).to_contain_text("Saved for Ravi Kumar")
    page.get_by_text("Changes to roles").click()
    expect(page.locator("#crHistoryList")).to_contain_text("The extra roles of Ravi Kumar were set")
    assert not re.search(r"[A-Z]+_[A-Z]+|[a-z]+_[a-z]+", page.locator("#crHistoryList").inner_text() + page.locator("#govOrgActivityList").inner_text())
    row.get_by_role("button", name="Remove").click()
    page.get_by_role("button", name="Remove", exact=True).last.click()
    expect(row).to_have_count(0)

    w.open("tab-org-vault")
    page.get_by_text("Add a task").click()
    page.fill('#ovAddTaskForm [name="title"]', "Print the door codes")
    page.locator("#ovAddTaskForm button").click()
    expect(page.locator("#ovTasksList")).to_contain_text("Print the door codes")
    page.get_by_text("Add something to read").click()
    page.fill('#ovAddMaterialForm [name="title"]', "Lab rules")
    page.locator("#ovAddMaterialForm").get_by_label("Where the file is").select_option(label="With me")
    page.locator("#ovAddMaterialForm button").click()
    expect(page.locator("#ovMaterialsList > li", has_text="Lab rules")).to_contain_text("ask Asha Rao for it")
    page.get_by_text("Add a note").click()
    page.fill('#ovAddPersonalForm [name="title"]', "My idea")
    page.fill('#ovAddPersonalForm [name="content"]', "A second projector")
    page.locator("#ovAddPersonalForm button").click()
    expect(page.locator("#ovPersonalVaultList")).to_contain_text("A second projector")

    w.open("tab-ai")
    page.get_by_role("button", name="Open the overview").click()
    page.get_by_role("button", name="I understand, show the rooms").click()
    expect(page.locator("#triageOutput tbody tr")).to_have_count(len(page.request.get(f"{base}/api/v1/state?tenant_id=test-campus-university").json()["spaces"]))
    assert not w.errors, w.errors


def a_head_makes_roles_for_their_people(browser: Browser) -> None:
    """The admin makes a head of department in one form; the head makes a role for a student, and cannot give more than they have."""
    owner, head, student = Window(browser, "institution-owner"), Window(browser, "teacher-2"), Window(browser, "student-2")
    names = {w: w.page.evaluate("() => state.authUser.name") for w in (head, student)}
    page = owner.open("tab-governance")
    page.locator("#govOrgMembersList").locator("xpath=..").get_by_role("button", name="Your own roles").click()
    expect(page.locator("#crRoleName")).to_be_focused()
    page.fill("#crRoleName", "Head of department")
    for right in ("Make roles for their people", "Look after repairs"):
        page.locator("#crPermissionCategories").get_by_label(right, exact=True).check()
    page.locator("#crRolePeople").get_by_label(names[head]).check()
    page.get_by_role("button", name="Make the role").click()
    expect(page.locator("#crRoleForm .form-msg")).to_contain_text("The role Head of department is saved. 1 person has it now.")
    page.locator("#crSeveral > summary").click()
    page.select_option("#crSeveralBoss", label=names[head])
    page.locator("#crSeveralPeople").get_by_label(names[student]).check()
    page.locator("#severalForm").get_by_role("button", name="Save").click()
    expect(page.locator("#severalForm .form-msg")).to_contain_text(f"1 person is in the charge of {names[head]} now.")
    expect(page.locator("#crSeveralPeople label", has_text=names[student])).to_contain_text(f"now: {names[head]}")

    head.page.reload()
    head.page.wait_for_function("() => state.data")
    page = head.open("tab-governance")
    expect(page.locator("#govAddOrgMemberForm")).to_be_hidden()  # no right to invite
    expect(page.locator("#crRoleName")).to_be_visible()  # it is open already: there is nothing else here for them
    expect(page.locator("#crRolePeople label")).to_have_count(1)
    expect(page.locator("#crPermissionCategories").get_by_label("Change buildings and rooms", exact=True)).to_be_disabled()
    expect(page.locator("#crPermissionCategories")).to_contain_text("You may not do all of this yourself, so you cannot give it.")
    page.fill("#crRoleName", "Lab helper")
    page.locator("#crPermissionCategories").get_by_label("Look after repairs", exact=True).check()
    page.locator("#crRolePeople input").check()
    page.get_by_role("button", name="Make the role").click()
    expect(page.locator("#crRoleForm .form-msg")).to_contain_text("The role Lab helper is saved. 1 person has it now.")
    expect(page.locator("#crRoleList")).to_contain_text("in the charge of you")
    expect(page.locator("#crRoleList")).not_to_contain_text("Head of department")
    student.page.reload()
    student.page.wait_for_function("() => state.data")
    assert student.page.evaluate("() => may('repairs')"), "the student may look after repairs now"

    # Two windows with the same role: the second one is told, and wipes nothing out.
    second = Window(browser, "institution-owner")
    late = second.open("tab-governance")
    late.locator("#extraRoles > summary").click()
    late.locator("#crRoleList li", has_text="Head of department").get_by_role("button", name="Change").click()
    page = owner.open("tab-governance")
    page.locator("#crRoleList li", has_text="Head of department").get_by_role("button", name="Change").click()
    page.locator("#crMore > summary").click()
    page.fill("#crRoleDesc", "Leads physics")
    page.get_by_role("button", name="Save the role").click()
    expect(page.locator("#crRoleList li", has_text="Head of department")).to_contain_text("Leads physics")
    late.fill("#crRoleName", "Head of everything")
    late.get_by_role("button", name="Save the role").click()
    expect(late.locator("#crRoleForm .form-msg")).to_contain_text("was changed since you opened it, so nothing is saved")
    expect(late.locator("#crRoleList")).to_contain_text("Leads physics")
    expect(late.locator("#crRoleList")).not_to_contain_text("Head of everything")
    assert [e.split()[0] for e in second.errors] == ["409"], second.errors

    # The head loses it, and with it the student.
    page.locator("#crRoleList li", has_text="Head of department").get_by_role("button", name="Change").click()
    page.locator("#crPermissionCategories").get_by_label("Look after repairs", exact=True).uncheck()
    page.get_by_role("button", name="Save the role").click()
    expect(page.locator("#crRoleList li", has_text="Lab helper")).to_contain_text("Does not count now")
    student.page.reload()
    student.page.wait_for_function("() => state.data")
    assert not student.page.evaluate("() => may('repairs')"), "what the head lost, their people lost too"
    assert not owner.errors and not head.errors and not student.errors, (owner.errors, head.errors, student.errors)


def extra_rights_count_at_once(browser: Browser) -> None:
    owner, student, teacher = Window(browser, "institution-owner"), Window(browser, "student"), Window(browser, "teacher")
    names = {w: w.page.evaluate("() => state.authUser.name") for w in (student, teacher)}
    page = owner.open("tab-governance")
    page.locator("#extraRoles > summary").click()

    def why(right: str):
        return page.locator("#crEvalTableBody tr").filter(has=page.get_by_text(right, exact=True))

    def set_alone(w: Window, right: str, effect: str) -> None:
        page.select_option("#crAssignMemberSelect", label=names[w])
        expect(page.locator("#crEvalTableBody tr")).to_have_count(18)
        page.select_option("#crIndivPermKey", label=right)
        page.select_option('#assignForm [name="own_effect"]', label=effect)
        page.get_by_role("button", name="Save for this person").click()
        expect(page.locator("#assignForm .form-msg")).to_contain_text(f"Saved for {names[w]}. It counts at once.")

    def seen_by(w: Window) -> Page:
        w.page.reload()  # opens the section that was open before
        w.page.wait_for_function("() => state.data")
        return w.page

    # A student becomes class representative with the ready-made example, and books a room.
    page.get_by_role("button", name="Example: class representative").click()
    page.fill("#crRoleName", "Representative of CSE 4A")
    page.get_by_role("button", name="Make the role").click()
    page.select_option("#crAssignMemberSelect", label=names[student])
    expect(why("Book rooms")).to_contain_text("No")
    expect(why("Book rooms")).to_contain_text("Basic role")
    page.locator("#crAssignRoleCheckboxes").get_by_label("Representative of CSE 4A").check()
    page.get_by_role("button", name="Save for this person").click()
    expect(why("Book rooms")).to_contain_text("Yes")
    expect(why("Book rooms")).to_contain_text("Representative of CSE 4A")
    page.get_by_role("button", name="From another role").click()  # this role builds on no other one
    expect(page.locator("#crEvalTableBody")).to_have_text("None.")
    page.locator('#crEvalFilterBar [data-filter="ALL"]').click()
    seen_by(student)
    mine = student.open("tab-scheduler")
    mine.click('[data-view="book"]')
    for name, value in (("date", mine.evaluate("() => addDays(campusParts().date, 4)")), ("start", "06:00"), ("end", "07:00"), ("people", "20"), ("title", "Group study")):
        mine.locator(f'#bookingForm [name="{name}"]').fill(value)
    mine.get_by_role("button", name="Show free rooms").click()
    mine.locator('#bookingResult [data-act="bookThis"]').first.click()
    expect(mine.locator("#bookingResult h3")).to_contain_text("Booked: Group study")

    # Forbidden for one teacher alone: the button is gone, and the server refuses it too.
    set_alone(teacher, "Book rooms", "Forbid")
    expect(why("Book rooms")).to_contain_text("Forbidden for this person")
    seen_by(teacher)
    theirs = teacher.open("tab-scheduler")
    theirs.click('[data-view="book"]')
    expect(theirs.get_by_role("button", name="Show free rooms")).to_be_visible()
    expect(theirs.get_by_role("button", name="Book the room")).to_be_hidden()
    refused = theirs.evaluate("""() => send("POST", "/api/v1/scheduler/book", { space_id: state.data.spaces[0].space_id, course_code: "X", title: "X", min_capacity: 1, start_time: null, end_time: null, priority_weight: 50 })
        .then(() => "booked", (e) => e.message)""")
    assert refused == "The admin of your institution has switched this off for you: Book rooms.", refused
    assert [e for e in teacher.errors if not e.startswith("403 POST")] == [], teacher.errors

    # Without the assistant there is no voice button either.
    expect(theirs.locator("#voiceTopbarBtn")).to_be_visible()
    set_alone(teacher, "Use the assistant", "Forbid")
    expect(seen_by(teacher).locator("#voiceTopbarBtn")).to_be_hidden()
    assert "tab-ai" not in teacher.sections()
    set_alone(teacher, "Use the assistant", "Not set")

    # Forbidden for everybody but the admins, and back again.
    page.get_by_text("Forbidden for the whole institution").click()
    for box, says in ((True, "Report a fault. It counts at once"), (False, "Forbid nothing for the whole institution?")):
        page.locator("#crOrgRestrictionsGrid").get_by_label("Report a fault").set_checked(box)
        page.locator("#restrictionForm button").click()
        expect(page.locator("dialog[open]:not(#roomPanel)")).to_contain_text(says)
        page.get_by_role("button", name="Save", exact=True).last.click()
        expect(page.locator("#restrictionForm .form-msg")).to_contain_text("Saved.")
        assert seen_by(student).evaluate("() => may('reportFault')") is not box

    # A helper for the people sees the list, but not the extra roles, and cannot make an admin.
    set_alone(teacher, "Invite and remove people", "Allow")
    seen_by(teacher)
    theirs = teacher.open("tab-governance")
    expect(theirs.locator("#govOrgMembersList > li", has_text=names[student])).to_be_visible()
    expect(theirs.locator("#extraRoles")).to_be_hidden()
    expect(theirs.locator("#platformAccessCard")).to_be_hidden()
    assert theirs.locator("#inviteRole option").all_inner_texts() == ["Student or member", "Teacher"], theirs.locator("#inviteRole option").all_inner_texts()

    # Everything back as it was: at once, also on a page that is still open.
    set_alone(teacher, "Invite and remove people", "Not set")
    set_alone(teacher, "Book rooms", "Not set")
    page.locator("#crRoleList > li", has_text="Representative of CSE 4A").get_by_role("button", name="Delete").click()
    page.get_by_role("button", name="Delete the role").click()
    expect(page.locator("#crRoleList > li", has_text="Representative of CSE 4A")).to_have_count(0)
    seen_by(teacher)
    assert "tab-governance" not in teacher.sections()
    seen_by(student)
    mine = student.open("tab-scheduler")
    mine.click('[data-view="book"]')
    expect(mine.get_by_role("button", name="Book the room")).to_be_hidden()
    assert not owner.errors and not student.errors, owner.errors + student.errors


def no_right_opens_a_page_that_is_refused(browser: Browser) -> None:
    """Each right alone on top for a student, and each one taken from a facility manager: the pages never ask for what the server refuses, and the section it is for is there."""
    for_it = {  # Gemini, 29 December: a right without its section is of no use
        "book_rooms": "tab-scheduler", "move_classes": "tab-scheduler", "manage_timetable": "tab-allocation", "approve_plans": "tab-allocation", "report_faults": "tab-assets", "manage_repairs": "tab-assets",
        "manage_rooms": "tab-building-plans", "ask_visitors": "tab-vertical-ops", "manage_visitors": "tab-vertical-ops", "take_attendance": "tab-attendance", "see_attendance": "tab-attendance",
        "student_lists": "tab-attendance", "manage_people": "tab-governance", "make_roles": "tab-governance", "see_reports": "tab-foresight", "add_material": "tab-org-vault", "use_assistant": "tab-ai", "decorate_buildings": "tab-wayfinding"}
    owner, student, manager = (Window(browser, who) for who in ("institution-owner", "student", "manager"))
    seen = owner.page.evaluate("""async () => { const path = `/api/v1/attendance/${here()}/settings`, before = await api(path);
        await send("PUT", path, { ...before, students: true, staff: true });
        const d = await api(`/api/v1/governance/org/${here()}/custom-roles?actor_role=CENTRAL_ADMIN`);
        return { before, rights: d.permission_catalog.map((x) => x.key), members: Object.fromEntries(d.members.map((m) => [m.display_name, m.member_id])) }; }""")
    refused = []
    for w, effect in ((student, "ALLOW"), (manager, "DENY")):
        member = seen["members"][w.page.evaluate("() => state.authUser.name")]
        put = """([id, own]) => send("PUT", `/api/v1/governance/org/${here()}/members/${id}/custom-roles`, { custom_role_ids: [], individual_permissions: own })"""
        for right in [*seen["rights"], "ask_visitors manage_visitors"]:
            owner.page.evaluate(put, [member, dict.fromkeys(right.split(), effect)])
            w.errors.clear()
            w.page.reload()
            w.page.wait_for_function("() => state.data")
            if effect == "ALLOW":
                refused += [f"{one} without its section" for one in right.split() if for_it[one] not in w.sections()]
            for section in w.sections():
                w.open(section)
                w.page.wait_for_timeout(60)
                for part in w.page.locator("#attendanceViews button:not(.hidden)").all() if section == "tab-attendance" else []:
                    if part.is_visible():  # with one part alone there are no buttons
                        part.click()
                        w.page.wait_for_timeout(80)
            w.page.wait_for_timeout(150)
            refused += [f"{effect} {right}: {e}" for e in w.errors]
        owner.page.evaluate(put, [member, {}])
    # While attendance is off, whoever makes a role reads that the right does nothing yet.
    owner.page.evaluate("(before) => send('PUT', `/api/v1/attendance/${here()}/settings`, { ...before, students: false })", seen["before"])
    page = owner.open("tab-governance")
    page.locator("#extraRoles > summary").click()
    expect(page.locator("#crPermissionCategories .permission", has_text="Look after the lists of students")).to_contain_text("Does nothing yet. Attendance of students is switched off.")
    owner.page.evaluate("(before) => send('PUT', `/api/v1/attendance/${here()}/settings`, before)", seen["before"])
    assert not refused, refused


def voice_is_loaded_when_it_is_used(browser: Browser) -> None:
    w = Window(browser, "institution-owner")
    page = w.open("tab-ai")
    assert not [u for u in w.asked if "voice_assistant.js" in u], "loaded before anybody used it"
    page.get_by_text("Settings of the voice assistant").click()
    page.fill("#voiceSimInput", "Hey OmniSpace, directions to A101")
    page.get_by_role("button", name="Run", exact=True).click()
    expect(page.locator("dialog.window")).to_contain_text("How to get to A101")
    page.keyboard.press("Escape")
    page.fill("#voiceSimInput", "Hey OmniSpace, open 3D twin")
    page.get_by_role("button", name="Run", exact=True).click()
    expect(page.locator("#tab-spatial-stage5")).to_be_visible()
    assert not w.errors, w.errors


def the_admin_chooses_who_answers_questions(browser: Browser) -> None:
    w = Window(browser, "institution-owner")
    page = w.open("tab-devops")
    choice, stand_in = page.locator("#aiModeSelect"), page.locator("#aiStandIn")
    expect(stand_in).to_be_disabled()
    expect(choice.locator('[value="ANTHROPIC_API"]')).to_be_disabled()  # this server has no key for it
    choice.select_option("OPENAI_API")
    expect(page.locator("dialog.window")).to_contain_text("never sent")
    page.keyboard.press("Escape")
    expect(choice).to_have_value("LOCAL_BUILT_IN")
    choice.select_option("OPENAI_API")
    page.get_by_role("button", name="Allow it").click()
    expect(stand_in).to_be_enabled()
    page.get_by_text("What the language models were used for").click()
    page.fill("#aiCallsPerDay", "7")
    page.locator("#aiLimitForm").get_by_role("button", name="Save").click()
    expect(page.locator("#aiUsedList")).to_contain_text("7 more questions")
    page.reload()
    page.wait_for_function("() => state.data")
    w.open("tab-devops")
    expect(choice).to_have_value("OPENAI_API")
    choice.select_option("LOCAL_BUILT_IN")
    expect(stand_in).to_be_disabled()
    assert not w.errors, w.errors


NAMELESS = """() => {
  const found = [];
  for (const el of document.querySelectorAll('main input, main select, main textarea, main button, main canvas, main img, .topbar button, .topbar select')) {
    if (!el.checkVisibility()) continue;
    const name = el.getAttribute('aria-label') || el.title || [...(el.labels || [])].map((l) => l.innerText).join('') || (el.tagName === 'BUTTON' && el.innerText);
    if (!name && !el.hasAttribute('alt')) found.push(`no name: ${el.outerHTML.slice(0, 100)}`);
  }
  for (const id of new Set([...document.querySelectorAll('[id]')].map((el) => el.id))) {
    if (document.querySelectorAll(`[id="${CSS.escape(id)}"]`).length > 1) found.push(`twice: ${id}`);
  }
  return found;
}"""


def everything_has_a_name_for_a_screen_reader(browser: Browser) -> None:
    for who in ("institution-owner", "platform-owner"):
        w = Window(browser, who)
        for section in w.sections():
            w.open(section)
            w.page.evaluate("document.querySelectorAll('details').forEach((d) => { d.open = true; })")
            w.page.wait_for_timeout(400)
            assert not (found := w.page.evaluate(NAMELESS)), f"{who}, {section}: {found}"
        w.close()


# ---- the platform's team ------------------------------------------------------------------------------
def platform_asks_and_the_admin_sees_it_first(browser: Browser) -> None:
    o = Window(browser, "platform-owner")
    expect(o.page.locator("#h-people")).to_have_text("Institutions")
    row = o.page.locator("#govOrgRegistryList > li", has_text="Test Campus University")
    row.get_by_role("button", name="Ask for access").click()
    expect(o.page.locator("#institutionClosedTitle")).to_contain_text("Test Campus University has not opened its data")
    assert o.page.evaluate("() => window.scrollY") == 0, "the question is on the screen"
    o.page.fill('#askAccessForm [name="reason"]', "You reported a wrong plan")
    o.page.get_by_role("button", name="Ask for access").first.click()
    expect(o.page.locator("#askAccessForm .form-msg")).to_contain_text("Sent")
    a = Window(browser, "institution-owner")
    notice = a.page.locator("#accessNotice")
    expect(notice).to_contain_text("You reported a wrong plan")
    notice.get_by_role("button", name="Allow").click()
    expect(notice).to_be_hidden()
    o.page.reload()
    o.open("tab-command")
    expect(o.page.locator("#roomMap .room").first).to_be_visible(timeout=10000)
    expect(o.page.get_by_role("button", name="Report a fault").first).to_be_hidden()  # allowed to look, not to change
    a.open("tab-governance").get_by_role("button", name="Take back access").click()
    a.page.get_by_role("button", name="Take it back").click()
    expect(o.page.locator("#institutionClosedTitle")).to_be_visible(timeout=20000)
    assert o.page.locator("#roomMap .room").count() == 0, "nothing of the institution stays on the screen"


def new_institution_gets_one_first_step(browser: Browser) -> None:
    o = Window(browser, "platform-owner")
    page = o.page
    page.fill('#ovProvisionOrgForm [name="name"]', "Empty College")
    page.fill('#ovProvisionOrgForm [name="admin_email"]', "new-admin@test.invalid")
    page.get_by_role("button", name="Create institution").click()
    expect(page.locator("#ovProvisionOrgForm .form-msg")).to_contain_text("Empty College is created")
    # What its admin sees: the same page, with the server's own answer for a place without buildings.
    w = Window(browser, "institution-owner")

    def without_rooms(route) -> None:
        answer = route.fetch()
        route.fulfill(response=answer, json={**answer.json(), "buildings": [], "spaces": [], "floors": [], "zones": [], "schedules": [], "work_orders": []})

    w.page.route("**/api/v1/state?*", without_rooms)
    w.page.reload()
    expect(w.page.locator("#firstStep")).to_contain_text("First step: add your first building")
    for section in w.sections():
        w.open(section)
        w.page.wait_for_timeout(300)
    assert not w.errors, w.errors


# ---- the door tablet ------------------------------------------------------------------------------------
def door_tablet(browser: Browser) -> None:
    m = Window(browser, "manager")
    code = m.room("AVAILABLE")
    m.page.fill("#roomSearch", code)
    m.page.locator("#roomMap .room").first.click()
    panel(m.page).get_by_text("More for this room").click()
    panel(m.page).get_by_role("button", name="Set up a door tablet").click()
    link = m.page.locator("dialog .secret").inner_text()
    stranger = Window(browser)
    tablet = stranger.page
    tablet.goto(link.split("#")[0])
    expect(tablet.locator("#kioskRoomCode")).to_have_text("This screen is not set up yet")
    expect(tablet.locator(".kiosk-actions")).to_be_hidden()
    expect(tablet.locator("#kioskStatusPill")).to_be_hidden()
    tablet.goto(link)  # pasted into the same tab, where only the part after "#" changes
    expect(tablet.locator("#kioskRoomCode")).to_contain_text(code)
    expect(tablet.locator("#kioskStatusPill")).to_have_text("Free")
    # nothing lies over the buttons, on small tablets and with large letters (Gemini, 31 December: the voice button did at 200 %)
    for width, height in ((1280, 800), (1024, 600), (800, 1280), (800, 480), (680, 425), (680, 330), (390, 844)):
        tablet.set_viewport_size({"width": width, "height": height})
        hidden = tablet.evaluate("""() => [...document.querySelectorAll(".kiosk-actions button, .kiosk-voice-orb")].filter((b) => b.getClientRects().length).filter((b) => {
          b.scrollIntoView({ block: "nearest" }); const r = b.getBoundingClientRect();
          return ![0.2, 0.5, 0.8].every((x) => [0.2, 0.5, 0.8].every((y) => b.contains(document.elementFromPoint(r.left + r.width * x, r.top + r.height * y))));
        }).map((b) => b.id)""")
        assert not hidden, f"covered at {width} x {height}: {hidden}"
    tablet.set_viewport_size(LAPTOP)
    # Cancel cancels
    before = m.page.evaluate("() => state.data.work_orders.length")
    tablet.click("#btnKioskFault")
    tablet.fill("dialog textarea", "Should never arrive")
    tablet.get_by_role("button", name="Cancel").click()
    tablet.click("#btnKioskCheckIn")
    expect(tablet.locator("#kioskToast")).to_contain_text("Checked in")
    expect(tablet.locator("#kioskStatusPill")).to_have_text("In use")
    m.page.evaluate("() => refreshOmniSpaceState()")
    m.page.wait_for_timeout(800)
    assert m.page.evaluate("() => state.data.work_orders.length") == before, "Cancel reported a fault"
    # offline: says so, and what is waiting
    stranger.context.set_offline(True)
    tablet.evaluate("() => window.dispatchEvent(new Event('offline'))")
    tablet.click("#btnKioskFault")
    tablet.fill("dialog textarea", "Tap is dripping")
    tablet.get_by_role("button", name="Report the fault").click()
    expect(tablet.locator("#kioskNetBadge")).to_contain_text("No connection")
    expect(tablet.locator("#kioskQueueList")).to_contain_text("Fault: Tap is dripping")
    stranger.context.set_offline(False)
    tablet.evaluate("() => window.dispatchEvent(new Event('online'))")
    expect(tablet.locator("#kioskQueueCard")).to_be_hidden(timeout=10000)
    expect(tablet.locator("#kioskWorkOrdersBox")).to_contain_text("Reported for repair")  # what somebody wrote is not for a door that everybody passes
    expect(tablet.locator("#kioskWorkOrdersBox")).not_to_contain_text("dripping")


def rooms_for_many_classes_and_the_admin_approves(browser: Browser) -> None:
    m, a = Window(browser, "manager"), Window(browser, "institution-owner")
    page = m.open("tab-allocation")
    page.get_by_role("button", name="New plan").click()
    first = page.evaluate("() => { let d = addDays(campusParts().date, 90); while (new Date(d + 'T12:00:00Z').getUTCDay() !== 1) d = addDays(d, 1); return d; }")
    page.fill("#allocForm [name=name]", "Summer term")
    page.fill("#allocForm [name=first_day]", first)
    page.fill("#allocForm [name=last_day]", page.evaluate("(d) => addDays(d, 11)", first))
    largest = page.evaluate("() => Math.max(...state.data.spaces.filter((s) => s.type !== 'wet_lab' && s.type !== 'server_room').map((s) => s.capacity))")
    text = f"Course,Groups,Students,Day,Start time,End time,Equipment\nCS1,4A,20,Mon/Wed,09:00,10:00,Projector\nCS2,4B,20,Mon,09:00,10:00,\nHUGE,4C,{largest + 1},Tue,09:00,10:00,\nBAD,4C,many,Tue,09:00,10:00,\n"
    page.set_input_files("#allocFile", {"name": "classes.csv", "mimeType": "text/csv", "buffer": text.encode()})
    expect(page.locator("#toast")).to_contain_text("3 classes read. 1 line left out")
    page.get_by_role("button", name="Work it out").click()
    expect(page.locator("#allocWithout")).to_contain_text("HUGE", timeout=60000)
    expect(page.locator("#allocWithout")).to_contain_text(f"too few seats for {largest + 1}")
    expect(page.locator("#allocButtons button")).to_have_count(0)
    page.locator("#allocLines tr", has=page.locator('[name=code][value="HUGE"]')).get_by_role("button", name="Remove this class").click()
    expect(page.locator("#allocOld")).to_contain_text("worked out before that")  # a class is gone: the plan is about the old list
    page.get_by_role("button", name="Work it out").click()
    expect(page.locator("#allocWithout")).to_be_empty(timeout=60000)
    expect(page.locator("#allocOld")).to_be_hidden()
    assert page.locator("#allocTable tbody tr").filter(has=page.locator('[data-act="allocRoom"]')).count() == 2
    page.locator('[data-act="allocRoom"]').first.click()
    page.locator('dialog.window [name="space_id"]').select_option(index=2)
    chosen = page.locator('dialog.window [name="space_id"] option:checked').inner_text().split(",")[0]
    page.get_by_role("button", name="Use this room").click()
    expect(page.locator("#allocTable")).to_contain_text("Chosen by hand.", timeout=60000)
    expect(page.locator("#allocTable tbody tr").first).to_contain_text(chosen)
    page.get_by_role("button", name="Ask for approval").click()
    expect(page.locator("#allocState")).to_have_text("Waiting for approval")
    expect(page.locator("#allocForm")).to_be_hidden()
    boss = a.open("tab-allocation")
    boss.click('#allocPlans [data-act="openAlloc"]')
    boss.get_by_role("button", name="Approve: into the timetable").click()
    expect(boss.locator("#toast")).to_contain_text("In the timetable: 6 new bookings", timeout=20000)
    boss.get_by_role("button", name="Take it back").click()
    boss.locator("dialog [data-yes]").click()
    expect(boss.locator("#toast")).to_contain_text("Taken back: 6 bookings removed", timeout=20000)
    boss.get_by_role("button", name="Delete this plan").click()
    boss.locator("dialog [data-yes]").click()
    expect(boss.locator("#allocPlans")).to_contain_text("No plans yet")
    assert not m.errors and not a.errors, (m.errors, a.errors)


def a_drawing_becomes_a_building(browser: Browser) -> None:
    """A PDF of two floors: the drawing lies under the plan, what was guessed is looked at, the length is set, and it counts only after somebody has compared it."""
    sys.path.insert(0, str(ROOT))
    from tests.drawings import two_page_pdf

    a = Window(browser, "institution-owner")
    page = a.open("tab-building-plans")
    page.set_input_files("#designDrawingFile", {"name": "Newton Block.pdf", "mimeType": "application/pdf", "buffer": two_page_pdf()})
    page.get_by_role("button", name="Read the drawing").click()
    expect(page.locator("#designTitle")).to_have_text("Newton Block", timeout=90000)
    expect(page.locator("#designSvg image.under")).to_be_visible()
    assert page.evaluate("() => fetch(document.querySelector('#designSvg image.under').href.baseVal).then((r) => r.headers.get('Content-Type'))") == "image/jpeg"
    expect(page.locator("#designSvg .kind-classroom")).to_have_count(5)
    expect(page.locator("#designSvg .kind-wet_lab")).to_have_count(1)
    page.uncheck("#designUnder")
    expect(page.locator("#designSvg image.under")).to_have_count(0)
    page.check("#designUnder")
    # The seats were guessed. One room after the other is looked at.
    expect(page.locator("#designUnsure")).to_contain_text("rooms to look at")
    many = page.locator("#designSvg .is-unsure").count()
    page.click("#designNextUnsure")
    expect(page.locator("#designChosen")).to_contain_text("Guessed")
    page.get_by_role("button", name="It is right").click()
    expect(page.locator("#designSvg .is-unsure")).to_have_count(many - 1)
    page.click("#designNextUnsure")
    page.locator("#designPartForm [type=submit]").click()  # saved as it is, which says the same
    expect(page.locator("#designSvg .is-unsure")).to_have_count(many - 2)
    wide = page.evaluate("() => [...document.querySelectorAll('#designSvg .part')].flatMap((g) => [...g.querySelectorAll('text')].filter((t) => t.getBBox().width > g.querySelector('rect').getBBox().width).map((t) => t.textContent))")
    assert not wide, f"words over the walls: {wide}"
    page.locator("#designSvg .kind-wet_lab rect").click()
    page.select_option("#designPartForm [name=kind]", "computer_lab")
    page.locator("#designPartForm [type=submit]").click()
    expect(page.locator("#designSvg .kind-computer_lab")).to_have_count(1)
    page.fill("#designScale [name=w]", "30")
    page.get_by_role("button", name="Set it").click()
    expect(page.locator("#designSize")).to_contain_text("30 by")
    page.click("#btnPublishDesign")
    box = page.locator("dialog form")
    expect(box).to_contain_text("nobody has looked at yet")
    box.get_by_role("button", name="Publish").click()
    expect(box).to_be_visible()  # the browser asks for the tick
    box.get_by_text("I have compared this plan with the drawing").click()
    box.get_by_role("button", name="Publish").click()
    expect(page.locator("#designState")).to_have_text("In the campus")
    student = Window(browser, "student")
    there = student.open("tab-wayfinding")
    there.fill("#wayfindingRoomSearch", "Newton")
    expect(there.locator("#wayfindingRoomResults")).to_contain_text("Newton Block")
    assert not a.errors and not student.errors, (a.errors, student.errors)


def a_building_from_words_to_the_campus(browser: Browser) -> None:
    a = Window(browser, "institution-owner")
    page = a.open("tab-building-plans")
    page.fill("#designWords [name=text]", "Two-floor block called Curie Block with 4 classrooms on each floor, one wet lab, 1 lift and a total capacity of 420 students")
    page.get_by_role("button", name="Draw it").click()
    expect(page.locator("#designTitle")).to_have_text("Curie Block")
    expect(page.locator("#designChecks")).to_contain_text("Nothing overlaps")
    assert page.locator("#designSvg .kind-classroom").count() == 4
    # Drag a wall: the room beside it gives way, and it can be undone.
    room = page.locator("#designSvg .kind-classroom").first
    name = room.get_attribute("data-part")
    size = "(id) => { const r = document.querySelector(`#designSvg [data-part=\"${id}\"] rect`); return [r.x, r.y, r.width, r.height].map((v) => v.baseVal.value); }"
    before = page.evaluate(size, name)
    room.locator("rect").click()
    expect(page.locator("#designChosen h3")).to_be_visible()
    handle = page.locator('#designSvg .handle[data-side="E"]').bounding_box()
    middle = (handle["x"] + handle["width"] / 2, handle["y"] + handle["height"] / 2)
    page.mouse.move(*middle)
    page.mouse.down()
    page.mouse.move(middle[0] + 20, middle[1], steps=5)
    page.mouse.up()
    expect(page.locator("#designUndo")).to_be_enabled()
    after = page.evaluate(size, name)
    assert after[2] > before[2] and after[0] == before[0], (before, after)
    page.click("#designUndo")
    expect(page.locator("#designRedo")).to_be_enabled()
    assert page.evaluate(size, name) == before
    # With the keyboard onto another room: that is wrong, and it cannot be published.
    # Gemini, 28 December: after a click with the mouse the arrow keys did nothing, and quick presses were lost.
    page.locator(f'#designSvg [data-part="{name}"] rect').click()  # the chosen room is drawn last, so "the first" is another one now
    for _ in range(5):
        page.keyboard.press("ArrowRight")
    page.wait_for_function(f"([id, x]) => Math.abs(({size})(id)[0] - x) < 0.01", arg=[name, before[0] + 2.5])
    expect(page.locator("#designProblems")).to_contain_text("overlap")
    expect(page.locator("#btnPublishDesign")).to_be_disabled()
    for _ in range(5):
        if page.evaluate(size, name) == before:
            break
        now = page.evaluate(size, name)
        page.click("#designUndo")
        page.wait_for_function(f"([id, now]) => ({size})(id)[0] !== now[0]", arg=[name, now])
    expect(page.locator("#designProblems")).not_to_contain_text("overlap")
    page.fill("#designPartForm [name=name]", "Radium room")
    page.click("#designPartForm [type=submit]")
    expect(page.locator("#designVersions")).to_contain_text("described")
    page.click('#designPlan [data-view="3d"]')
    drawn = "() => { const c = document.getElementById('designCanvas'); const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let n = 0; for (let i = 3; i < d.length; i += 40) n += d[i] > 0; return n; }"
    assert page.evaluate(drawn) > 500
    page.locator('#designSolid [data-move="left"]').click()
    with page.expect_download() as saved:
        page.get_by_role("button", name="Save the plan (JSON)").click()
    assert "omnispace-plan-1" in Path(saved.value.path()).read_text()
    page.click("#btnPublishDesign")
    page.locator("dialog [data-yes]").click()
    expect(page.locator("#toast")).to_contain_text("9 new rooms")
    expect(page.locator("#designState")).to_have_text("In the campus")
    page = a.open("tab-wayfinding")
    expect(page.locator("#tab-wayfinding")).to_contain_text("Curie Block")
    # Now everybody of the institution has it, a student on a phone too: flat, in 3D, and with the way to a room upstairs.
    s = Window(browser, "student", PHONE)
    page = s.open("tab-wayfinding")
    page.locator("#wayfindingBuildingStrip button", has_text="Curie Block").click()
    expect(page.locator("#waySvg .kind-classroom").first).to_be_visible()
    upstairs = page.evaluate("() => state.data.spaces.find((s) => s.building_name === 'Curie Block' && /2/.test(s.floor_name)).space_id")
    page.select_option("#wayTo", upstairs)
    expect(page.locator("#waySteps")).to_contain_text("up to Floor 2")
    expect(page.locator("#waySvg .way-line")).to_have_count(1)
    page.locator("#wayFloors button", has_text="Floor 2").click()
    expect(page.locator("#waySvg .is-chosen .way-line, #waySvg .way-line")).to_have_count(1)
    page.check("#wayStepFree")
    expect(page.locator("#waySteps")).to_contain_text("Lift 1")
    page.click('#buildingPlan [data-view="3d"]')
    assert page.evaluate(drawn.replace("designCanvas", "wayCanvas")) > 300
    page.locator('#waySolid [data-move="left"]').click()
    # And from outside: the phone says where it is, and that stays on the phone.
    page.evaluate("() => { const b = state.data.buildings.find((x) => x.name === 'Curie Block'); b.latitude = 23.05; b.longitude = 72.52; }")
    s.context.grant_permissions(["geolocation"])
    s.context.set_geolocation({"latitude": 23.049, "longitude": 72.52, "accuracy": 10})
    before = len(s.asked)
    page.click("#btnWhereAmI")
    expect(page.locator("#nearMe")).to_contain_text("110 m to the north")
    assert not [url for url in s.asked[before:] if "23.0" in url], "the position left the phone"
    page.click("#btnWhereAmI")
    assert not s.errors, s.errors


def a_late_list_does_not_hide_a_new_plan(browser: Browser) -> None:
    """The page asks for the plans again whenever something changes. A list from before a plan was worked out may arrive after it."""
    w = Window(browser, "institution-owner")
    held = []

    def hold(route) -> None:
        if route.request.method == "GET" and not held:
            held.append((route, route.fetch()))  # the list of now, for later
        else:
            route.continue_()

    for tab, kind, new, name, file, rows, result in (
        ("tab-allocation", "room-plans", "New plan", "#allocForm", "#allocFile", "Course,Groups,Students,Day,Start time,End time\nLATE1,4A,5,Mon,09:00,10:00\n", "#allocTable"),
        ("tab-exams", "exams", "New exam plan", "#examForm", "#examFile", "Course,Name,Groups,Students,Minutes\nLATE1,Late,4A,5,60\n", "#examTable"),
    ):
        page = w.open(tab)
        page.get_by_role("button", name=new).click()
        first = page.evaluate("() => { let d = addDays(campusParts().date, 120); while (new Date(d + 'T12:00:00Z').getUTCDay() !== 1) d = addDays(d, 1); return d; }")
        page.fill(f"{name} [name=name]", "Late")
        page.fill(f"{name} [name=first_day]", first)
        page.fill(f"{name} [name=last_day]", page.evaluate("(d) => addDays(d, 5)", first))
        page.set_input_files(file, {"name": "list.csv", "mimeType": "text/csv", "buffer": rows.encode()})
        expect(page.locator("#toast")).to_contain_text("read")
        page.locator(f"{name}").get_by_role("button", name="Save", exact=True).click()
        expect(page.locator(f"{name} .form-msg")).to_contain_text("Saved")
        held.clear()
        page.route(re.compile(rf"/api/v1/{kind}/[^/?]+(\?|$)"), hold)
        page.evaluate("() => { refreshState(); }")
        for _ in range(100):
            if held:
                break
            page.wait_for_timeout(100)
        assert held, f"{tab} did not ask for its plans again"
        page.get_by_role("button", name="Work it out").click()
        expect(page.locator(result)).to_contain_text("LATE1", timeout=60000)
        held[0][0].fulfill(response=held[0][1])
        page.wait_for_timeout(500)
        expect(page.locator(result)).to_be_visible()
        expect(page.locator(result)).to_contain_text("LATE1")
        page.unroute_all(behavior="ignoreErrors")
        # The next test opens the first plan of the list, so this one goes again.
        left = page.evaluate("""async (kind) => { const at = (rest = "") => `/api/v1/${kind}/${here()}${rest}`;
            for (const p of (await api(at())).plans.filter((one) => one.name === "Late")) await api(at(`/plans/${p.plan_id}`), { method: "DELETE" });
            return (await api(at())).plans.filter((one) => one.name === "Late").length; }""", kind)
        assert left == 0, f"{tab} still has the plan of this test"
    assert not w.errors, w.errors


def a_new_plan_waits_for_its_list(browser: Browser) -> None:
    """Somebody presses "New plan" before the list has arrived. The form is then whole, and can be saved."""
    w = Window(browser, "institution-owner")
    page = w.page
    for tab, kind, new, form, file, rows in (
        ("tab-allocation", "room-plans", "New plan", "#allocForm", "#allocFile", "Course,Groups,Students,Day,Start time,End time\nEARLY1,4A,5,Mon,09:00,10:00\n"),
        ("tab-exams", "exams", "New exam plan", "#examForm", "#examFile", "Course,Name,Groups,Students,Minutes\nEARLY1,Early,4A,5,60\n"),
    ):
        waiting = []
        address = re.compile(rf"/api/v1/{kind}/[^/?]+(\?|$)")
        page.route(address, lambda route: waiting.append(route))  # noqa: B023 - gone again before the next round
        w.open(tab)
        page.get_by_role("button", name=new).click()
        page.wait_for_timeout(300)
        for route in waiting:
            route.continue_()
        page.unroute(address)
        expect(page.locator(form)).to_be_visible()
        first = page.evaluate("() => { let d = addDays(campusParts().date, 150); while (new Date(d + 'T12:00:00Z').getUTCDay() !== 1) d = addDays(d, 1); return d; }")
        page.fill(f"{form} [name=name]", "Early")
        page.fill(f"{form} [name=first_day]", first)
        page.fill(f"{form} [name=last_day]", page.evaluate("(d) => addDays(d, 5)", first))
        page.set_input_files(file, {"name": "list.csv", "mimeType": "text/csv", "buffer": rows.encode()})
        expect(page.locator("#toast")).to_contain_text("read")
        page.locator(form).get_by_role("button", name="Save", exact=True).click()
        expect(page.locator(f"{form} .form-msg")).to_contain_text("Saved")
        page.evaluate("""async (kind) => { const at = (rest = "") => `/api/v1/${kind}/${here()}${rest}`;
            for (const p of (await api(at())).plans.filter((one) => one.name === "Early")) await api(at(`/plans/${p.plan_id}`), { method: "DELETE" }); }""", kind)
    assert not w.errors, w.errors


def an_open_list_stays_open(browser: Browser) -> None:
    """The page draws itself again whenever something changes. What somebody has just opened must not close under their finger."""
    w = Window(browser, "institution-owner")
    seen = w.page.evaluate("""() => {
      const box = document.createElement("div");
      document.body.append(box);
      const part = (name) => `<details><summary>${name}</summary><p>x</p></details>`;
      const open = () => [...box.querySelectorAll("details")].map((d) => d.open);
      fill(box, part("Others (3)") + part("Last classes"));
      box.querySelector("details").open = true;
      fill(box, `<p>new</p>${part("Others (2)")}${part("Last classes")}`);
      const kept = open();
      fill(box, part("Why") + part("Why"));
      box.querySelectorAll("details")[1].open = true;
      fill(box, part("Why") + part("Why") + part("Why")); // it is not clear any more which one it was
      const unclear = open();
      box.remove();
      return [kept, unclear];
    }""")
    assert seen == [[True, False], [False, False, False]], seen
    assert not w.errors, w.errors


def exams_from_the_list_to_the_timetable(browser: Browser) -> None:
    m, s = Window(browser, "manager"), Window(browser, "student")
    page = m.open("tab-exams")
    page.get_by_role("button", name="New exam plan").click()
    first = page.evaluate("() => { let d = addDays(campusParts().date, 60); while (new Date(d + 'T12:00:00Z').getUTCDay() !== 1) d = addDays(d, 1); return d; }")
    page.fill("#examForm [name=name]", "Mid-semester exams")
    page.fill("#examForm [name=first_day]", first)
    page.fill("#examForm [name=last_day]", page.evaluate("(d) => addDays(d, 5)", first))
    page.set_input_files("#examFile", {"name": "exams.csv", "mimeType": "text/csv", "buffer": b"Course,Name,Groups,Students,Minutes\nCS401,Compilers,4A,25,120\nCS402,Networks,4A,25,120\nCS401,Compilers,4B,20,120\n"})
    expect(page.locator("#toast")).to_contain_text("3 exams read")
    page.get_by_role("button", name="Work it out").click()
    expect(page.locator("#examResult")).to_be_visible(timeout=60000)
    assert page.locator("#examTable tbody tr").count() == 3
    page.select_option("#examGroup", "4B")
    assert page.locator("#examTable tbody tr").count() == 1
    old = page.locator("#examOld")
    expect(old).to_be_hidden()
    page.fill("#examForm [name=name]", "Mid-semester exams, changed")
    expect(old).to_contain_text("worked out before that")
    page.fill("#examForm [name=name]", "Mid-semester exams")
    page.get_by_role("button", name="Work it out").click()
    expect(old).to_be_hidden(timeout=60000)
    expect(page.locator("#examResult")).to_be_visible(timeout=60000)
    s.open("tab-exams")
    expect(s.page.locator("#examPlans")).to_contain_text("No exams are published yet")
    page.get_by_role("button", name="Look for another plan").click()
    expect(page.locator("#toast")).to_contain_text("is a different plan", timeout=60000)
    expect(page.locator("#examFigures")).to_contain_text("at another time")
    page.get_by_role("button", name="Delete this plan").click()
    page.locator("dialog [data-yes]").click()
    page.click('#examPlans [data-act="openExams"]')
    expect(page.get_by_role("button", name="Publish: into the timetable")).to_have_count(0)
    page.get_by_role("button", name="Ask for approval").click()
    expect(page.locator("#examState")).to_have_text("Waiting for approval")
    a = Window(browser, "institution-owner")
    a.open("tab-exams")
    a.page.click('#examPlans [data-act="openExams"]')
    a.page.get_by_role("button", name="Send it back").click()
    a.page.fill("dialog [name=remark]", "Not on Monday")
    a.page.locator("dialog").get_by_role("button", name="Send it back").click()
    expect(a.page.locator("#examRemark")).to_contain_text("Not on Monday")
    a.page.evaluate("() => { window.print = () => { window.printed = document.getElementById('printSheet').textContent; window.dispatchEvent(new Event('afterprint')); }; }")
    a.page.get_by_role("button", name="Print", exact=True).click()
    assert "CS402" in a.page.evaluate("() => window.printed")
    a.page.get_by_role("button", name="Publish: into the timetable").click()
    expect(a.page.locator("#toast")).to_contain_text("Published: 3 exams")
    expect(a.page.locator("#examForm")).to_be_hidden()
    s.page.reload()
    s.page.click('#examPlans [data-act="openExams"]')
    expect(s.page.locator("#examTable")).to_contain_text("CS402")
    expect(s.page.locator("#examForm")).to_be_hidden()
    expect(s.page.get_by_role("button", name="Take it back")).to_have_count(0)
    page = a.page
    page.get_by_role("button", name="Take it back").click()
    page.locator("dialog [data-yes]").click()
    expect(page.locator("#toast")).to_contain_text("Taken back")
    page.get_by_role("button", name="Delete this plan").click()
    page.locator("dialog [data-yes]").click()
    expect(page.locator("#examPlans")).to_contain_text("No exams planned yet")
    assert not m.errors and not s.errors and not a.errors, (m.errors, s.errors, a.errors)


def students_have_a_seat_and_more_time(browser: Browser) -> None:
    a, s = Window(browser, "institution-owner"), Window(browser, "student")
    page = a.open("tab-exams")
    base, exams = page.evaluate("() => [`/api/v1/attendance/${here()}`, `/api/v1/exams/${here()}`]")
    page.evaluate("""async ([base, student]) => {
      await send("PUT", `${base}/settings`, { students: true });
      const text = `Roll,Name,Email\\nR1,Asha Rao,${student}\\nR2,Ravi Shah,\\nR3,Meera Iyer,`.replaceAll("\\n", String.fromCharCode(10));
      await send("POST", `${base}/students`, { file_name: "s.csv", file_base64: btoa(text), group: "9Z", apply: true });
    }""", [base, "student@test.invalid"])
    try:
        page.reload()
        page.get_by_role("button", name="Students who need more time").click()
        page.fill("#needForm [name=roll]", "r3")
        page.fill("#needForm [name=extra]", "45")
        page.locator("#needForm").get_by_role("button", name="Add").click()
        expect(page.locator("#needList")).to_contain_text("Meera Iyer")
        page.locator("dialog.window").get_by_role("button", name="Close").click()
        page.get_by_role("button", name="New exam plan").click()
        day = page.evaluate("() => { let d = addDays(campusParts().date, 90); while (new Date(d + 'T12:00:00Z').getUTCDay() !== 2) d = addDays(d, 1); return d; }")
        for name, value in (("name", "Resit"), ("first_day", day), ("last_day", day)):
            page.fill(f"#examForm [name={name}]", value)
        first = page.locator("#examLines .exam-line").first
        first.locator("[name=code]").fill("ZZ900")
        first.locator("[name=groups]").fill("9Z")
        first.get_by_role("button", name="More").click()
        page.fill("dialog.window [name=department]", "Physics")
        page.locator("dialog.window").get_by_role("button", name="Done").click()
        expect(first.get_by_role("button", name="More ✓")).to_be_visible()
        page.get_by_role("button", name="Work it out").click()
        expect(page.locator("#examTable")).to_contain_text("Own room, until", timeout=60000)
        page.select_option("#examGroup", "d:Physics")
        assert page.locator("#examTable tbody tr").count() == 1
        page.get_by_role("button", name="Who sits where").click()
        expect(page.locator("dialog.window")).to_contain_text("Meera Iyer")
        expect(page.locator("dialog.window")).to_contain_text("Row 1, seat 2")
        page.locator("dialog.window").get_by_role("button", name="Close").click()
        page.get_by_role("button", name="Publish: into the timetable").click()
        expect(page.locator("#toast")).to_contain_text("Published: 1 exam")
        s.open("tab-exams")
        s.page.reload()
        expect(s.page.locator("#myExams")).to_contain_text("Row 1, seat 1")
        s.page.click('#examPlans [data-act="openExams"]')
        expect(s.page.locator("#examTable")).to_contain_text("ZZ900")
        expect(s.page.locator("#examTable")).not_to_contain_text("Own room")
        expect(s.page.get_by_role("button", name="Who sits where")).to_have_count(0)
    finally:
        page.evaluate("""async ([base, exams]) => {
          const { plans } = await api(exams);
          for (const p of plans) {
            if (p.status === "PUBLISHED") await send("POST", `${exams}/plans/${p.plan_id}/withdraw`);
            await api(`${exams}/plans/${p.plan_id}`, { method: "DELETE" });
          }
          await api(`${base}/everything`, { method: "DELETE" });
        }""", [base, exams])
    assert not a.errors and not s.errors, (a.errors, s.errors)


def far_from_now(hour: int) -> int:
    """An hour at which no class of the test campus is on: they lie from two hours before now to six after it, on every day."""
    return {0: 13, 11: 22, 12: 1, 23: 10}.get(hour, (hour + 12) % 24)  # never to or from 12 o'clock, which can be said in two ways


def the_assistant_answers_from_a_document_and_asks_before_it_cancels(browser: Browser) -> None:
    t, s = Window(browser, "teacher"), Window(browser, "student")
    page = t.open("tab-ai")
    page.set_input_files("#documentForm [name=file]", {"name": "Library rules.txt", "mimeType": "text/plain", "buffer": b"The library is open from 9:00 to 21:00. A late book costs 5 rupees a day."})
    page.get_by_role("button", name="Add the document").click()
    expect(page.locator("#documentList")).to_contain_text("Library rules.txt")
    s.open("tab-ai")
    expect(s.page.locator("#documentForm")).to_be_hidden()
    s.page.fill("#chatPrompt", "How much does a late book cost?")
    s.page.locator("#chatForm").get_by_role("button", name="Send").click()
    expect(s.page.locator("#chatHistory")).to_contain_text("5 rupees")
    expect(s.page.locator("#chatHistory")).to_contain_text("From: Library rules.txt")
    hour = far_from_now(page.evaluate("() => Number(campusParts().time.slice(0, 2))"))
    half = "am" if hour < 12 else "pm"
    page.fill("#chatPrompt", f"Book A301 tomorrow {hour % 12} to {hour % 12 + 1} {half} for Chess club")
    page.locator("#chatForm").get_by_role("button", name="Send").click()
    expect(page.locator("#chatHistory")).to_contain_text("Booked A301")
    page.fill("#chatPrompt", f"Cancel my booking in A301 tomorrow at {hour % 12} {half}")
    page.locator("#chatForm").get_by_role("button", name="Send").click()
    page.get_by_role("button", name="Yes, do it").click()
    expect(page.locator("#chatHistory")).to_contain_text("Cancelled: Chess club")
    page.locator("#documentList").get_by_role("button", name="Delete").click()
    page.locator("dialog [data-yes]").click()
    expect(page.locator("#documentList")).to_contain_text("No documents yet")
    assert not t.errors and not s.errors, (t.errors, s.errors)


def the_admin_sees_who_changed_what(browser: Browser) -> None:
    a, t = Window(browser, "institution-owner"), Window(browser, "teacher")
    page = a.open("tab-devops")
    expect(page.locator("#auditLines table")).to_be_visible()
    page.fill("#auditForm [name=search]", "sign in")
    page.locator("#auditForm").get_by_role("button", name="Show").click()
    expect(page.locator("#auditLines")).to_contain_text("Nothing matches")  # the test login does not go through Google
    page.get_by_role("button", name="Check that nothing was changed").click()
    expect(page.locator("#auditResult")).to_contain_text("are as they were written")
    assert "tab-devops" not in t.sections()
    assert not a.errors, a.errors


def the_agent_moves_a_class_and_takes_it_back(browser: Browser) -> None:
    m = Window(browser, "manager")
    page = m.open("tab-scheduler")
    page.click('[data-view="book"]')
    booked = page.evaluate("""async () => {
      const day = addDays(campusParts().date, 3), free = await api(`/api/v1/scheduler/free-rooms?tenant_id=${here()}&start_time=${day}T10:00&end_time=${day}T11:00&min_capacity=1`);
      const room = (free.rooms || free)[0];
      await send("POST", "/api/v1/scheduler/book", { course_code: "Agent test", title: "Agent test", min_capacity: 5, preferred_space_id: room.space_id, start_time: `${day}T10:00`, end_time: `${day}T11:00` });
      await send("POST", "/api/v1/work-orders", { space_id: room.space_id, description: "Ceiling" });
      return room.code; }""")
    page = m.open("tab-agent")
    page.get_by_role("button", name="Look now").click()
    row = page.locator("#agentOpen li", has_text="Agent test")
    expect(row).to_contain_text(f"{booked} is closed")
    row.get_by_role("button", name="Do it").click()
    past = page.locator("#agentPast li", has_text="Agent test")
    expect(past).to_contain_text("checked")
    past.get_by_role("button", name="Take it back").click()
    expect(past).to_contain_text("Taken back")
    expect(past).not_to_contain_text("checked")
    page.select_option("#agentForm [name=mode]", "ACT")
    page.check("#agentForm [name=kind_CLOSED_ROOM]")
    page.locator("#agentForm").get_by_role("button", name="Save").click()
    expect(page.locator("#agentForm")).to_contain_text("Saved")
    assert not m.errors, m.errors


def signing_in_with_a_password_on_an_own_server(browser: Browser) -> None:
    """Its own server, because a shared one never has passwords."""
    global base
    shared = base
    with tempfile.TemporaryDirectory() as folder:
        port = _free_port()
        server = _start(folder, port, TEST_CAMPUS_PASSWORDS="1")
        try:
            base = f"http://localhost:{port}"
            admin = Window(browser, "institution-owner")
            page = admin.open("tab-governance")
            row = page.locator("#govOrgMembersList li", has_text="teacher-2@test.invalid")
            row.get_by_role("button", name="Code for").click()
            page.get_by_role("button", name="Make the code").click()
            code = page.locator("#signInCodeBox .code").inner_text()

            t = Window(browser)
            t.page.goto(base)
            form = t.page.locator("#passwordForm")
            expect(form).to_be_visible()
            expect(t.page.locator("#googleSignIn")).to_be_hidden()
            t.page.get_by_role("button", name="I have a code").click()
            form.get_by_label("Email").fill("teacher-2@test.invalid")
            form.get_by_label("Code from your admin").fill(code)
            form.get_by_label("Choose a password").fill("three quiet green chairs")
            form.get_by_role("button", name="Sign in").click()
            expect(t.page.locator("#roomMap .room").first).to_be_attached(timeout=10000)
            assert "tab-governance" not in t.sections()
            assert not t.errors, t.errors

            again = Window(browser)
            again.page.goto(base)
            form = again.page.locator("#passwordForm")
            form.get_by_label("Email").fill("teacher-2@test.invalid")
            form.get_by_label("Password").fill("not the right one")
            form.get_by_role("button", name="Sign in").click()
            expect(again.page.locator("body")).to_contain_text("not right")
            form.get_by_label("Password").fill("three quiet green chairs")
            form.get_by_role("button", name="Sign in").click()
            expect(again.page.locator("#roomMap .room").first).to_be_attached(timeout=10000)
        finally:
            base = shared
            server.terminate()
            server.wait(timeout=15)


# ---- branches in other places ---------------------------------------------------------------
def a_branch_in_another_country(browser: Browser) -> None:
    """An admin with one campus adds one in London and one in New York, fills London, and a student looks around there."""
    admin = Window(browser, "institution-owner")
    page = admin.page
    assert "tab-branches" not in admin.sections(), "one campus, and still a section for branches"
    expect(page.locator("#branchButton")).to_be_hidden()
    admin.open("tab-org-vault")
    page.click("#branchStart button")
    expect(page.locator("#branchesFirst")).to_contain_text("First say where you are")
    page.click('#branchesFirst [data-act="editBranch"]')
    form = page.locator("dialog.window form")
    form.locator("[name=name]").fill("Ahmedabad")
    form.locator("[name=country]").select_option("IN")
    assert form.locator("[name=timezone]").input_value() == "Asia/Kolkata", "a country with one time zone, and it was not chosen"
    form.get_by_role("button", name="Save").click()
    expect(page.locator("#branchesFirst")).to_contain_text("Add your first branch")

    def add(name: str, country: str, zone: str = "", email: str = "") -> None:
        page.locator('#tab-branches [data-act="addBranch"]:visible').first.click()
        form.locator("[name=name]").fill(name)
        form.locator("[name=country]").select_option(country)
        if zone:
            assert form.locator("[name=timezone]").input_value() == "", f"{country} has several time zones, and one was chosen without asking"
            form.locator("[name=timezone]").select_option(zone)
        form.locator("[name=admin_email]").fill(email)
        form.get_by_role("button", name="Add it").click()
        expect(page.locator("#branchList h3", has_text=name)).to_be_visible(timeout=10000)
        expect(page.locator("dialog.window")).to_have_count(0)

    add("London", "GB")
    add("New York", "US", "America/New_York")
    expect(page.locator("#branchesCount")).to_have_text("3 branches in 3 countries")
    expect(page.locator("#branchMap .branch-dot")).to_have_count(3)
    assert "tab-branches" in admin.sections()
    box = page.locator("#branchMap").bounding_box()
    dot = page.locator("#branchMap .branch-dot", has=page.locator("title", has_text="London")).locator("circle").last.bounding_box()
    assert 0.46 < (dot["x"] + dot["width"] / 2 - box["x"]) / box["width"] < 0.54, f"London is not in the middle of the map: {dot} in {box}"
    london = page.locator(".branch-card", has=page.locator("h3", has_text="London"))
    there = page.evaluate("() => new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/London', hour: '2-digit', minute: '2-digit' }).format(new Date())")
    assert there[:2] in london.inner_text(), f"{there} is not on the card: {london.inner_text()}"

    london.get_by_role("button", name="Open", exact=True).click()
    expect(page.locator("#branchButton")).to_contain_text("London")
    expect(page.locator("#firstStep")).to_contain_text("add your first building")
    page.evaluate("""async () => {
      const { building } = await send("POST", `/api/v1/campus/${here()}/buildings`, { name: "Thames House", floors_count: 1 });
      await send("POST", `/api/v1/spatial/${here()}/units`, { building_id: building.building_id, floor_number: 1, code: "T101", name: "River room", capacity: 40 });
      await refreshState();
    }""")
    expect(page.locator("#roomMap .room")).to_have_count(1)
    assert page.evaluate("() => clock(new Date())")[:2] == there[:2] or there.endswith("59"), "the page does not use London's clock"
    page.reload()
    expect(page.locator("#branchButton")).to_contain_text("London", timeout=10000)  # still there after a reload
    page.click("#branchButton")
    page.locator(".branch-card", has=page.locator("h3", has_text="Ahmedabad")).get_by_role("button", name="Open", exact=True).click()
    expect(page.locator("#branchButton")).to_contain_text("Ahmedabad")
    assert page.locator("#roomMap .room").count() > 5
    assert not admin.errors, admin.errors
    admin.close()

    phone = Window(browser, "student", PHONE)
    page = phone.page
    phone.open("tab-branches")
    assert page.evaluate("() => document.documentElement.scrollWidth - innerWidth") <= 1, "the branches are wider than the phone"
    expect(page.locator("#btnAddBranch")).to_be_hidden()
    page.locator("#branchMap .branch-dot", has=page.locator("title", has_text="London")).locator("circle").first.tap()
    expect(page.locator(".branch-card")).to_have_count(1)
    page.locator(".branch-card").get_by_role("button", name="Open", exact=True).click()
    expect(page.locator("#roomMap .room strong")).to_have_text("T101")
    page.click("#btnMenu")
    expect(page.locator("#authControls")).to_contain_text("Visitor in this branch")
    page.keyboard.press("Escape")
    expect(page.locator("#voiceTopbarBtn")).to_be_hidden()  # visitors ask in writing
    seen = phone.sections()
    assert set(seen) == {"tab-command", "tab-scheduler", "tab-wayfinding", "tab-ai", "tab-spatial-stage5", "tab-branches"}, seen
    for section in seen:
        phone.open(section)
        page.wait_for_timeout(600)
        wide, low, bare = (page.evaluate(what) for what in (TOO_WIDE, TOO_LOW, NO_LABEL))
        assert wide["page"] <= 0 and not wide["found"] and not low and not bare, f"{section}: {wide}, too low {low}, without a label {bare}"
    phone.open("tab-ai")
    page.fill("#chatPrompt", "Which rooms are free in Ahmedabad?")
    page.keyboard.press("Enter")
    expect(page.locator("#chatHistory")).to_contain_text("Ahmedabad (", timeout=10000)
    assert not phone.errors, phone.errors
    phone.close()

    admin = Window(browser, "institution-owner")
    admin.open("tab-branches")
    admin.page.locator(".branch-card", has=admin.page.locator("h3", has_text="New York")).get_by_role("button", name="Close", exact=True).click()
    admin.page.get_by_role("button", name="Close it").click()
    expect(admin.page.locator(".branch-card", has=admin.page.locator("h3", has_text="New York"))).to_contain_text("Closed")
    expect(admin.page.locator("#branchMap .branch-dot")).to_have_count(2)
    assert not admin.errors, admin.errors
    admin.close()


def the_page_to_try_branches(browser: Browser) -> None:
    """scripts/make_branches_tryout.py: one file, also inside another page that gives it no rights, on a phone."""
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "try.html"
        subprocess.run([sys.executable, str(ROOT / "scripts" / "make_branches_tryout.py"), str(file)], check=True, env={**os.environ, "PYTHONPATH": str(ROOT)}, timeout=120)
        for size in (LAPTOP, PHONE):
            context = browser.new_context(viewport=size, is_mobile=size is PHONE, has_touch=size is PHONE)
            outer = context.new_page()
            errors: list[str] = []
            outer.on("pageerror", lambda e, errors=errors: errors.append(str(e)))
            outer.on("request", lambda r, errors=errors: errors.append(f"asked for {r.url[:100]}") if r.url.startswith("http") else None)
            outer.set_content('<style>body{margin:0}iframe{border:0;width:100vw;height:100vh}</style><iframe sandbox="allow-scripts"></iframe>')
            outer.evaluate("(text) => { document.querySelector('iframe').srcdoc = text; }", file.read_text())
            inner = outer.frame_locator("iframe")
            expect(inner.locator("#branchesCount")).to_have_text("16 branches in 14 countries", timeout=20000)
            assert inner.locator("#branchMap .branch-dot").count() >= 8
            wide = outer.frames[1].evaluate(TOO_WIDE)
            assert wide["page"] <= 0 and not wide["found"], wide
            inner.locator(".branch-card", has=inner.locator("h3", has_text="Tokyo")).get_by_role("button", name="Open", exact=True).click()
            expect(inner.locator("#branchButton")).to_contain_text("Tokyo")
            expect(inner.locator("#roomMap .room").first).to_be_visible()
            unanswered = outer.frames[1].evaluate("() => window.unanswered")
            assert not unanswered and not errors, f"{unanswered} {errors}"
            context.close()


def a_booking_on_a_phone_answers_every_tap(browser: Browser) -> None:
    """On a slow line the button shows that it is at work, and the field that is still empty is not hidden under the bar at the top."""
    a = Window(browser, "teacher", {"width": 390, "height": 844})
    page = a.open("tab-scheduler")
    page.locator('#bookingViews [data-view="book"]').click()
    day = (date.today() + timedelta(days=9)).isoformat()
    for name, value in {"date": day, "start": "18:00", "end": "19:00", "people": "20"}.items():
        page.fill(f'#bookingForm [name="{name}"]', value)
    page.get_by_role("button", name="Show free rooms").tap()
    first = page.locator('#bookingResult [data-act="bookThis"]').first
    first.tap()  # nobody has said yet what it is for
    title = page.locator('#bookingForm [name="title"]')
    expect(title).to_be_focused()
    page.wait_for_timeout(400)
    assert title.evaluate("(e) => { const b = e.getBoundingClientRect(); return document.elementFromPoint(b.left + 20, b.top + 4) === e; }"), "the empty field lies under the bar"
    title.fill("Slow line")
    held = []  # the line is slow: the question waits here until it is let go
    page.route("**/api/v1/scheduler/book", held.append)
    first.tap()
    working = page.locator('#bookingResult .btn[aria-busy="true"]')
    expect(working).to_be_disabled()
    assert working.evaluate("(e) => getComputedStyle(e, '::after').content") != "none", "nothing shows that the button is at work"
    held.pop().continue_()
    expect(page.locator("#bookingResult h3")).to_contain_text("Booked: Slow line")
    expect(page.locator('[aria-busy="true"]')).to_have_count(0)
    page.locator('#bookingResult [data-act="cancelBooking"]').tap()
    page.get_by_role("button", name="Cancel the booking").tap()
    expect(page.locator("#toast")).to_have_text("The booking is cancelled.")
    assert not a.errors, a.errors


def the_focus_goes_back_to_the_button(browser: Browser) -> None:
    """Whoever uses the keyboard goes on where they were when a window closes, and is not sent to the top of the page."""
    w = Window(browser, "institution-owner")
    page = w.open("tab-year")
    at = "() => document.activeElement.dataset.act || document.activeElement.tagName"
    add = page.locator("#tab-year .section-head [data-act='yearAdd']")
    for close in ("Escape", "Cancel"):
        add.focus()
        page.keyboard.press("Enter")
        window = page.locator("dialog.window[open]")
        expect(window).to_be_visible()
        page.keyboard.press("Tab")
        page.keyboard.press("Escape") if close == "Escape" else window.get_by_role("button", name="Cancel").press("Enter")
        expect(window).to_have_count(0)
        page.wait_for_timeout(200)
        assert page.evaluate(at) == "yearAdd", f"{close}: {page.evaluate(at)}"
    # a question that the action waits for
    page.evaluate("""() => { actions.probeAsk = async () => { await new Promise((r) => setTimeout(r, 100)); await ask("Really?", "", "Yes"); };
      document.querySelector("#tab-year .section-head").insertAdjacentHTML("beforeend", '<button type="button" data-act="probeAsk">Probe</button>'); }""")
    page.locator("[data-act='probeAsk']").focus()
    page.keyboard.press("Enter")
    expect(page.locator("dialog.window[open]")).to_be_visible()
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    assert page.evaluate(at) == "probeAsk", page.evaluate(at)
    assert not w.errors, w.errors


def an_empty_field_says_so_until_it_is_filled(browser: Browser) -> None:
    """The browser's own bubble is gone in a moment or not seen on a phone, and then the button seems to do nothing."""
    a = Window(browser, "teacher", {"width": 390, "height": 664})
    page = a.open("tab-scheduler")
    page.locator('#bookingViews [data-view="book"]').click()
    for name, value in {"date": (date.today() + timedelta(days=9)).isoformat(), "start": "18:00", "end": "19:00", "people": "20"}.items():
        page.fill(f'#bookingForm [name="{name}"]', value)
    asked = []
    page.on("request", lambda r: asked.append(r.url) if r.method == "POST" else None)
    title, says, book = page.locator('#bookingForm [name="title"]'), page.locator("#bookingForm .field-wrong"), page.get_by_role("button", name="Book the room")
    for _ in range(2):  # and a second tap does not write it twice
        book.tap()
        expect(says).to_have_text("Still empty: What is it for?")
        expect(says).to_be_in_viewport()
        expect(title).to_be_focused()
        expect(title).to_have_attribute("aria-invalid", "true")
    page.wait_for_timeout(1500)
    expect(says).to_be_visible()
    assert not asked, asked
    title.press_sequentially("Revision")
    expect(says).to_have_count(0)
    page.fill('#bookingForm [name="people"]', "0")
    book.tap()
    expect(says).to_have_count(1)  # wrong instead of empty: the browser's words
    expect(says).not_to_contain_text("Still empty")
    page.fill('#bookingForm [name="people"]', "20")
    book.tap()
    expect(page.locator("#bookingResult h3")).to_contain_text("Booked: Revision")
    page.locator('#bookingResult [data-act="cancelBooking"]').tap()
    page.get_by_role("button", name="Cancel the booking").tap()
    expect(page.locator("#toast")).to_have_text("The booking is cancelled.")
    assert not a.errors, a.errors


def the_window_of_a_room_does_not_block_the_next_page(browser: Browser) -> None:
    """On a phone the room opens in a window over the page. A button in it that leads to another page left it open there, unseen, and no tap counted any more."""
    a = Window(browser, "teacher", {"width": 390, "height": 664})
    page = a.open("tab-command")
    code = page.evaluate("() => state.data.spaces.find((s) => roomButtons(s).some((b) => b.act === 'bookRoom')).code")
    for act, there in (("bookRoom", "bookingForm"), ("roomTimetable", "viewTimetable")):
        page.locator('#tab-command .room[data-act="openRoom"]', has_text=code).first.tap()
        expect(page.locator("#roomPanel")).to_be_visible()
        page.locator(f'#roomPanel [data-act="{act}"]').tap()
        expect(page.locator(f"#{there}")).to_be_visible()
        page.locator('#bookingViews [data-view="mine"]').tap(timeout=5000)
        expect(page.locator('#bookingViews [data-view="mine"]')).to_have_attribute("aria-pressed", "true")
        a.open("tab-command")
    page.locator('#tab-command .room[data-act="openRoom"]', has_text=code).first.tap()
    page.locator('#roomPanel [data-act="bookRoom"]').tap()
    page.locator('#bookingForm [name="title"]').fill("From the room")
    page.get_by_role("button", name="Book the room").tap()
    expect(page.locator("#bookingResult")).not_to_be_empty()
    assert not a.errors, a.errors


def the_year_is_there_before_a_day_is_added(browser: Browser) -> None:
    """On a slow line somebody presses "Add a day or an event" before the calendar has arrived: the window still opens."""
    w = Window(browser, "institution-owner")
    held = []
    w.page.route("**/api/v1/year/**", held.append)
    w.page.click('#phaseTabs [data-tab="tab-year"]')
    w.page.locator("#tab-year .section-head [data-act='yearAdd']").click()
    w.page.wait_for_timeout(200)
    expect(w.page.locator("#toast")).to_be_hidden()
    while held:
        held.pop().continue_()
        w.page.wait_for_timeout(200)
    expect(w.page.locator("dialog.window[open]")).to_be_visible()
    expect(w.page.locator("#toast")).to_be_hidden()
    assert not w.errors, w.errors


def the_section_is_called_after_what_is_left(browser: Browser) -> None:
    w = Window(browser, "institution-owner")
    page = w.page
    tab, off = page.locator('[data-tab="tab-vertical-ops"]').first, "async (off) => { await send('PUT', `/api/v1/institution/${here()}/parts`, { parts_off: off }); await refreshState(); }"
    try:
        page.evaluate(off, ["visitors"])
        page.reload()
        expect(tab).to_have_text("Shifts")
        expect(page.locator("#h-visitors")).to_have_text("Shifts")
    finally:
        page.evaluate(off, [])
    page.reload()
    expect(tab).to_have_text("Visitors and shifts")
    w.close()


CHECKS = [
    a_booking_on_a_phone_answers_every_tap, an_empty_field_says_so_until_it_is_filled, the_window_of_a_room_does_not_block_the_next_page, the_focus_goes_back_to_the_button, the_year_is_there_before_a_day_is_added, the_section_is_called_after_what_is_left,
    signed_out_shows_and_asks_nothing, every_role_loads_only_its_own_institution, slow_sign_in_still_gives_the_right_page, each_role_sees_what_it_can_use,
    signing_out_leaves_nothing, nothing_is_too_wide_on_a_phone, first_room_is_on_the_first_phone_screen, the_counters_add_up, works_with_the_keyboard,
    teacher_uses_and_frees_a_room, a_room_in_use_is_asked_for, door_code_opens_the_room_on_a_phone, qr_codes_occupy_and_free_a_room, classes_at_the_same_time_lie_side_by_side, teachers_with_the_same_name, a_cleared_short_name_is_not_done, a_changed_import_is_looked_at_again, a_larger_room_takes_the_warning_away, a_list_of_free_rooms_is_about_the_form, old_answers_go_when_the_form_changes, shifts_and_breaks, every_subject_has_its_colour, a_late_answer_does_not_hide_a_new_role, extra_roles_wait_for_their_list, booking_clash_and_cancel, timetable_by_day_and_week, a_holiday_makes_a_pause, rooms_for_many_classes_and_the_admin_approves, a_building_from_words_to_the_campus, a_drawing_becomes_a_building, a_new_plan_waits_for_its_list, an_open_list_stays_open, a_late_list_does_not_hide_a_new_plan, exams_from_the_list_to_the_timetable, students_have_a_seat_and_more_time, the_assistant_answers_from_a_document_and_asks_before_it_cancels, the_admin_sees_who_changed_what, the_agent_moves_a_class_and_takes_it_back, signing_in_with_a_password_on_an_own_server, timetable_files_are_looked_at_first, a_late_list_of_sources_leaves_the_form, own_data_is_found_and_brought_in, every_building_has_the_same_numbers,
    settings_that_arrive_late_undo_nothing, attendance_from_the_list_to_the_report, parts_plan_and_look, tasks_of_several_steps, looking_ahead_and_what_if, a_code_in_class_a_correction_and_a_forecast, empty_rooms_are_freed_and_given_back, own_storage_with_a_key_that_does_not_work,
    student_reports_a_fault_and_staff_repair_it, buildings_and_rooms_are_changed_and_deleted, another_building_is_never_mixed_with_the_last, places_are_added_found_and_booked, shifts_equipment_and_walking_times, visitor_from_request_to_leaving, advanced_tools_answer_in_words, admin_runs_the_institution, extra_rights_count_at_once, a_head_makes_roles_for_their_people, no_right_opens_a_page_that_is_refused, the_admin_chooses_who_answers_questions, voice_is_loaded_when_it_is_used,
    everything_has_a_name_for_a_screen_reader, platform_asks_and_the_admin_sees_it_first, new_institution_gets_one_first_step, door_tablet, nothing_from_the_data_runs_as_a_script,
    a_branch_in_another_country, the_page_to_try_branches,
]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _start(folder: str, port: int, **more: str) -> subprocess.Popen:
    """The test institution from a copy of the scripts folder, so that its data stays in `folder`."""
    shutil.copytree(ROOT / "scripts", f"{folder}/scripts")
    for name in ("backend", "frontend", "db"):
        os.symlink(ROOT / name, f"{folder}/{name}")
    log = open(f"{folder}/log.txt", "w")
    # Many windows in one minute is normal here, not an attack.
    env = {**os.environ, "PYTHONPATH": folder, "RATE_LIMIT_DEFAULT_RPM": "100000", "RATE_LIMIT_WRITE_RPM": "100000", "RATE_LIMIT_AUTH_RPM": "100000",
           "OPENAI_API_KEY": "none", "OPENAI_MODEL": "none", "ANTHROPIC_API_KEY": "", **more}  # to choose it; no check asks it anything
    server = subprocess.Popen([sys.executable, "scripts/test_campus.py", "--port", str(port)], cwd=folder, env=env, stdout=log, stderr=subprocess.STDOUT)
    for _ in range(120):
        if "Open http" in Path(f"{folder}/log.txt").read_text():
            return server
        if server.poll() is not None:
            break
        time.sleep(0.5)
    server.kill()
    raise SystemExit("The test institution did not start:\n" + Path(f"{folder}/log.txt").read_text()[-2000:])


def main() -> int:
    global base
    wanted = [c for c in CHECKS if not sys.argv[1:] or any(word in c.__name__ for word in sys.argv[1:])]
    failed = 0
    with tempfile.TemporaryDirectory() as folder:
        port = _free_port()
        server = _start(folder, port)
        base = f"http://localhost:{port}"
        urllib.request.urlopen(f"{base}/health/live", timeout=5).close()  # nosec B310 - our own server
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(executable_path=os.environ.get("CHROME_PATH") or None)
                for check in wanted:
                    began = time.time()
                    try:
                        check(browser)
                        print(f"  [PASS] {check.__name__} ({time.time() - began:.0f}s)", flush=True)
                    except Exception:
                        failed += 1
                        where, _, what = traceback.format_exc().partition("Error")
                        number = re.findall(r'test_daily_jobs.py", line (\d+), in', where)[-1]
                        print(f"  [FAIL] {check.__name__}, line {number}: {what.lstrip(": ")[:900]}", flush=True)
                    for context in browser.contexts:
                        context.close()
                browser.close()
        finally:
            server.terminate()
            server.wait(timeout=15)
    print(f"Daily jobs: {len(wanted) - failed}/{len(wanted)} passed.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())

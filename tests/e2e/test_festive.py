#!/usr/bin/env python3
"""
The year calendar and the animations in a real browser: what an administrator sets is there for everybody, it covers nothing, it is not there in
exams and attendance, it stands still for whoever wants that, and it is light, measured on the screen of a phone with a processor made slower.

    python tests/e2e/test_festive.py                 all checks
    python tests/e2e/test_festive.py speed           only those with this in their name
    PICTURES=folder python tests/e2e/test_festive.py and keep pictures of what was seen
"""

from __future__ import annotations

import os
import re
import sys
import tempfile
import time
import traceback
from pathlib import Path
from typing import Any

from playwright.sync_api import Browser, Page, expect, sync_playwright

sys.path.insert(0, os.path.dirname(__file__))
import test_daily_jobs as jobs  # noqa: E402 - from this folder

ADD = """async ({ scene, entry, more }) => {
  const day = campusParts().date;
  let id = "";
  if (entry) id = (await send("POST", `/api/v1/year/${here()}/entries`, { kind: "event", first_day: day, last_day: day, ...entry })).entry.day_id;
  const own = id ? { entry: id } : { first_day: day, last_day: day };
  return (await send("POST", `/api/v1/animations/${here()}/runs`, { scene, strip: true, doors: true, opening: false, ...own, ...more })).run?.run_id;
}"""
CLEAR = """async () => {
  const all = await (await fetch(`/api/v1/animations/${here()}/all`)).json();
  for (const r of all.runs) await send("DELETE", `/api/v1/animations/${here()}/runs/${r.run_id}`);
  const now = Number(campusParts().date.slice(0, 4));
  for (const y of [now, now + 1]) for (const e of (await (await fetch(`/api/v1/year/${here()}?year=${y}`)).json()).entries) await send("DELETE", `/api/v1/year/${here()}/entries/${e.day_id}`);
}"""
# Does the strip lie over anything that can be pressed or read, or does anything lie over the strip?
COVERS = """() => {
  const box = document.getElementById("festive").getBoundingClientRect();
  const inside = (el) => el.closest("#festive, #festiveBehind");
  const hits = [];
  for (const el of document.querySelectorAll("a, button, input, select, textarea, h1, h2, h3, p, li, td, label")) {
    if (inside(el) || !el.getClientRects().length || getComputedStyle(el).visibility === "hidden" || el.closest(".side, .toast")) continue;
    const r = el.getBoundingClientRect();
    if (r.width > 1 && r.height > 1 && r.left < box.right - 1 && box.left < r.right - 1 && r.top < box.bottom - 1 && box.top < r.bottom - 1) hits.push(`${el.tagName} ${el.id || el.textContent.trim().slice(0, 30)}`);
  }
  for (const b of document.querySelectorAll("#festive button:not(.hidden)")) { const r = b.getBoundingClientRect(); if (!b.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2))) hits.push(`${b.id} cannot be pressed`); if (r.width < 39 || r.height < 39) hits.push(`${b.id} is small`); }
  const behind = document.elementFromPoint(innerWidth - 4, innerHeight - 4);
  if (behind?.id === "festiveBehind") hits.push("the drawing behind the page takes the clicks");
  return { hits, height: box.height, wide: document.documentElement.scrollWidth - innerWidth, inner: innerWidth };
}"""


def picture(page: Page, name: str) -> None:
    folder = os.environ.get("PICTURES")
    if folder:
        Path(folder).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=f"{folder}/{name}.png")


def admin_adds(browser: Browser, scene: str, entry: dict[str, Any] | None = None, **more: Any) -> None:
    """The only thing in the calendar and the only animation from now on."""
    admin = jobs.Window(browser, "institution-owner")
    admin.page.evaluate(CLEAR)
    admin.page.evaluate(ADD, {"scene": scene, "entry": entry, "more": more})
    admin.close()


def strip(page: Page):
    return page.locator("#festive")


def skip(page: Page) -> None:
    """Away with the drawing over the whole page, as somebody does who wants to get on."""
    expect(page.locator("#festiveOpening")).to_be_visible(timeout=15000)
    page.keyboard.press("Escape")
    expect(page.locator("#festiveOpening")).to_have_count(0)


def frames(page: Page) -> int:
    return int(page.evaluate("() => festive.state().strip?.frames ?? -1"))


# ---- the calendar and an animation that belongs to an entry -----------------------------------------------------------------------------
def an_annual_function_from_the_form_to_everybody(browser: Browser) -> None:
    admin = jobs.Window(browser, "institution-owner")
    admin.page.evaluate(CLEAR)
    page = admin.open("tab-year")
    page.get_by_role("button", name="Add a day or an event").click()
    form = page.locator("dialog.window[open] form")
    form.locator('[name="name"]').fill("Annual function")
    form.get_by_role("button", name=re.compile("^Use: ")).click()
    today = page.evaluate("() => campusParts().date")
    form.get_by_label("First day").fill(today)
    form.get_by_label("Begins at").fill("17:30")
    form.locator('[name="place"]').fill("Main auditorium")
    expect(form.locator("canvas")).to_be_visible()
    picture(page, "1 an event with its animation")
    form.get_by_role("button", name="Add it").click()
    expect(page.locator("#yearList")).to_contain_text("Main auditorium")
    expect(strip(page)).to_contain_text("Annual function")
    picture(page, "2 the year calendar")
    assert not admin.errors, admin.errors
    for who in ("student", "teacher"):
        w = jobs.Window(browser, who)
        skip(w.page)
        expect(strip(w.page)).to_contain_text("Annual function")
        expect(strip(w.page)).to_contain_text("17:30, Main auditorium. Today.")
        w.open("tab-year")
        expect(w.page.locator("#yearList")).to_contain_text("Annual function")
        expect(w.page.get_by_role("button", name="Add a day or an event")).to_be_hidden()
        w.page.locator(".year-month td button").first.click()
        expect(w.page.locator("dialog.window[open]")).to_contain_text("Annual function")
        assert not w.errors, w.errors
        w.close()
    page.locator("#yearList").get_by_role("button", name=re.compile("^Take Annual function")).click()
    page.locator("dialog.window[open]").get_by_role("button", name="Take it off").click()
    expect(page.locator("#yearList")).to_contain_text("Nothing yet.")
    expect(strip(page)).to_be_hidden()


def weekly_days_off_and_festivals_from_the_list(browser: Browser) -> None:
    admin = jobs.Window(browser, "institution-owner")
    admin.page.evaluate(CLEAR)
    page = admin.open("tab-year")
    page.get_by_role("button", name="Weekly days off").click()
    form = page.locator("dialog.window[open] form")
    before = form.locator('[name="day6"]').input_value()
    form.locator('[name="day6"]').select_option("every")
    form.get_by_role("button", name="Save").click()
    expect(page.locator("#yearWeek")).to_contain_text("Sunday")
    page.locator('[data-act="yearStep"][data-by="1"]').click()
    expect(page.locator("#yearName")).to_have_text("2027")
    page.get_by_role("button", name="Add festivals and holidays").click()
    row = page.locator("dialog.window[open] li", has_text="Diwali").first
    row.locator("select").select_option("holiday")
    page.locator("dialog.window[open] [type=submit]").click()
    expect(page.locator("#yearList")).to_contain_text("Diwali")
    expect(page.locator('.year-month td.off button[title*="Diwali"]').first).to_be_visible()
    page.evaluate(CLEAR)
    page.locator('[data-act="yearPattern"]').click()
    page.locator('dialog.window[open] [name="day6"]').select_option(before)
    page.locator("dialog.window[open]").get_by_role("button", name="Save").click()
    page.wait_for_timeout(600)
    assert not admin.errors, admin.errors


# ---- it covers nothing ---------------------------------------------------------------------------------------------------------------------
def it_covers_nothing_on_any_page(browser: Browser) -> None:
    admin_adds(browser, "diwali", None, words="Happy Diwali", behind=True)
    wrong: list[str] = []
    for who, size in (("student", jobs.LAPTOP), ("student", jobs.PHONE), ("institution-owner", jobs.LAPTOP), ("institution-owner", {"width": 360, "height": 740})):
        w = jobs.Window(browser, who, size)
        expect(strip(w.page)).to_contain_text("Happy Diwali")
        for section in w.sections():
            w.page.evaluate("(id) => { openSection(id); scrollTo(0, 0); }", section)
            w.page.wait_for_timeout(400)
            at = f"{who} {size['width']}, {section}"
            if section in ("tab-exams", "tab-attendance"):
                expect(strip(w.page)).to_be_hidden()
                expect(w.page.locator("#festiveBehind")).to_be_hidden()
                continue
            expect(strip(w.page)).to_be_visible()
            found = w.page.evaluate(COVERS)
            wrong += [f"{at}: {hit}" for hit in found["hits"][:6]]
            if found["height"] > 170:
                wrong.append(f"{at}: the strip is {found['height']} high")
            if found["wide"] > 1 or found["inner"] > size["width"] + 1:  # a phone zooms out for a page that is too wide
                without = w.page.evaluate("() => { document.getElementById('festive').style.display = 'none'; const all = [innerWidth, document.documentElement.scrollWidth]; document.getElementById('festive').style.display = ''; return all; }")
                wrong.append(f"{at}: too wide, {found['inner']} and {found['wide']} more; without the strip {without}")
        w.open("tab-command")
        w.page.wait_for_timeout(600)
        picture(w.page, f"3 {who} {size['width']}")
        assert not w.errors, w.errors
        w.close()
    assert not wrong, "\n      ".join(wrong)


def it_steps_aside_for_an_emergency_notice(browser: Browser) -> None:
    admin_adds(browser, "holi", None, words="Happy Holi")
    w = jobs.Window(browser, "student")
    expect(strip(w.page)).to_be_visible()
    w.page.evaluate("() => { const n = document.querySelector('.law-notice'); if (!n) throw new Error('no notice'); n.classList.remove('hidden'); festive.place('tab-qr'); }")
    expect(strip(w.page)).to_be_hidden()


# ---- everybody can have it quieter ---------------------------------------------------------------------------------------------------------
def it_stands_still_hides_and_is_switched_off(browser: Browser) -> None:
    admin_adds(browser, "kites", None, words="Happy Uttarayan", behind=True)
    w = jobs.Window(browser, "student")
    page = w.page
    expect(strip(page)).to_be_visible()
    page.wait_for_timeout(1200)
    page.click("#festiveMove")
    page.wait_for_timeout(200)
    a = frames(page)
    page.wait_for_timeout(700)
    assert frames(page) == a > 3, "it goes on although somebody has stopped it"
    page.click("#festiveMove")
    page.wait_for_timeout(700)
    assert frames(page) > a, "it does not move again"
    page.evaluate("() => document.body.classList.add('has-large')")  # a building in 3D or a plan over the whole page
    page.wait_for_timeout(200)
    a = frames(page)
    page.wait_for_timeout(700)
    assert frames(page) == a, "it is drawn although something lies over the page"
    page.evaluate("() => document.body.classList.remove('has-large')")
    page.wait_for_timeout(700)
    assert frames(page) > a, "it does not go on afterwards"
    page.click("#festiveHide")
    expect(strip(page)).to_be_hidden()
    page.reload()
    expect(page.locator("#roomMap .room").first).to_be_attached(timeout=10000)
    page.wait_for_timeout(1200)
    expect(strip(page)).to_be_hidden()
    page.evaluate("() => { const s = document.getElementById('animationsSelect'); s.value = 'still'; s.dispatchEvent(new Event('change', { bubbles: true })); }")
    expect(strip(page)).to_be_visible()
    page.wait_for_timeout(700)
    assert frames(page) == 0 and not page.locator("#festiveMove").is_visible() and not page.locator("#festiveBehind").is_visible(), "still is not still"
    page.evaluate("() => { const s = document.getElementById('animationsSelect'); s.value = 'off'; s.dispatchEvent(new Event('change', { bubbles: true })); }")
    page.reload()
    page.wait_for_timeout(2000)
    expect(strip(page)).to_be_hidden()
    assert not w.errors, w.errors


def less_motion_on_the_device_is_a_still_picture(browser: Browser) -> None:
    admin_adds(browser, "kites", None, words="Happy Uttarayan", behind=True)
    w = jobs.Window(browser, "student")
    w.page.emulate_media(reduced_motion="reduce")
    w.page.reload()
    expect(strip(w.page)).to_contain_text("Uttarayan")
    w.page.wait_for_timeout(1000)
    assert frames(w.page) == 0, "it moves although the device asks for less motion"
    colours = w.page.evaluate("() => { const c = document.getElementById('festiveCanvas'); const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; const s = new Set(); for (let i = 0; i < d.length; i += 40) s.add(d[i] << 16 | d[i + 1] << 8 | d[i + 2]); return s.size; }")
    assert colours > 20, "the still picture is empty"


# ---- over the whole page ---------------------------------------------------------------------------------------------------------------------
def once_a_day_it_covers_the_page_and_goes_at_a_touch(browser: Browser) -> None:
    admin_adds(browser, "christmas", None, words="Merry Christmas", opening=True)
    for size in (jobs.LAPTOP, jobs.PHONE):
        w = jobs.Window(browser, "student", size)
        page = w.page
        layer = page.locator("#festiveOpening")
        expect(layer).to_be_visible(timeout=15000)
        page.wait_for_timeout(1800)
        assert page.evaluate("() => { const r = document.querySelector('#festiveOpening canvas').getBoundingClientRect(); return r.width >= innerWidth && r.height >= innerHeight; }")
        expect(page.get_by_role("button", name="Skip")).to_be_in_viewport()
        picture(page, f"8 opening {size['width']}")
        page.mouse.click(size["width"] / 2, size["height"] / 2)
        page.wait_for_timeout(2500)
        expect(layer).to_be_visible()  # the first touch belongs to the drawing
        picture(page, f"8 opening {size['width']} touched")
        page.mouse.click(size["width"] / 2, size["height"] / 2)
        expect(layer).to_have_count(0)
        page.reload()
        expect(strip(page)).to_contain_text("Merry Christmas", timeout=10000)
        page.wait_for_timeout(1500)
        expect(layer).to_have_count(0)  # once a day
        page.evaluate("() => document.getElementById('festiveAgain').click()")
        expect(layer).to_be_visible(timeout=5000)
        page.get_by_role("button", name="Skip").click()
        expect(layer).to_have_count(0)
        assert not w.errors, w.errors
        w.close()


def skip_works_before_the_drawing_is_ready(browser: Browser) -> None:
    """On a slow device the layer is on the screen before its drawing can move. Skip, a key and an emergency notice count from the first moment."""
    admin_adds(browser, "christmas", None, words="Merry Christmas", opening=True)
    w = jobs.Window(browser, "student")
    page = w.page
    layer = page.locator("#festiveOpening")
    skip(page)
    page.evaluate("""async () => { const draws = await festive.drawings(); const open = draws.open;
      draws.open = async (...all) => { await new Promise((r) => setTimeout(r, 2500)); window.openedLate = (window.openedLate || 0) + 1; return open(...all); }; }""")
    ways = {
        "Skip": lambda: page.get_by_role("button", name="Skip").click(),
        "a key": lambda: page.keyboard.press("Escape"),
        "a touch": lambda: page.mouse.click(300, 300),
        "switched off": lambda: page.evaluate("() => festive.choose('off')"),
    }
    for count, (name, way) in enumerate(ways.items(), 1):
        page.evaluate("() => document.getElementById('festiveAgain').click()")
        expect(layer).to_be_visible(timeout=5000)
        way()
        expect(layer, name).to_have_count(0, timeout=1000)
        page.wait_for_function("(n) => window.openedLate === n", arg=count)
        page.wait_for_timeout(700)
        expect(layer, name).to_have_count(0)  # and it does not come back when the drawing is ready
        assert not page.evaluate("() => festive.state().opening"), name
    assert not w.errors, w.errors
    w.close()


def it_goes_by_itself_and_stays_away_from_whoever_works(browser: Browser) -> None:
    admin_adds(browser, "winter", None, words="Winter break", opening=True)
    w = jobs.Window(browser, "student")
    expect(w.page.locator("#festiveOpening")).to_be_visible(timeout=15000)
    expect(w.page.locator("#festiveOpening")).to_have_count(0, timeout=16000)  # nobody has done anything
    assert not w.errors, w.errors
    for before in ("matchMedia('(prefers-reduced-motion: reduce)')", "localStorage.setItem('omnispace_animations', 'still')", "localStorage.setItem('omnispace_animations', 'off')", "addEventListener('DOMContentLoaded', () => dispatchEvent(new KeyboardEvent('keydown', { key: 'a' })))"):
        w.page.evaluate("() => localStorage.removeItem('omnispace_animations_opened')")
        w.page.emulate_media(reduced_motion="reduce" if "matchMedia" in before else "no-preference")
        context = w.page.context
        page = context.new_page()
        page.add_init_script(before)
        page.emulate_media(reduced_motion="reduce" if "matchMedia" in before else "no-preference")
        page.goto(w.page.url)
        expect(page.locator("#roomMap .room").first).to_be_attached(timeout=15000)
        page.wait_for_timeout(1500)
        assert page.locator("#festiveOpening").count() == 0, before
        page.close()


def every_norta_has_its_goddess(browser: Browser) -> None:
    admin = jobs.Window(browser, "institution-owner")
    admin.page.evaluate(CLEAR)
    admin.page.evaluate("""async () => {
      const day = (n) => new Date(Date.parse(campusParts().date) + n * 864e5).toISOString().slice(0, 10);
      const { entry } = await send("POST", `/api/v1/year/${here()}/entries`, { kind: "event", name: "Navratri", first_day: day(-4), last_day: day(4) });
      await send("POST", `/api/v1/animations/${here()}/runs`, { scene: "dance", entry: entry.day_id, strip: true, opening: true });
    }""")
    w = jobs.Window(browser, "student")
    expect(w.page.locator("#festiveOpening")).to_be_visible(timeout=15000)
    w.page.wait_for_timeout(1500)
    picture(w.page, "9 the fifth norta")
    w.page.mouse.click(600, 300)
    w.page.wait_for_timeout(3500)
    picture(w.page, "9 her pandal")
    w.page.keyboard.press("Escape")
    expect(strip(w.page)).to_contain_text("Fifth norta, Maa Skandamata")
    w.page.wait_for_timeout(900)
    assert frames(w.page) > 3 and not w.errors, w.errors


# ---- an institution's own, the sign-in page and the door ---------------------------------------------------------------------------------------
def an_own_animation_with_a_picture(browser: Browser) -> None:
    admin = jobs.Window(browser, "institution-owner")
    admin.page.evaluate(CLEAR)
    page = admin.open("tab-org-vault")
    page.locator('#ourAnimations [data-act="animationOwn"]').click()
    form = page.locator("dialog.window[open] form")
    form.locator('[name="name"]').fill("Kestrel week")
    shot = page.locator("#tenantName").screenshot()
    form.locator('input[type="file"]').first.set_input_files({"name": "our bird.png", "mimeType": "image/png", "buffer": shot})
    page.wait_for_timeout(900)
    picture(page, "4 an own animation")
    form.locator("[type=submit]").click()
    expect(page.locator("dialog.window[open] h2").first).to_contain_text("Show this animation")
    run = page.locator("dialog.window[open] form")
    run.locator('[name="words"]').fill("Kestrel week <img src=x onerror=alert(1)>")
    today = page.evaluate("() => campusParts().date")
    run.locator('[name="first_day"]').fill(today)
    run.locator('[name="last_day"]').fill(today)
    run.locator("[type=submit]").click()
    expect(strip(page)).to_contain_text("Kestrel week")
    w = jobs.Window(browser, "student", jobs.PHONE)
    w.page.wait_for_timeout(1500)
    picture(w.page, "5 the own animation over a phone")
    skip(w.page)
    expect(strip(w.page)).to_contain_text("Kestrel week <img src=x")  # words stay words
    w.page.wait_for_timeout(800)
    assert frames(w.page) > 3
    picture(w.page, "5 the own animation on a phone")
    assert not w.errors + admin.errors, w.errors + admin.errors


def the_owners_choice_is_on_the_sign_in_page(browser: Browser) -> None:
    owner = jobs.Window(browser, "platform-owner")
    owner.open("tab-governance")
    owner.page.evaluate("() => send('POST', '/api/v1/site-animations/runs', { scene: 'newyear', words: 'Happy new year', first_day: new Date(Date.now() - 864e5).toISOString().slice(0, 10), last_day: new Date(Date.now() + 864e5).toISOString().slice(0, 10), strip: true, behind: true, opening: false })")
    for size in (jobs.LAPTOP, jobs.PHONE):
        w = jobs.Window(browser, "", size)
        w.page.goto(jobs.base)
        expect(strip(w.page)).to_contain_text("Happy new year")
        expect(w.page.get_by_role("link", name="Sign in with Google")).to_be_in_viewport()
        w.page.wait_for_timeout(1500)
        found = w.page.evaluate(COVERS)
        assert not found["hits"] and found["wide"] <= 1, found
        assert frames(w.page) > 3 and w.page.evaluate("() => { const c = document.getElementById('festiveBehind').getBoundingClientRect(); return c.width >= innerWidth && c.height >= innerHeight; }"), "the drawing does not fill the sign-in page"
        assert [u for u in w.asked if u.startswith("/api/")] == ["/api/auth/me"], "it asks for more than who is signed in"
        picture(w.page, f"6 sign-in page {size['width']}")
        assert not w.errors, w.errors
        w.close()
    left = owner.page.evaluate("async () => { const at = '/api/v1/site-animations'; for (const r of (await (await fetch(`${at}/all`)).json()).runs) await send('DELETE', `${at}/runs/${r.run_id}`); return (await (await fetch(`${at}/all`)).json()).runs.length; }")
    assert left == 0


def it_is_on_the_tablet_at_a_door(browser: Browser) -> None:
    admin_adds(browser, "stage", {"name": "Annual function", "start": "17:30", "place": "Main auditorium"}, opening=True)
    m = jobs.Window(browser, "manager")
    link = m.page.evaluate("() => send('POST', '/api/v1/auth/kiosk-tokens', { space_id: state.data.spaces[0].space_id }).then((r) => `/kiosk/${r.tenant_id}/${r.space_id}#token=${encodeURIComponent(r.kiosk_token)}`)")
    door = jobs.Window(browser, "", {"width": 1024, "height": 768})
    door.page.goto(jobs.base + link)
    expect(door.page.locator("#kioskRoomCode")).not_to_have_text("")
    expect(strip(door.page)).to_contain_text("Annual function", timeout=10000)
    assert door.page.locator("#festiveOpening").count() == 0, "a door is never covered"
    found = door.page.evaluate(COVERS)
    assert not found["hits"] and found["wide"] <= 1, found
    picture(door.page, "7 at a door")
    assert not door.errors, door.errors


# ---- light -------------------------------------------------------------------------------------------------------------------------------------
def speed_on_a_slow_phone(browser: Browser) -> None:
    """A phone's screen (390 points wide, 3 dots a point), the processor six times slower, and no graphics chip: worse than any phone in use."""
    admin_adds(browser, "christmas", None, words="Merry Christmas", behind=True)
    context = browser.new_context(viewport=jobs.PHONE, has_touch=True, is_mobile=True, device_scale_factor=3)
    page = context.new_page()
    broken: list[str] = []
    page.on("console", lambda m: broken.append(m.text) if "Content Security Policy" in m.text else None)
    came: list[Any] = []
    page.on("requestfinished", lambda r: came.append(r) if "festive" in r.url or "/animations/" in r.url else None)
    page.goto(f"{jobs.base}/test-login/student")
    expect(page.locator("#festive")).to_contain_text("Christmas", timeout=15000)
    page.wait_for_timeout(500)
    scenes = sorted(u for u in (r.url.split("/festive/")[-1].split(".js")[0] for r in list(came) if "/festive/" in r.url and ".js" in r.url))
    assert scenes == ["christmas", "engine", "kit", "more", "run"], scenes  # of the 32 drawings only the one of the day
    print("    came because of it:", ", ".join(f"{r.url.split('/')[-1].split('?')[0]} {r.sizes()['responseBodySize'] / 1000:.1f} KB" for r in list(came)))
    slower = context.new_cdp_session(page)
    result = {}
    for times in (1, 6):
        slower.send("Emulation.setCPUThrottlingRate", {"rate": times})
        result[times] = page.evaluate("""async () => {
          const draws = await festive.drawings();
          festive.choose("off");
          const canvas = document.createElement("canvas");
          canvas.style.cssText = "position:fixed;left:0;top:0;width:390px;height:132px;z-index:9";
          document.body.append(canvas);
          const out = {};
          for (const scene of Object.keys(draws.scenes)) {
            await draws.ready(scene);
            const it = draws.run(canvas, { scene, words: "A day" });
            let [ticks, going, long, last] = [0, true, 0, performance.now()];
            const tick = (t) => { ticks += 1; long = Math.max(long, t - last); last = t; if (going) requestAnimationFrame(tick); };
            await new Promise((r) => setTimeout(r, 150));
            const [f, s, began] = [it.stats.frames, it.stats.spent, performance.now()];
            requestAnimationFrame((t) => { last = t; tick(t); });
            await new Promise((r) => setTimeout(r, 1100));
            going = false;
            const seconds = (performance.now() - began) / 1000;
            out[scene] = { ms: (it.stats.spent - s) / Math.max(1, it.stats.frames - f), pictures: (it.stats.frames - f) / seconds, busy: (it.stats.spent - s) / seconds / 1000, page: ticks / seconds, long, level: it.stats.level };
            it.stop();
            await new Promise((r) => setTimeout(r, 60));
          }
          canvas.remove();
          return out;
        }""")
    slower.send("Emulation.setCPUThrottlingRate", {"rate": 1})
    for times, scenes in result.items():
        ms = sorted((v["ms"], k) for k, v in scenes.items())
        busy = sorted((v["busy"], k) for k, v in scenes.items())
        smooth = sorted((v["page"], k) for k, v in scenes.items())
        print(f"    processor {times} times slower: one picture {ms[len(ms) // 2][0]:.1f} ms in the middle, {ms[-1][0]:.1f} ms at most ({ms[-1][1]}); the script is busy {100 * busy[len(busy) // 2][0]:.0f} % of the time, {100 * busy[-1][0]:.0f} % at most ({busy[-1][1]}); the page itself draws {smooth[0][0]:.0f} times a second at least ({smooth[0][1]}), {smooth[len(smooth) // 2][0]:.0f} in the middle; the longest wait between two is {max(v['long'] for v in scenes.values()):.0f} ms; made simpler by itself: {', '.join(k for k, v in scenes.items() if v['level']) or 'none'}")
    assert not broken, broken[:3]
    assert max(v["busy"] for v in result[1].values()) < 0.3, "too much work for a computer"
    context.close()


CHECKS = [
    an_annual_function_from_the_form_to_everybody, weekly_days_off_and_festivals_from_the_list, it_covers_nothing_on_any_page, it_steps_aside_for_an_emergency_notice,
    it_stands_still_hides_and_is_switched_off, less_motion_on_the_device_is_a_still_picture, skip_works_before_the_drawing_is_ready, once_a_day_it_covers_the_page_and_goes_at_a_touch,
    it_goes_by_itself_and_stays_away_from_whoever_works, every_norta_has_its_goddess, an_own_animation_with_a_picture, the_owners_choice_is_on_the_sign_in_page,
    it_is_on_the_tablet_at_a_door, speed_on_a_slow_phone,
]


def main() -> int:
    wanted = [c for c in CHECKS if not sys.argv[1:] or any(word in c.__name__ for word in sys.argv[1:])]
    failed = 0
    with tempfile.TemporaryDirectory() as folder:
        port = jobs._free_port()
        server = jobs._start(folder, port)
        jobs.base = f"http://localhost:{port}"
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
                        print(f"  [FAIL] {check.__name__}: {traceback.format_exc()[-1800:]}", flush=True)
                        for n, context in enumerate(browser.contexts):
                            for page in context.pages:
                                picture(page, f"failed {check.__name__} {n}")
                    for context in browser.contexts:
                        context.close()
                browser.close()
        finally:
            server.terminate()
            server.wait(timeout=15)
    print(f"Animations and year calendar: {len(wanted) - failed}/{len(wanted)} passed.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())

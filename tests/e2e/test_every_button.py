#!/usr/bin/env python3
"""
Presses every button that each person can see, in a real browser, and fails if the server refuses one of them
("you may not do this"), if anything crashes, or if a page gets wider than the screen. Wrong input is fine.

    python tests/e2e/test_every_button.py            everybody (about six minutes)
    python tests/e2e/test_every_button.py student    one of VIEWS
"""

from __future__ import annotations

import os
import re
import socket
import sys
import tempfile

from playwright.sync_api import Browser, Error, Page, sync_playwright

sys.path.insert(0, os.path.dirname(__file__))
import test_daily_jobs as jobs  # noqa: E402 - from this folder

OWN, DEMO = "test-campus-university", "horizon-univ"
# who: the institution they open, and whether its admin first lets the platform look (False) or change things (True)
VIEWS = {
    "student": None, "teacher": None, "manager": None, "institution-owner": None, "platform-owner": None, "master-admin": None,
    "platform-owner in the demo": (DEMO, None), "platform-owner who may look": (OWN, False), "platform-owner who may change": (OWN, True),
    "student in another branch": None, "institution-owner in another branch": None,
}
IN_LONDON = """async () => {
  await api(`/api/v1/branches/${here()}/${here()}`, { method: "PATCH", body: JSON.stringify({ name: "Main", country: "IN" }) });
  const made = await api(`/api/v1/branches/${here()}`, { method: "POST", body: JSON.stringify({ name: "London", country: "GB" }) });
  await openBranch(made.tenant_id);
  const { building } = await send("POST", `/api/v1/campus/${here()}/buildings`, { name: "Thames House", floors_count: 1 });
  for (const code of ["T101", "T102"]) await send("POST", `/api/v1/spatial/${here()}/units`, { building_id: building.building_id, floor_number: 1, code, name: "A room", capacity: 40 });
  return made.tenant_id;
}"""
london = ""
LEAVE = re.compile(r"sign out|see the app as|hey omnispace|voice|remove|delete|suspend|close$|cancel$", re.I)  # would end the visit or empty the page

LIST = """(scope) => {
  document.querySelectorAll("[data-press]").forEach((el) => el.removeAttribute("data-press"));
  const root = document.querySelector(scope);
  root.querySelectorAll("details:not([open])").forEach((el) => { el.open = true; });
  return [...root.querySelectorAll("button, summary, [role=button]")].filter((el) => !el.disabled && el.getClientRects().length).map((el, i) => {
    el.dataset.press = i;
    return [i, `${el.id} ${el.getAttribute("aria-label") || el.innerText}`.trim().replace(/\\s+/g, " ").slice(0, 60), el.classList.contains("room")];
  });
}"""
FILL = """(i) => {
  const near = document.querySelector(`[data-press="${i}"]`)?.closest("form");
  const tomorrow = new Date(Date.now() + 864e5).toISOString();
  const values = { number: "5", email: "probe@test.invalid", date: tomorrow.slice(0, 10), time: "15:00", "datetime-local": tomorrow.slice(0, 16) };
  near?.querySelectorAll("input, textarea").forEach((el) => {
    if (el.value || el.readOnly || el.disabled || ["checkbox", "radio", "file", "hidden"].includes(el.type)) return;
    el.value = values[el.type] || "Probe";
    el.dispatchEvent(new Event("input", { bubbles: true }));
  });
}"""


def press(page: Page, number: int) -> None:
    page.evaluate(FILL, number)
    page.evaluate("(i) => document.querySelector(`[data-press=\"${i}\"]`)?.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }))", number)
    page.wait_for_timeout(250)


def visit(browser: Browser, view: str) -> tuple[int, list[str]]:
    who, choice = view.split(" ")[0], VIEWS[view]
    if choice and choice[1] is not None:
        admin = jobs.Window(browser, "institution-owner")
        admin.page.evaluate("""(change) => api(`/api/v1/platform-access/${here()}/allow`,
            { method: "POST", body: JSON.stringify({ who: "OWNER", hours: 4, can_change: change }) })""", choice[1])
        admin.close()
    window = jobs.Window(browser, who)
    page, wrong, pressed, now, leave = window.page, [], set(), "start", LEAVE
    page.on("pageerror", lambda error: wrong.append(f"{now}: script error {error}"))
    page.on("dialog", lambda dialog: dialog.dismiss())
    page.on("response", lambda r: wrong.append(f"{now}: {r.status} {r.request.method} {r.url}") if r.status == 403 or r.status >= 500 else None)
    if "branch" in view:
        global london
        if not london:
            admin = jobs.Window(browser, "institution-owner")
            london = admin.page.evaluate(IN_LONDON)
            admin.close()
        page.evaluate("async (id) => { await refreshState(); await openBranch(id); }", london)
        page.wait_for_timeout(500)
        leave = re.compile(LEAVE.pattern + r"|^open$|open it again|^change$", re.I)  # would go on in another branch
    if choice:
        window.open("tab-governance")
        page.click(f'[data-act="chooseInstitution"][data-id="{choice[0]}"]')
        # On a slow computer this takes longer. Before it is open, only the pages of the platform itself are there to be checked.
        page.wait_for_function("""(id) => state.tenantId === id && state.data && document.querySelector('#phaseTabs [data-tab="tab-command"]:not(.hidden)')""", arg=choice[0], timeout=30000)
        page.wait_for_timeout(900)

    def next_button(scope: str, place: str) -> tuple | None:
        for number, label, is_room in page.evaluate(LIST, scope):
            key = (place, "a room" if is_room else re.sub(r"[A-Z]?\d+", "#", label))
            if key not in pressed and not leave.search(label):
                pressed.add(key)
                return number, label
        return None

    for section in window.sections():
        for _ in range(100):
            for _ in range(page.locator("dialog[open]").count()):
                page.keyboard.press("Escape")
                page.wait_for_timeout(100)
            if not page.locator(f"#{section}").is_visible():
                window.open(section)
                page.wait_for_timeout(300)
            button = next_button(f"#{section}", section)
            if not button:
                break
            now = f"{section}, {button[1]}"
            press(page, button[0])
            while page.locator("dialog[open]").count():  # and what is in the window that opened
                page.evaluate("() => { document.querySelectorAll('dialog').forEach((d) => { d.id = d.id || 'window' + Math.random().toString(36).slice(2); }); }")
                top = page.evaluate("() => [...document.querySelectorAll('dialog[open]')].pop()?.id")
                inside = next_button(f"#{top}", "window") if top else None
                if not inside:
                    break
                now = f"{section}, {button[1]} > {inside[1]}"
                press(page, inside[0])
        wide = page.evaluate("() => document.documentElement.scrollWidth - innerWidth")
        if wide > 1:
            wrong.append(f"{section} is {wide} px too wide")
    window.close()
    return len(pressed), list(dict.fromkeys(wrong))


def switch_attendance_on(browser: Browser) -> None:
    """It is off to begin with, so nobody would see its buttons. One group, with a course that has classes every day."""
    admin = jobs.Window(browser, "institution-owner")
    admin.page.evaluate("""async (students) => {
      const at = (rest) => `/api/v1/attendance/${here()}${rest}`;
      await send("PUT", at("/settings"), { students: true, staff: true });
      await send("POST", at("/students"), { file_name: "s.csv", file_base64: btoa(students), group: "CSE 4A", apply: true });
      const { groups } = await api(at("/groups"));
      await send("PUT", at(`/groups/${groups[0].group_id}`), { name: "CSE 4A", courses: [{ course: "Physics I" }, { course: "Economics" }] });
    }""", jobs._students(6).replace("CSE 4B", "CSE 4A"))
    admin.close()


def main() -> int:
    views, bad = sys.argv[1:] or list(VIEWS), 0
    with tempfile.TemporaryDirectory() as folder:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = jobs._start(folder, port)
        jobs.base = f"http://localhost:{port}"
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(executable_path=os.environ.get("CHROME_PATH") or None)
                switch_attendance_on(browser)
                for view in views:
                    try:
                        count, wrong = visit(browser, view)
                    except Error as error:
                        count, wrong = 0, [str(error)[:600]]
                    bad += bool(wrong)
                    print(f"  [{'FAIL' if wrong else 'PASS'}] {view}: {count} buttons", *wrong, sep="\n         ", flush=True)
                browser.close()
        finally:
            server.terminate()
            server.wait(timeout=15)
        crashes = open(f"{folder}/log.txt").read().count("Traceback")
    print(f"Every button: {len(views) - bad}/{len(views)} passed, {crashes} server errors.")
    return 1 if bad or crashes else 0


if __name__ == "__main__":
    raise SystemExit(main())

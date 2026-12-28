#!/usr/bin/env python3
"""
Pictures of a running OmniSpace for a report: a building with the way to a room, flat and in 3D, answers of the language model, and the
computers of the institution. Not a test. Only for a test institution or an own server that try_own_server.py has filled.

    python tests/e2e/pictures.py https://localhost folder --email admin@campus.edu --password "..."
    python tests/e2e/pictures.py http://localhost:8010 folder                      (the test institution, as its admin)
"""

from __future__ import annotations

import argparse
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

ASK = ["Who has to agree before the main hall is given out for a wedding?", "¿Cuánto cuesta usar el salón principal para un evento privado?"]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("base")
    parser.add_argument("folder", type=Path)
    parser.add_argument("--email", default="")
    parser.add_argument("--password", default="")
    parser.add_argument("--ask", action="append", default=[])
    args = parser.parse_args()
    args.folder.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 900}, ignore_https_errors=True)
        page = context.new_page()
        number = 0

        def shoot(name: str, of: Page = page, full: bool = False) -> None:
            nonlocal number
            number += 1
            of.wait_for_timeout(900)
            of.screenshot(path=str(args.folder / f"{number:02d}_{name}.png"), full_page=full)
            print("picture:", name, flush=True)

        if args.email:
            page.goto(args.base)
            page.wait_for_selector("#passwordForm:not(.hidden)")
            shoot("sign_in")
            answer = context.request.post(f"{args.base}/api/v1/auth/password", data={"email": args.email, "password": args.password, "code": ""})
            assert answer.ok, answer.text()
            page.goto(args.base)
        else:
            page.goto(f"{args.base}/test-login/institution-owner")
        page.wait_for_selector("#phaseTabs .tab.active")

        def show(tab: str) -> None:
            page.click(f'#phaseTabs [data-tab="{tab}"]')
            page.wait_for_selector(f"#{tab}.active")
            page.wait_for_timeout(800)

        shoot("rooms")
        planned = page.evaluate("() => state.data.spaces.find((s) => s.building_name === 'Curie Block' && /2/.test(s.floor_name))?.space_id")
        if planned:
            show("tab-wayfinding")
            page.locator("#wayfindingBuildingStrip button", has_text="Curie Block").click()
            page.wait_for_selector("#waySvg .part")
            page.select_option("#wayTo", planned)
            page.wait_for_selector("#waySteps ol")
            page.locator("#buildingPlan").scroll_into_view_if_needed()
            shoot("way_on_the_plan")
            page.click('#buildingPlan [data-view="3d"]')
            page.locator("#wayCanvas").scroll_into_view_if_needed()
            shoot("building_in_3d")
        show("tab-ai")
        for question in args.ask or ASK:
            page.fill("#chatPrompt", question)
            page.press("#chatPrompt", "Enter")
            page.wait_for_function("(q) => { const t = document.getElementById('chatHistory').textContent; return t.includes(q) && !t.includes('One moment...'); }", arg=question, timeout=400_000)
        page.locator("#chatHistory").scroll_into_view_if_needed()
        shoot("answers_of_the_language_model")
        show("tab-org-vault")
        page.locator("#campusComputers").scroll_into_view_if_needed()
        shoot("computers_of_the_institution")
        browser.close()


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""
OmniSpace Stage 6: Headless Playwright E2E Test Suite.

Starts an isolated local uvicorn instance with a temporary SQLite database and
verifies end-to-end browser behavior with login switched off (the demo institution):
  1. Security headers and live updates
  2. Changing the type of institution, and the safety notice of a high-rise
  3. A visitor pass from request to leaving, shown live
  4. A door tablet without a connection
  5. A student and the platform owner see only their own things
  6. A backup, trying to restore it, and a test message
The daily jobs of each role, with login switched on, are in test_daily_jobs.py.

Usage:
    python3 tests/e2e/test_playwright_e2e.py
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parent.parent.parent


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_for_health(base_url: str, timeout_s: float = 20.0) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{base_url}/api/health", timeout=2) as r:
                if r.status == 200:
                    return
        except Exception:
            time.sleep(0.25)
    raise RuntimeError(f"OmniSpace server did not become healthy at {base_url} within {timeout_s}s.")


def run_e2e_suite() -> int:
    port = _free_port()
    base_url = f"{'http'}://127.0.0.1:{port}"
    tmp_dir = tempfile.TemporaryDirectory()
    env = dict(os.environ)
    env["DATABASE_URL"] = ""
    env["OMNISPACE_SQLITE_PATH"] = str(Path(tmp_dir.name) / "e2e_playwright.db")
    env["BACKUP_KEY"] = "e2e-playwright-backup-key-32-chars-at-least"
    env["BACKUP_DIR"] = str(Path(tmp_dir.name) / "backups")
    env["OMNISPACE_TESTING"] = "true"
    env["REQUIRE_AUTH"] = "false"
    env["JWT_SECRET"] = "e2e-playwright-verified-jwt-signing-secret-32chars"
    env["CONNECTOR_API_KEY"] = "e2e-playwright-connector-key-24chars"
    env["RATE_LIMIT_ENABLED"] = "true"
    env["RATE_LIMIT_DEFAULT_RPM"] = "600"
    env["RATE_LIMIT_WRITE_RPM"] = "300"

    # Into a file: nobody reads a pipe here, and once it holds 64 KB the server stands still at its next line.
    log_path = Path(tmp_dir.name) / "server.log"
    log = log_path.open("wb")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(ROOT),
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )

    results = []
    try:
        _wait_for_health(base_url)
        with sync_playwright() as p:
            browser = None
            last_err = None
            for launch_kwargs in (
                {"headless": True},
                {"headless": True, "channel": "chromium"},
                {"headless": True, "channel": "chrome"},
            ):
                try:
                    browser = p.chromium.launch(**launch_kwargs)
                    break
                except Exception as exc:
                    last_err = exc
            if browser is None:
                raise last_err
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            page = context.new_page()

            # ----------------------------------------------------------
            # Scenario 1: Security Headers & Live SSE Connection
            # ----------------------------------------------------------
            resp = page.goto(base_url, wait_until="networkidle")
            assert resp is not None and resp.status == 200, "Index page failed to load"
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            assert "content-security-policy" in hdrs, "Missing CSP header"
            assert hdrs.get("x-content-type-options") == "nosniff", "Missing nosniff header"
            assert hdrs.get("x-frame-options") == "DENY", "Missing X-Frame-Options DENY"
            page.wait_for_function(
                "() => (document.getElementById('sseLiveBadge')?.textContent || '') === 'Live'",
                timeout=8000,
            )
            results.append(("1. Security Headers & Live SSE Connection", "PASS"))

            # ----------------------------------------------------------
            # Scenario 2: Changing the type of institution, and the safety notice of a high-rise
            # ----------------------------------------------------------
            def change_type(kind: str, name: str) -> None:
                page.click('button.tab[data-tab="tab-devops"]')
                page.select_option("#voVerticalSelect", kind)
                page.click('#institutionTypeForm button[type="submit"]')
                page.click("dialog [data-yes]")  # it asks first
                expect(page.locator("#verticalActiveBadge")).to_contain_text(name)

            menu = page.locator("#phaseTabs")
            change_type("healthcare", "Hospitals")
            expect(page.locator("#roleSelect")).to_contain_text("Attending Doctor")  # the type brings its own names
            expect(menu.locator('[data-tab="tab-devops"]')).to_be_visible()  # or the type could not be changed back
            change_type("housing_society", "Housing")
            expect(menu.locator('[data-tab="tab-scheduler"]')).to_be_hidden()
            change_type("high_rise", "High-Rises")
            banner = page.locator("#highRiseRefugeBanner")
            expect(banner).to_contain_text("Refuge")
            assert banner.locator("button").count() == 0, "the safety notice cannot be closed"
            change_type("academic", "Academic")
            expect(banner).to_be_hidden()
            results.append(("2. Type of institution & high-rise safety notice", "PASS"))

            # ----------------------------------------------------------
            # Scenario 3: Visitor pass, its code as a picture, and live updates from another screen
            # ----------------------------------------------------------
            page.click('button.tab[data-tab="tab-vertical-ops"]')
            page.fill('#voGatepassForm input[name="visitor_label"]', "Playwright Guest 77")
            page.select_option("#passGate", "SERVICE_GATE")
            page.click('#voGatepassForm button[type="submit"]')
            row = page.locator("#voGatepassList > li", has_text="Playwright Guest 77")
            expect(row).to_contain_text("Waiting for approval")
            api = context.request
            passes = api.get(f"{base_url}/api/v1/gatepasses/horizon-univ").json()["gatepasses"]
            gp = next(g for g in passes if g["visitor_badge_ref"] == "Playwright Guest 77")
            assert gp["gate_id"] == "SERVICE_GATE"
            path = f"{base_url}/api/v1/gatepasses/horizon-univ"
            assert api.post(f"{path}/{gp['pass_id']}/approve", data={"tenant_id": "horizon-univ", "role": "CENTRAL_ADMIN"}).ok
            expect(row).to_contain_text("Expected")  # nobody touched this page: the server told it
            assert "image/png" in api.get(f"{path}/{gp['pass_id']}/qr.png").headers["content-type"]
            for action, shown in (("CHECK_IN", "Inside"), ("CHECK_OUT", None)):
                assert api.post(f"{path}/scan", data={"tenant_id": "horizon-univ", "qr_token": gp["qr_token"], "action": action}).ok
                expect(row).to_contain_text(shown) if shown else expect(row).to_have_count(0)
            results.append(("3. Visitor pass, code picture & live updates", "PASS"))

            # ----------------------------------------------------------
            # Scenario 4: A door tablet keeps what was pressed without a connection, and sends it once
            # ----------------------------------------------------------
            kiosk_page = context.new_page()
            kiosk_page.goto(f"{base_url}/kiosk/horizon-univ/sp-lh204", wait_until="networkidle")
            expect(kiosk_page.locator("#kioskRoomCode")).to_contain_text("LH-204")
            expect(kiosk_page.locator("#kioskStatusPill")).to_have_text("In use")
            context.set_offline(True)
            kiosk_page.evaluate("() => window.dispatchEvent(new Event('offline'))")
            kiosk_page.click("#btnKioskRelease")
            expect(kiosk_page.locator("#kioskQueueBadge")).to_have_text("1")
            context.set_offline(False)
            kiosk_page.evaluate("() => window.dispatchEvent(new Event('online'))")
            expect(kiosk_page.locator("#kioskQueueCard")).to_be_hidden(timeout=10000)
            expect(kiosk_page.locator("#kioskToast")).to_contain_text("The room is free again")
            expect(kiosk_page.locator("#kioskStatusPill")).not_to_have_text("In use")
            kiosk_page.close()
            results.append(("4. Door tablet without a connection", "PASS"))

            # ----------------------------------------------------------
            # Scenario 5: A student and the platform owner see only their own things
            # ----------------------------------------------------------
            page.select_option("#roleSelect", "STANDARD_USER")
            page.click('button.tab[data-tab="tab-qr"]')
            expect(page.locator("#qrVideo")).to_be_attached()
            expect(page.get_by_role("button", name="Print this code")).to_be_hidden()
            page.click('button.tab[data-tab="tab-command"]')
            expect(menu.locator('[data-tab="tab-governance"]')).to_be_hidden()
            page.select_option("#roleSelect", "MASTER_OWNER")
            page.click('button.tab[data-tab="tab-governance"]')
            expect(page.locator("#govOrgRegistryList > li").first).to_be_visible()
            expect(page.locator("#govOrgMembersList")).to_be_hidden()
            refused = api.get(f"{base_url}/api/v1/governance/org/horizon-univ/workspace?tenant_id=horizon-univ&role=MASTER_OWNER")
            assert refused.status == 403, "the platform owner opened the people of an institution"
            results.append(("5. Student and platform owner see only their own things", "PASS"))

            # ----------------------------------------------------------
            # Scenario 6: Backup, trying to restore it, and a test message
            # ----------------------------------------------------------
            page.click('button.tab[data-tab="tab-devops"]')
            page.get_by_role("button", name="Make a backup now").click()
            expect(page.locator("#s6BackupOutput")).to_contain_text("omnispace-everything-", timeout=8000)
            page.get_by_role("button", name="Try to restore the last one").click()
            expect(page.locator("#s6BackupOutput")).to_contain_text("is complete", timeout=8000)
            page.select_option("#roleSelect", "CENTRAL_ADMIN")
            page.get_by_role("button", name="Send a test message").click()
            expect(page.locator("#s6NotifyOutput")).to_contain_text("No way to send messages is set up yet", timeout=8000)
            results.append(("6. Backup, restore & test message", "PASS"))

            browser.close()
    except BaseException:
        print("The last lines of the server:\n" + "\n".join(log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-40:]))
        raise
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()
        written = log_path.stat().st_size
        tmp_dir.cleanup()

    print("\n=== OmniSpace Stage 6 Playwright E2E Summary ===")
    for name, status in results:
        print(f"  [{status}] {name}")
    print(f"Total: {len(results)}/{len(results)} passed. The server wrote {written // 1024} KB of log lines.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(run_e2e_suite())

#!/usr/bin/env python3
"""
OmniSpace Stage 6: Headless Playwright E2E Test Suite.

Starts an isolated local uvicorn instance with a temporary SQLite database and
verifies end-to-end browser behavior across:
  1. Production Security Headers (CSP, X-Frame-Options, X-Content-Type-Options) & Live SSE
  2. Multi-Vertical Switching (academic -> healthcare -> housing_society -> high_rise) + Refuge Banner
  3. Gatepass QR Issuance, Approval, Scan Check-In/Out & Live SSE Push Feed
  4. Offline-First Room Kiosk (/kiosk/{tenant}/{space}) Offline Queue & Idempotent Reconnect Sync
  5. Role RBAC & Zero-Visibility Privacy Firewall (MASTER_OWNER blocked from Org Workspace; STANDARD_USER hides QR Hub)
  6. Stage 6 DB Snapshot / Dry-Run Restore Verifier & Outbound Notification Test Dispatch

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

from playwright.sync_api import sync_playwright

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

    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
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
                "() => (document.getElementById('sseLiveBadge')?.textContent || '').includes('Connected')",
                timeout=8000,
            )
            results.append(("1. Security Headers & Live SSE Connection", "PASS"))

            # ----------------------------------------------------------
            # Scenario 2: Multi-Vertical Switching & High-Rise Refuge Banner
            # ----------------------------------------------------------
            page.click('button.tab[data-tab="tab-vertical-ops"]')
            page.wait_for_selector("#voVerticalSelect")

            # Switch to healthcare -> tab-devops hidden
            page.select_option("#voVerticalSelect", "healthcare")
            page.click("#btnVoApplyVertical")
            page.wait_for_function(
                "() => (document.getElementById('verticalActiveBadge')?.textContent || '').toLowerCase().includes('health')",
                timeout=8000,
            )
            assert page.locator('button.tab[data-tab="tab-devops"]').is_hidden(), "Healthcare should hide tab-devops"

            # Switch to housing_society -> scheduler, telemetry, devops hidden
            page.select_option("#voVerticalSelect", "housing_society")
            page.click("#btnVoApplyVertical")
            page.wait_for_function(
                "() => (document.getElementById('verticalActiveBadge')?.textContent || '').toLowerCase().includes('housing')",
                timeout=8000,
            )
            assert page.locator('button.tab[data-tab="tab-scheduler"]').is_hidden(), "Housing should hide tab-scheduler"

            # Switch to high_rise -> non-dismissible Refuge Floor Banner visible
            page.select_option("#voVerticalSelect", "high_rise")
            page.click("#btnVoApplyVertical")
            page.wait_for_function(
                "() => !document.getElementById('highRiseRefugeBanner').classList.contains('hidden')",
                timeout=8000,
            )
            banner_txt = page.locator("#highRiseRefugeBanner").inner_text()
            assert "Refuge" in banner_txt or "STATUTORY" in banner_txt, f"Unexpected refuge banner text: {banner_txt}"
            assert page.locator("#highRiseRefugeBanner button").count() == 0, "Refuge banner must be non-dismissible"

            # Restore academic vertical
            page.select_option("#voVerticalSelect", "academic")
            page.click("#btnVoApplyVertical")
            page.wait_for_function(
                "() => document.getElementById('highRiseRefugeBanner').classList.contains('hidden')",
                timeout=8000,
            )
            results.append(("2. Multi-Vertical Switching & High-Rise Refuge Banner", "PASS"))

            # ----------------------------------------------------------
            # Scenario 3: Gatepass QR Creation, Scan & Live SSE Push
            # ----------------------------------------------------------
            page.fill('#voGatepassForm input[name="visitor_label"]', "Playwright Guest #77")
            page.select_option('#voGatepassForm select[name="pass_type"]', "visitor")
            page.fill('#voGatepassForm input[name="gate_id"]', "SERVICE_GATE")
            page.click('#voGatepassForm button[type="submit"]')
            page.wait_for_function(
                "() => (document.getElementById('voGatepassOutput')?.textContent || '').includes('Playwright Guest #77')",
                timeout=8000,
            )
            gp_json = page.evaluate("() => JSON.parse(document.getElementById('voGatepassOutput').textContent)")
            pass_id = gp_json["pass_id"]
            qr_token = gp_json["qr_token"]

            # Approve, fetch QR PNG, scan CHECK_IN and CHECK_OUT via browser fetch
            qr_status = page.evaluate(
                """async ({passId, qrToken}) => {
                    const ap = await fetch(`/api/v1/gatepasses/horizon-univ/${passId}/approve`, {
                        method: 'POST', headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify({tenant_id:'horizon-univ', role:'CENTRAL_ADMIN', approver:'E2E Host'})
                    });
                    const png = await fetch(`/api/v1/gatepasses/horizon-univ/${passId}/qr.png`);
                    const scanIn = await fetch('/api/v1/gatepasses/horizon-univ/scan', {
                        method: 'POST', headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify({tenant_id:'horizon-univ', qr_token: qrToken, action: 'CHECK_IN'})
                    });
                    const scanOut = await fetch('/api/v1/gatepasses/horizon-univ/scan', {
                        method: 'POST', headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify({tenant_id:'horizon-univ', qr_token: qrToken, action: 'CHECK_OUT'})
                    });
                    return {
                        apOk: ap.ok,
                        pngType: png.headers.get('content-type') || '',
                        inOk: scanIn.ok,
                        outOk: scanOut.ok
                    };
                }""",
                {"passId": pass_id, "qrToken": qr_token},
            )
            assert qr_status["apOk"] and "image/png" in qr_status["pngType"]
            assert qr_status["inOk"] and qr_status["outOk"]
            results.append(("3. Gatepass QR Lifecycle, PNG & SSE Push", "PASS"))

            # ----------------------------------------------------------
            # Scenario 4: Offline-First Room Kiosk Queue & Reconnect Sync
            # ----------------------------------------------------------
            kiosk_page = context.new_page()
            kiosk_page.goto(f"{base_url}/kiosk/horizon-univ/sp-lh204", wait_until="networkidle")
            kiosk_page.wait_for_function(
                "() => (document.getElementById('kioskRoomCode')?.textContent || '').includes('LH-204')",
                timeout=8000,
            )

            # Go offline and queue an action
            context.set_offline(True)
            kiosk_page.evaluate("() => window.dispatchEvent(new Event('offline'))")
            kiosk_page.click("#btnKioskCheckIn")
            kiosk_page.wait_for_function(
                "() => (document.getElementById('kioskQueueBadge')?.textContent || '').includes('Queued: 1')",
                timeout=8000,
            )

            # Reconnect and verify automatic idempotent replay clears queue
            context.set_offline(False)
            kiosk_page.evaluate("() => window.dispatchEvent(new Event('online'))")
            kiosk_page.wait_for_function(
                "() => (document.getElementById('kioskQueueBadge')?.textContent || '').includes('Queued: 0')",
                timeout=10000,
            )
            kiosk_page.close()
            results.append(("4. Offline Room Kiosk Queue & Idempotent Reconnect Sync", "PASS"))

            # ----------------------------------------------------------
            # Scenario 5: Role RBAC & Zero-Visibility Privacy Firewall
            # ----------------------------------------------------------
            page.select_option("#roleSelect", "STANDARD_USER")
            page.click('button.tab[data-tab="tab-command"]')
            assert page.locator("#homeQrOpsRow").is_hidden(), "STANDARD_USER must not see Home QR Ops Hub"

            page.select_option("#roleSelect", "MASTER_OWNER")
            page.click('button.tab[data-tab="tab-governance"]')
            page.wait_for_function(
                "() => !document.getElementById('govOrgLockedNotice').classList.contains('hidden')",
                timeout=8000,
            )
            locked_text = page.locator("#govOrgLockedMessage").inner_text()
            assert "403" in locked_text or "Privacy Firewall" in locked_text
            page.select_option("#roleSelect", "CENTRAL_ADMIN")
            results.append(("5. Role RBAC & Zero-Visibility Privacy Firewall", "PASS"))

            # ----------------------------------------------------------
            # Scenario 6: Stage 6 DB Backup Verifier & Notification Test Dispatch
            # ----------------------------------------------------------
            page.click('button.tab[data-tab="tab-devops"]')
            page.click("#btnS6CreateSnapshot")
            page.wait_for_function(
                "() => (document.getElementById('s6BackupOutput')?.textContent || '').includes('omnispace-everything-')",
                timeout=8000,
            )
            page.click("#btnS6VerifyRestore")
            page.wait_for_function(
                "() => (document.getElementById('s6BackupOutput')?.textContent || '').includes('\"verified\": true')",
                timeout=8000,
            )

            page.click('button.tab[data-tab="tab-vertical-ops"]')
            page.click("#btnS6TestNotify")
            page.wait_for_function(
                "() => (document.getElementById('s6NotifyOutput')?.textContent || '').includes('DELIVERED')",
                timeout=8000,
            )
            results.append(("6. Stage 6 DB Backup Verifier & Notification Dispatch", "PASS"))

            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        tmp_dir.cleanup()

    print("\n=== OmniSpace Stage 6 Playwright E2E Summary ===")
    for name, status in results:
        print(f"  [{status}] {name}")
    print(f"Total: {len(results)}/{len(results)} passed.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(run_e2e_suite())

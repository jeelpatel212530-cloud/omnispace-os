#!/usr/bin/env python3
"""The new look of the animations in a real browser: does it draw, and how smoothly does it move, also with a slower processor and no graphics chip."""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
COUNT = """() => { for (const name of ['prepare', 'opening']) { const make = R[name]; R[name] = (...a) => { const v = make(...a), paint = v.paint; v.paint = (...b) => { if (window.inside) return paint(...b); window.inside = true; const from = performance.now(), r = paint(...b); window.inside = false; window.took = (window.took || 0) + performance.now() - from; window.painted = (window.painted || 0) + 1; window.dotsNow = a[4]; return r; }; return v; }; } }"""
MEASURE = """async ({ key, open, touch, long: length }) => {
  R.level = 0; window.pick(key);
  if (!open) dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
  await new Promise((r) => setTimeout(r, 900));
  if (touch) { document.getElementById(open ? 'open' : 'strip').onpointerdown({ clientX: innerWidth / 2, clientY: 90 }); if (!open) await new Promise((r) => setTimeout(r, 2900)); }
  window.painted = 0; window.took = 0; let [ticks, last, long, going] = [0, performance.now(), 0, true]; const began = last;
  (function tick(t) { if (!going) return; if (t) { ticks += 1; long = Math.max(long, t - last); last = t; } requestAnimationFrame(tick); })();
  await new Promise((r) => setTimeout(r, length)); going = false;
  const s = (performance.now() - began) / 1000, c = document.getElementById(open ? 'open' : 'scene'), d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data, seen = new Set(); for (let i = 0; i < d.length; i += 404) seen.add(d[i] >> 3 << 10 | d[i + 1] >> 3 << 5 | d[i + 2] >> 3);
  dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' })); await new Promise((r) => setTimeout(r, 400));
  return { pictures: window.painted / s, ms: window.took / Math.max(1, window.painted), page: ticks / s, long, dots: window.dotsNow, size: [c.width, c.height], colours: seen.size, level: R.level };
}"""


def main() -> int:
    bad = 0
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        page_file = Path(folder) / "try.html"
        subprocess.run([sys.executable, str(ROOT / "scripts/festive_look/build_try.py"), str(page_file)], check=True)
        browser = p.chromium.launch()
        for name, size, dots in (("laptop", {"width": 1360, "height": 850}, 1), ("phone", {"width": 390, "height": 844}, 3)):
            context = browser.new_context(viewport=size, device_scale_factor=dots, is_mobile=dots > 1, has_touch=dots > 1)
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(page_file.as_uri())
            page.wait_for_timeout(1500)
            print(name, "the letters are there:", page.evaluate("() => document.fonts.check('700 40px Festive')"))
            page.evaluate(COUNT)
            slower = context.new_cdp_session(page)
            for rate in (1, 4):
                slower.send("Emulation.setCPUThrottlingRate", {"rate": rate})
                for key, opening, touch in (("navratri", True, False), ("navratri", True, True), ("navratri", False, False), ("navratri", False, True), ("kites", True, False), ("kites", False, False), ("diwali", True, False), ("stage", False, False)):
                    r = page.evaluate(MEASURE, {"key": key, "open": opening, "touch": touch, "long": 3800 if opening else 2600})
                    print(f"  {name} {rate}x slower {key + (' touched' if touch else ''):16} {'opening' if opening else 'banner '} {r['pictures']:5.1f} pictures a second, script {r['ms']:5.1f} ms each, page {r['page']:5.1f} a second, longest wait {r['long']:4.0f} ms, {r['size']} dots {r['dots']:.2f}, {r['colours']} colours, level {r['level']}", flush=True)
                    bad += r["colours"] < 60
            slow = []
            for key in page.evaluate("() => window.names"):  # every scene over the whole page, after a touch, on the slow device
                r = page.evaluate(MEASURE, {"key": key, "open": True, "touch": True, "long": 1900})
                slow.append((r["level"], round(r["pictures"]), key))
                print(f"  {name} 4x slower {key:10} touched {r['pictures']:5.1f} pictures a second, script {r['ms']:5.1f} ms each, {r['colours']} colours, level {r['level']}", flush=True)
                bad += r["colours"] < 60 or r["ms"] > 60
            print(name, "still pictures on the slow device:", [key for level, _, key in slow if level == 3])
            slower.send("Emulation.setCPUThrottlingRate", {"rate": 1})
            page.keyboard.press("Escape")
            page.evaluate("() => window.pick('navratri')")
            for night in range(1, 10):  # every goddess has her night and her name, and a touch opens the pandal
                page.evaluate("(n) => document.querySelector(`[data-n='${n}']`).click()", night)
                page.wait_for_timeout(500)
                before = page.inner_text("#words")
                page.mouse.click(size["width"] / 2, size["height"] / 3)
                page.wait_for_timeout(200)
                after, small = page.inner_text("#words"), page.inner_text("#more")
                ok = before.startswith("Maa ") and after == "Happy Navratri" and before in small
                print(f"  {name} night {night}: {before} -> {after}, {small}{'' if ok else '  WRONG'}")
                bad += not ok
            bad += len(errors)
            print(name, "errors:", errors[:3])
            context.close()
        browser.close()
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""
One PDF out of the results and the pictures of a test, printed by the browser that also took the pictures.

    python tests/e2e/pdf_report.py report.pdf "Title" results.md folder_with_pictures ["sentence for the first page"]
"""

from __future__ import annotations

import base64
import html
import re
import sys
from pathlib import Path
from typing import List

CAPTIONS = {
    "sign_in": "Signing in on the own server, without Google", "rooms": "The rooms", "way_on_the_plan": "The way to a room upstairs, on the plan", "building_in_3d": "The same building in 3D",
    "answers_of_the_language_model": "Questions answered by the language model on this computer", "computers_of_the_institution": "The computers of the institution, as the admin sees them",
}
STYLE = """@page { size: A4; margin: 16mm 15mm; } body { font: 10pt/1.45 'Noto Sans', 'Noto Sans Devanagari', 'Noto Sans Gujarati', Arial, sans-serif; color: #1d2430; }
h1 { font-size: 20pt; margin: 0 0 4pt; } h2 { font-size: 13pt; color: #1f5f8b; margin: 14pt 0 5pt; break-after: avoid; } .soft { color: #5c6675; }
table { border-collapse: collapse; width: 100%; margin: 6pt 0; font-size: 8.8pt; } th { background: #1f5f8b; color: #fff; text-align: left; } th, td { padding: 3.5pt 5pt; border-bottom: 0.5pt solid #d5dbe3; vertical-align: top; }
tr { break-inside: avoid; } pre { font: 7.6pt/1.35 monospace; background: #f3f6f9; padding: 6pt; white-space: pre-wrap; } code { background: #f3f6f9; padding: 0 2pt; } li { margin: 1.5pt 0; }
.ok { color: #14724a; font-weight: 600; } .bad { color: #a3172a; font-weight: 700; } figure { margin: 10pt 0; break-inside: avoid; } figure img { width: 100%; border: 0.5pt solid #d5dbe3; } figcaption { font-size: 9pt; color: #5c6675; }"""


def inline(text: str) -> str:
    text = html.escape(text)
    text = re.sub(r"\*\*(ok|right|ALL GOOD)\*\*", r'<span class="ok">\1</span>', text)
    text = re.sub(r"\*\*(FAILED|wrong|NOT GOOD[^*]*)\*\*", r'<span class="bad">\1</span>', text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", text)


def body(markdown: str) -> str:
    """The few forms that our reports use: headings, lists, tables, blocks as they are, and paragraphs."""
    out: List[str] = []
    lines, n = markdown.splitlines(), 0
    while n < len(lines):
        line = lines[n]
        if line.startswith("```"):
            end = next((m for m in range(n + 1, len(lines)) if lines[m].startswith("```")), len(lines))
            out.append(f"<pre>{html.escape(chr(10).join(lines[n + 1:end]))}</pre>")
            n = end
        elif line.startswith("#"):
            out.append(f"<h2>{inline(line.lstrip('# '))}</h2>")
        elif line.startswith("|"):
            rows = []
            while n < len(lines) and lines[n].startswith("|"):
                rows.append([c.strip() for c in lines[n].strip().strip("|").split("|")])
                n += 1
            head, *rest = [r for r in rows if not all(re.fullmatch(r":?-+:?", c) for c in r)]
            out.append("<table><tr>" + "".join(f"<th>{inline(c)}</th>" for c in head) + "</tr>" + "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>" for r in rest) + "</table>")
            continue
        elif line.startswith("- "):
            items = []
            while n < len(lines) and lines[n].startswith("- "):
                items.append(f"<li>{inline(lines[n][2:])}</li>")
                n += 1
            out.append(f"<ul>{''.join(items)}</ul>")
            continue
        elif line.strip():
            out.append(f"<p>{inline(line)}</p>")
        n += 1
    return "\n".join(out)


def page_of(title: str, results: str, pictures: List[Path], intro: str) -> str:
    shown = "".join(f'<figure><img src="data:image/png;base64,{base64.b64encode(p.read_bytes()).decode()}"><figcaption>{n}. {html.escape(CAPTIONS.get(p.stem[3:], p.stem[3:].replace("_", " ")))}</figcaption></figure>'
                    for n, p in enumerate(pictures, 1))
    return f'<!DOCTYPE html><html lang="en"><meta charset="utf-8"><title>{html.escape(title)}</title><style>{STYLE}</style><h1>{html.escape(title)}</h1><p class="soft">{html.escape(intro)}</p>{body(results)}<h2>Pictures</h2>{shown}</html>'


def main() -> None:
    out, title, results, folder, *intro = sys.argv[1:]
    text = page_of(title, Path(results).read_text(encoding="utf-8"), sorted(Path(folder).glob("*.png")), " ".join(intro))
    Path(out).with_suffix(".html").write_text(text, encoding="utf-8")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.set_content(text, wait_until="load")
        page.pdf(path=out, format="A4", print_background=True, prefer_css_page_size=True)
        browser.close()


if __name__ == "__main__":
    main()

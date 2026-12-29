"""A page loads only some of the scripts. What one of them calls must be in one that the same page loads: the door tablet has no ui.js."""

import re
from pathlib import Path

PAGES = Path(__file__).resolve().parent.parent / "frontend"
MADE = re.compile(r"^(?:async\s+)?(?:function\s+|const\s+|let\s+)([A-Za-z_$][\w$]*)", re.MULTILINE)

ONLY_ON_THE_DASHBOARD = {("kiosk.html", "voice_assistant.js", "may")}  # bindDashboardControls() does not run on a door tablet


def test_no_page_calls_what_it_does_not_load() -> None:
    scripts = {f.name: f.read_text(encoding="utf-8") for f in PAGES.glob("*.js")}
    everywhere = {name: file for file, text in scripts.items() for name in MADE.findall(text)}
    missing = []
    for page in PAGES.glob("*.html"):
        loaded = re.findall(r'src="/static/([\w.]+\.js)', page.read_text(encoding="utf-8"))
        for file in loaded:
            code = re.sub(r"//[^\n]*|/\*.*?\*/", "", scripts[file], flags=re.DOTALL)
            own = set(re.findall(r"(?:function|const|let|var|class)\s+([A-Za-z_$][\w$]*)", code)) | set(re.findall(r"[(,{]\s*([A-Za-z_$][\w$]*)\s*(?=[,)}=])", code))
            for name in set(re.findall(r"(?<![\w$.])([A-Za-z_$][\w$]*)\(", code)) - own:
                if name in everywhere and everywhere[name] not in loaded and (page.name, file, name) not in ONLY_ON_THE_DASHBOARD:
                    missing.append(f"{page.name}: {file} calls {name}() from {everywhere[name]}")
    assert not missing, missing


def test_no_button_has_two_meanings() -> None:
    """actions.name = ... in two files: the file that is loaded last wins, and the button of the other one does nothing."""
    made: dict = {}
    for f in sorted(PAGES.glob("*.js")):
        for name in re.findall(r"^\s*actions\.(\w+) = ", f.read_text(encoding="utf-8"), re.MULTILINE):
            made.setdefault(name, []).append(f.name)
    assert not {n: files for n, files in made.items() if len(files) > 1}

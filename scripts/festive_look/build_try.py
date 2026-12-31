"""Puts the drawings of frontend/festive/ into one page to try them all: python build_try.py OUT.html"""
import base64
import sys
from pathlib import Path

here = Path(__file__).parent
drawings = here.parent.parent / "frontend" / "festive"
shared = ["engine.js", "kit.js", "more.js", "figures.js", "run.js"]
js = "\n".join((drawings / f).read_text(encoding="utf-8") for f in [*shared, *sorted(p.name for p in drawings.glob("*.js") if p.name not in shared)])
html = (here / "try.html").read_text(encoding="utf-8").replace("/*JS*/", js.replace("</script", "<\\/script")).replace("/*FONT*/", base64.b64encode((drawings / "letters.woff2").read_bytes()).decode())
out = Path(sys.argv[1])
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(html, encoding="utf-8")
print(len(html) // 1024, "kB")

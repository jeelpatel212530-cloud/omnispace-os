"""Puts the parts of the new look into one page to try: python build_try.py OUT.html"""
import base64, sys
from pathlib import Path
here = Path(__file__).parent
font = next(p for p in (here / "cinzel-decorative-latin-700-normal.woff2", here / "../fonts/cinzel-decorative/package/files/cinzel-decorative-latin-700-normal.woff2") if p.exists())
names = ["engine.js", "s_a_kit.js", *sorted(p.name for p in here.glob("s_*.js") if p.name != "s_a_kit.js"), "run.js"]
js = "\n".join((here / f).read_text(encoding="utf-8") for f in names)
html = (here / "try.html").read_text(encoding="utf-8").replace("/*JS*/", js.replace("</script", "<\\/script")).replace("/*FONT*/", base64.b64encode(font.read_bytes()).decode())
out = Path(sys.argv[1]); out.parent.mkdir(parents=True, exist_ok=True); out.write_text(html, encoding="utf-8"); print(len(html) // 1024, "kB")

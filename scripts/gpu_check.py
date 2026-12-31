#!/usr/bin/env python3
"""
OmniSpace with a language model on a real graphics card, from the first press to the report: the program for a computer of the
institution (omnispace_campus.py --compute) works for a running test institution, and its model runs on this computer's card.

    python scripts/gpu_check.py folder_for_the_report [--quick] [--models qwen3:4b-instruct,qwen3:14b] [--without-card]

Needs Ollama (it is started if it does not run) and the packages of requirements.lock. Everything stays on this computer, with an
invented college. With a free card in Google Colab: notebooks/gpu_check.ipynb. Takes 20 to 40 minutes, with --quick about 5.
"""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import os
import platform
import random
import re
import shutil
import subprocess  # nosec B404 - programs of this computer, with fixed arguments
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from try_own_server import QUESTIONS, RULES  # noqa: E402

OLLAMA = "http://127.0.0.1:11434"
PORT = 8123
lines: List[str] = []
failed: List[str] = []


def note(text: str) -> None:
    print(text, flush=True)
    lines.append(text)


def check(good: bool, what: str) -> bool:
    note(f"- {'**ok**' if good else '**FAILED**'}: {what}")
    if not good:
        failed.append(what)
    return good


def fetch(url: str, body: Optional[Dict[str, Any]] = None, seconds: float = 3000) -> Dict[str, Any]:
    request = urllib.request.Request(url, json.dumps(body).encode() if body is not None else None, {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=seconds) as answer:  # nosec B310 - this computer
        return dict(json.load(answer))


def card() -> Tuple[str, int]:
    """Name and memory in MB of the graphics card. ("", 0): none was found."""
    try:
        found = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=30, check=True).stdout.splitlines()[0]  # nosec B603 B607
        name, memory = found.rsplit(",", 1)
        return name.strip(), int(memory)
    except (OSError, subprocess.SubprocessError, IndexError, ValueError):
        if platform.system() == "Darwin" and platform.machine() == "arm64":
            memory = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=30, check=True).stdout) // 2**20  # nosec B603 B607
            return "Apple graphics (shares the memory of the Mac)", memory * 2 // 3
        return "", 0


def ollama_runs() -> bool:
    try:
        fetch(f"{OLLAMA}/api/version", seconds=5)
        return True
    except (OSError, ValueError):
        return False


def measure(model: str) -> Dict[str, Any]:
    """Words a second, and how much of the model lies in the memory of the graphics card."""
    fetch(f"{OLLAMA}/api/generate", {"model": model, "prompt": "Hello", "stream": False, "options": {"num_predict": 1, "num_ctx": 8192}})  # loads it
    said = fetch(f"{OLLAMA}/api/generate", {"model": model, "prompt": "Describe a college campus in about 200 words.", "stream": False, "options": {"num_predict": 300, "num_ctx": 8192}})
    loaded = next((m for m in fetch(f"{OLLAMA}/api/ps")["models"] if m["name"].startswith(model)), {"size": 0, "size_vram": 0})
    return {"tokens": said["eval_count"] / (said["eval_duration"] / 1e9), "on_card": round(100 * loaded["size_vram"] / max(1, loaded["size"])), "size": loaded["size"] / 1e9}


class Admin:
    def __init__(self) -> None:
        self.base = f"http://localhost:{PORT}"
        self.open = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())).open
        self.open(f"{self.base}/test-login/institution-owner", timeout=30).close()
        self.tenant = str(self.ask("GET", "/api/auth/me")["user"]["tenant_id"])

    def text(self, path: str) -> str:
        with self.open(self.base + path, timeout=60) as answer:
            return str(answer.read().decode())

    def ask(self, method: str, path: str, body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        request = urllib.request.Request(self.base + path, json.dumps(body).encode() if body is not None else None, {"Content-Type": "application/json"}, method=method)
        try:
            with self.open(request, timeout=300) as answer:
                return dict(json.load(answer))
        except urllib.error.HTTPError as problem:
            return {"refused": problem.code, "detail": problem.read().decode("utf-8", "replace")[:300]}


def drawings_become_buildings(admin: Admin, eyes: str, folder: Path, fast: bool) -> None:
    """Photos of a drawing whose rooms are known: the walls are found by the server, the names read by the model that sees, on this card."""
    import base64
    sys.path.insert(0, str(ROOT))
    from backend.pictures import jpeg
    from tests import drawings
    from tests.plan_evaluation import KNOWN, score

    known = drawings.plan(KNOWN)
    folder.mkdir(exist_ok=True)
    note(f"\nPhotos of a drawing with {sum(bool(p['code']) for p in drawings.truth(known))} numbered rooms, corridor, stairs and washrooms. Names are read by `{eyes}`.\n\n| Photo | Rooms at the right place | Kind read right | Number and name read right | Seconds |\n|---|---|---|---|---|")
    results, slow = [], 0
    for what, picture in (("straight from above", drawings.draw(known)), ("scan, a little crooked", drawings.scanned(drawings.draw(known, walls="double"))),
                          ("from the side, with a shadow", drawings.photographed(drawings.draw(known))), ("poor: small and blurred", drawings.photographed(drawings.draw(known), poor=True)),
                          ("an old building with thick walls, scanned", drawings.scanned(drawings.on_a_sheet(drawings.surveyed(known))))):
        photo = jpeg(picture)
        (folder / f"{re.sub(r'[^a-z]+', '_', what)}.jpg").write_bytes(photo)
        began = time.monotonic()
        plan = admin.ask("POST", f"/api/v1/building-plans/{admin.tenant}/drawing", {"filename": f"{what}.jpg", "file_base64": base64.b64encode(photo).decode()})
        while plan.get("to_ask", {}).get("1"):
            now = admin.ask("POST", f"/api/v1/building-plans/{admin.tenant}/{plan['plan_id']}/names", {"version": plan["version"], "floor": 1})
            if "refused" in now:
                note(f"| {what} | | | {now['detail']} | |")
                slow += "did not answer" in str(now["detail"])
                break
            plan = now
        if "layout" not in plan:
            note(f"| {what} | {plan} | | | |")
            continue
        s = score(drawings.truth(known), drawings.truth(plan["layout"]))
        results.append(s)
        note(f"| {what} | {s['at the right place']} of {s['rooms']} | {s.get('right kind', 0)} of {s.get('of', 0)} | {s.get('right words', 0)} of {s.get('of these', 0)} | {time.monotonic() - began:.0f} |")
    note("")
    check(len(results) == 5 and sum(s["at the right place"] for s in results) >= 0.8 * sum(s["rooms"] for s in results), "at least 8 of 10 rooms are found where they are, over all photos")
    if slow and not fast:
        note(f"- **too slow** without a graphics card: for {slow} of 5 photos the model needed more than the 90 seconds it has. The page offers to try again or to type the names")
        return
    check(bool(results) and sum(s.get("right words", 0) for s in results) >= 0.7 * sum(s.get("of these", 1) for s in results), "at least 7 of 10 names and numbers in them are read right")


def through_the_campus(model: str, embed: str, eyes: str, thinking: bool, work: Path, fast: bool, folder: Path) -> List[subprocess.Popen]:
    """A running OmniSpace, and beside it the program for a computer of the institution, exactly as an admin saves it."""
    home, computer = work / "server", work / "computer"
    (home / "scripts").mkdir(parents=True)
    computer.mkdir()
    for script in (ROOT / "scripts").glob("*.py"):
        shutil.copy(script, home / "scripts")
    for name in ("backend", "frontend", "db"):
        os.symlink(ROOT / name, home / name)
    # SOLVE_HERE_UP_TO=1: the server itself may not plan anything, so what is planned was planned by the computer of the institution
    env = {**os.environ, "PYTHONPATH": str(home), "SOLVE_HERE_UP_TO": "1", "OPENAI_API_KEY": "", "ANTHROPIC_API_KEY": "", "GEMINI_API_KEY": "", "LOCAL_LLM_URL": ""}
    server = subprocess.Popen([sys.executable, "scripts/test_campus.py", "--port", str(PORT)], cwd=home, env=env, stdout=open(work / "server.log", "w"), stderr=subprocess.STDOUT)  # nosec B603
    for _ in range(240):
        if "Open http" in (work / "server.log").read_text():
            break
        time.sleep(0.5)
    admin = Admin()
    t = admin.tenant
    key = admin.ask("POST", f"/api/v1/connectors/{t}/keys", {"role": "", "label": "Computer with the graphics card", "purpose": "computing"})["key"]
    (computer / "omnispace_campus.py").write_text(admin.text(f"/api/v1/sources/{t}/campus-program.py"), encoding="utf-8")
    settings = {"omnispace": admin.base, "institution": t, "key": key, "model_url": f"{OLLAMA}/v1", "chat": model, "embed": embed, "pictures": eyes, "thinking": thinking, "hours": [0, 24]}
    (computer / "omnispace_computing.json").write_text(json.dumps(settings), encoding="utf-8")
    alone = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    helper = subprocess.Popen([sys.executable, "-u", "omnispace_campus.py", "--compute"], cwd=computer, env=alone, stdout=open(work / "computer.log", "w"), stderr=subprocess.STDOUT)  # nosec B603
    for _ in range(100):
        there = admin.ask("GET", f"/api/v1/connectors/{t}/computers")["computers"]
        if there and there[0]["connected"]:
            check(True, f"the computer is connected and says about itself: {there[0]['about']}")
            break
        time.sleep(0.5)
    else:
        check(False, f"the computer did not connect: {(work / 'computer.log').read_text()[-400:]}")

    admin.ask("PATCH", "/api/v1/organization/settings", {"tenant_id": t, "role": "", "ai_copilot_mode": "LOCAL_LLM"})
    import base64
    taken = admin.ask("POST", f"/api/v1/knowledge/{t}", {"file_name": "rules.txt", "file_base64": base64.b64encode(RULES.encode()).decode()})
    check("refused" not in taken, f"a document is read, its meaning worked out by `{embed}` here" if embed else "a document is read")

    began = time.monotonic()
    plan = admin.ask("POST", f"/api/v1/building-plans/{t}", {"text": "Two-floor block called Curie Block with 6 classrooms on each floor and 1 lift. Downstairs there should also be somewhere quiet for prayers and three places to rehearse dancing"})
    rooms = [p["name"] or p["kind"] for p in plan.get("layout", {}).get("parts", []) if p["kind"] not in ("corridor", "lobby", "stairs", "lift", "washroom")]
    said = f"a building is drawn from a free description in {time.monotonic() - began:.1f} s: {len(rooms)} rooms"
    if len(rooms) < 13 and not fast:
        note(f"- **too slow** without a graphics card: {said}. The rules drew what they understood; the model needed more than its 90 seconds")
    else:
        check(len(rooms) >= 13, said)
    if "plan_id" in plan:
        said = admin.ask("POST", f"/api/v1/building-plans/{t}/{plan['plan_id']}/publish", {"version": plan["version"]})
        check("refused" not in said, "and put into the campus" + (f", refused: {said['detail']} Rooms: {rooms}" if "refused" in said else ""))

    if eyes:
        drawings_become_buildings(admin, eyes, folder / "drawings", fast)

    dice, monday = random.Random(3), date.today() + timedelta(days=14 - date.today().weekday())  # nosec B311 - made-up classes
    classes = [{"code": f"C{n}", "students": dice.choice([10, 20, 30]), "days": [n % 5], "start": f"{8 + n % 9:02d}:00", "end": f"{9 + n % 9:02d}:00", "groups": [f"G{n % 30}"]} for n in range(200)]
    made = admin.ask("POST", f"/api/v1/room-plans/{t}/plans", {"name": "Large", "first_day": str(monday), "last_day": str(monday + timedelta(days=6)), "classes": classes, "weights": {}})
    began = time.monotonic()
    done = admin.ask("POST", f"/api/v1/room-plans/{t}/plans/{made.get('plan_id')}/solve", {})
    check("result" in done, f"200 classes get rooms, planned by this computer, in {time.monotonic() - began:.1f} s" + ("" if "result" in done else f": {done}"))

    note("\n| Question | Answer | Seconds | By | |\n|---|---|---|---|---|")
    right = by_model = wrong = 0  # wrong: said by the model itself
    for question, good in QUESTIONS:
        began = time.monotonic()
        said = admin.ask("POST", "/api/v1/copilot/chat", {"tenant_id": t, "role": "", "prompt": question})
        text, fits, its = str(said.get("response", said)), bool(re.search(good, str(said.get("response", "")), re.I)), said.get("llm_provider") == "local_llm"
        right, by_model, wrong = right + fits, by_model + its, wrong + (its and not fits)
        note(f"| {question} | {re.sub(r'[|\n]+', ' ', text)[:300]} | {time.monotonic() - began:.1f} | {'model' if its else 'rules'} | {'right' if fits else '**wrong**'} |")
    note("")
    said = f"questions over the campus: {by_model} of {len(QUESTIONS)} answered by the model, {right} right"
    if by_model < 3 and not fast:
        note(f"- **too slow** without a graphics card: {said}. The others got the answer of the rules")
    elif by_model < len(QUESTIONS) and not fast:  # some ran out of time: what it did say has to be as good as with a card, one wrong at most
        check(wrong <= 1, f"{said}, {wrong} wrong by the model. The others needed more than the 90 seconds")
    else:
        check(by_model >= 3 and right >= 4, said)
    c = admin.ask("GET", f"/api/v1/connectors/{t}/computers")["computers"][0]
    check(c["done"] >= 5 and (not c["failed"] or not fast), f"the computer did {c['done']} pieces of work, {c['failed']} failed")
    return [helper, server]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--quick", action="store_true", help="only a few questions")
    parser.add_argument("--models", default="")
    parser.add_argument("--embed", default="bge-m3")
    parser.add_argument("--eyes", default="", help="the model that reads names in photos of floor plans; - for none")
    parser.add_argument("--real-drawings", action="store_true", help="also real floor plans of Wikimedia Commons; needs the internet")
    parser.add_argument("--without-card", action="store_true", help="go on although there is no graphics card, to try this program")
    parser.add_argument("--pictures", action="store_true", help="also pictures of the pages; needs playwright with chromium")
    args = parser.parse_args()
    args.folder = args.folder.resolve()
    args.folder.mkdir(parents=True, exist_ok=True)
    name, memory = card()
    note(f"# OmniSpace with a graphics card, {time.strftime('%d %B %Y, %H:%M')}\n")
    version = subprocess.run(["git", "log", "-1", "--format=%h"], cwd=ROOT, capture_output=True, text=True, check=False).stdout.strip()  # nosec B603 B607
    note(f"Version `{version}`. {platform.system()} {platform.machine()}, {os.cpu_count()} processors.\n")
    if not check(bool(name) or args.without_card, f"graphics card: {name or 'none'}, {memory} MB"):
        note("Nothing was measured. In Google Colab: Runtime, Change runtime type, T4 GPU.")
        (args.folder / "gpu_check.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        return 1

    started: List[subprocess.Popen] = []
    if not ollama_runs():
        started.append(subprocess.Popen(["ollama", "serve"], env={**os.environ, "OLLAMA_CONTEXT_LENGTH": "8192"}, stdout=open(args.folder / "ollama.log", "w"), stderr=subprocess.STDOUT))  # nosec B603 B607
        for _ in range(60):
            if ollama_runs():
                break
            time.sleep(1)
    models = [m for m in args.models.split(",") if m] or (["qwen3:4b-instruct", "qwen3:14b"] if memory > 13_000 else ["qwen3:4b-instruct", "qwen3:8b"] if memory > 8_500 else ["qwen3:4b-instruct"])
    eyes = args.eyes.strip("-") if args.eyes else "qwen3-vl:8b-instruct" if memory > 8_500 else "qwen3-vl:4b-instruct"
    tried: List[Dict[str, Any]] = []
    try:
        note("\n## How fast the models are\n\n| Model | Thinks first | Memory | On the graphics card | Tokens a second |\n|---|---|---|---|---|")
        for model in [*models, args.embed, *([eyes] if eyes else [])]:
            print("loading", model, flush=True)
            fetch(f"{OLLAMA}/api/pull", {"model": model, "stream": False})
        for model in models:
            thinks = "thinking" in fetch(f"{OLLAMA}/api/show", {"model": model}).get("capabilities", [])
            speed = measure(model)
            tried.append({"model": model, "thinks": thinks, **speed})
            note(f"| `{model}` | {'yes' if thinks else 'no'} | {speed['size']:.1f} GB | {f"{speed['on_card']} %" if name else 'there is none'} | {speed['tokens']:.0f} |")
        note("")
        if name:
            check(all(m["on_card"] >= 95 for m in tried), "every model lies completely on the graphics card")

        note("\n## How well they answer\n\n`tests/ai_evaluation.py`: questions with rules written beforehand, each once without and once with the model.\n")
        best: Tuple[float, Dict[str, Any], bool] = (-1, tried[0], True)
        for m in tried:
            for thinking, few in (((False, args.quick), *(() if args.quick else ((True, True),))) if m["thinks"] else ((True, args.quick),)):  # thinking takes long: only a few
                label = f"{m['model']}{'' if not m['thinks'] else ', thinking first' if thinking else ', answering at once'}"
                print("asking", label, flush=True)
                report = args.folder / f"answers_{re.sub(r'[^a-z0-9]+', '_', label.lower())}.md"
                env = {**os.environ, "PYTHONPATH": str(ROOT), "LOCAL_LLM_URL": f"{OLLAMA}/v1", "LOCAL_LLM_MODEL": m["model"], "LOCAL_LLM_THINKING": "" if thinking else "no",
                       "LOCAL_LLM_SECONDS": "60" if name else "240"}
                run = subprocess.run([sys.executable, "-m", "tests.ai_evaluation", str(report), *(["library"] if few else [])], cwd=ROOT, env=env, capture_output=True, text=True, check=False)  # nosec B603
                if run.returncode:
                    check(False, f"{label}: {run.stderr[-400:]}")
                    continue
                text = report.read_text(encoding="utf-8")
                whole = re.search(r"\*\*All\*\* \| (\d+) \| (\d+) \| (\d+)", text)
                took = re.search(r"Time with the model: ([\d.]+) s in the middle, ([\d.]+) s at most", text)
                wishes = re.findall(r"\| (right|wrong)[^|]*\| [\d.]+ \|$", text, re.M)
                assert whole
                note(f"- **{label}**: {whole[3]} of {whole[1]} right (without a model {whole[2]})" + (f", {took[1]} s in the middle, {took[2]} s at most" if took else "")
                     + (f"; wishes for a task read right: {wishes.count('right')} of {len(wishes)}" if wishes else ""))
                if not few and int(whole[3]) > best[0] or best[0] < 0:
                    best = (int(whole[3]), m, thinking)

        chosen, thinking = best[1], best[2]
        note(f"\n## Through a computer of the institution, with `{chosen['model']}`\n")
        with tempfile.TemporaryDirectory() as folder:
            started += through_the_campus(chosen["model"], args.embed, eyes, thinking, Path(folder), bool(name), args.folder)
            if args.pictures:
                asked = [a for q, _ in QUESTIONS[:2] for a in ("--ask", q)]
                shot = subprocess.run([sys.executable, "tests/e2e/pictures.py", f"http://localhost:{PORT}", str(args.folder / "pictures"), *asked], cwd=ROOT, check=False)  # nosec B603
                check(shot.returncode == 0, "pictures of the pages")
            if args.real_drawings and eyes:
                print("reading real drawings", flush=True)
                env = {**os.environ, "PYTHONPATH": str(ROOT), "LOCAL_LLM_URL": f"{OLLAMA}/v1", "LOCAL_VISION_MODEL": eyes}
                real = subprocess.run([sys.executable, "-m", "tests.plan_evaluation", *(["2"] if args.quick else [])], cwd=ROOT, env=env, capture_output=True, text=True, check=False)  # nosec B603
                (args.folder / "real_drawings.txt").write_text(real.stdout + real.stderr[-2000:], encoding="utf-8")
                note("\nReal drawings, each read once; details are in `real_drawings.txt`:\n\n" + "\n".join(f"- {one.strip()}" for one in real.stdout.rpartition("## Together")[2].splitlines() if one.strip()))
                check(real.returncode == 0, "real drawings of Wikimedia Commons were tried")
            if name and shutil.which("nvidia-smi"):
                note("\n```\n" + subprocess.run(["nvidia-smi"], capture_output=True, text=True, check=False).stdout.strip() + "\n```")  # nosec B603 B607
            for program in started[1 if started and started[0].args == ["ollama", "serve"] else 0:]:
                program.terminate()
                program.wait(timeout=20)
    finally:
        for program in started:
            if program.poll() is None:
                program.terminate()
        note(f"\n**{'ALL GOOD' if not failed else f'NOT GOOD: {len(failed)} failed'}**")
        (args.folder / "gpu_check.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        if args.pictures:
            subprocess.run([sys.executable, "tests/e2e/pdf_report.py", str(args.folder / "OmniSpace on a graphics card.pdf"), "OmniSpace on a graphics card", str(args.folder / "gpu_check.md"),  # nosec B603
                            str(args.folder / "pictures"), "Everything ran on this computer, with an invented college."], cwd=ROOT, check=False)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

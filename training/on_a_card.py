#!/usr/bin/env python3
"""
The whole training on one graphics card, from the examples to the comparison: notebooks/train_assistant.ipynb runs this in Google Colab.

    /content/venv/bin/python training/on_a_card.py folder --trainer python3 [--minutes 75]
    /content/venv/bin/python training/on_a_card.py folder --trainer python3 --plans      (the model that reads floor plans: notebooks/train_plans.ipynb)

--trainer is a Python with torch, transformers, peft and bitsandbytes; the Python that runs this one has the packages of the app. Each step
that is done is remembered in the folder, so after a problem the same command goes on where it stopped. In the end folder/result.md says,
by numbers, whether the new model may take the place of today's one.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess  # nosec B404 - programs of this computer, with fixed arguments
import sys
import time
import urllib.request
from pathlib import Path
from typing import List

ROOT = Path(__file__).resolve().parent.parent
TODAY, NEW, MEANING = "qwen3:4b-instruct", "omnispace-4b", "bge-m3"
OLLAMA = "http://127.0.0.1:11434"
AT_ONCE = 3
SEES, NEW_SEES = "qwen3-vl:8b-instruct", "omnispace-plans-8b"


def main() -> None:
    args = argparse.ArgumentParser()
    args.add_argument("folder", type=Path)
    args.add_argument("--trainer", default="python3")
    args.add_argument("--minutes", type=float, default=75)
    args.add_argument("--examples", type=Path, default=ROOT / "training" / "examples.jsonl")
    args.add_argument("--exam", type=Path, help="a file with the exam that was kept for the end. Without it, the questions that were worked with are asked")
    args.add_argument("--plans", action="store_true")
    args.add_argument("--drawings", type=int, default=480, help="for --plans, how many are drawn to learn from")
    a = args.parse_args()
    a.folder.mkdir(parents=True, exist_ok=True)
    log = (a.folder / "log.txt").open("a", encoding="utf-8")
    began = time.monotonic()

    def say(text: str) -> None:
        line = f"[{(time.monotonic() - began) / 60:5.1f} min] {text}"
        print(line, flush=True)
        log.write(line + "\n")
        log.flush()

    def do(name: str, *commands: List[str], **more: str) -> None:
        """All of them at the same time. Done once, then remembered."""
        done = a.folder / f".{name}"
        if done.exists():
            return say(f"{name}: done before")
        say(f"{name} ...")
        env = {**os.environ, "PYTHONPATH": str(ROOT), **more}
        running = []
        for n, command in enumerate(commands):
            out = (a.folder / f"{name}{'' if len(commands) == 1 else f'-{n + 1}'}.txt")
            running.append((command, out, subprocess.Popen(command, cwd=ROOT, env=env, stdout=out.open("w"), stderr=subprocess.STDOUT)))  # nosec B603
        shown = 0
        while any(p.poll() is None for _, _, p in running):
            time.sleep(5)
            text = running[0][1].read_text(encoding="utf-8", errors="replace")
            for line in text[shown:].splitlines() if name == "training" else []:
                print("   ", line, flush=True)
            shown = len(text)
        for command, out, p in running:
            if p.returncode:
                log.write(out.read_text(encoding="utf-8", errors="replace")[-6000:])
                log.flush()
                print(out.read_text(encoding="utf-8", errors="replace")[-3000:])
                raise SystemExit(f"This step did not work: {name}. Everything about it is in the folder; give the zip to Claude.")
        done.touch()
        say(f"{name}: done")

    def free_the_card() -> None:
        for m in (SEES, NEW_SEES) if a.plans else (TODAY, NEW, MEANING):
            try:
                urllib.request.urlopen(urllib.request.Request(f"{OLLAMA}/api/generate", json.dumps({"model": m, "keep_alive": 0}).encode(), {"Content-Type": "application/json"}), timeout=60).close()  # nosec B310
            except OSError:
                pass

    python, here = sys.executable, a.folder.resolve()
    settings = {"LOCAL_LLM_URL": f"{OLLAMA}/v1", "LOCAL_EMBED_MODEL": MEANING, "LOCAL_LLM_THINKING": "no", "LOCAL_LLM_SECONDS": "120", **({"EXAM_FILE": str(a.exam.resolve())} if a.exam else {})}

    def exam(which: str, model: str) -> None:
        do(f"exam-{which}", *([python, "-m", "tests.assistant_exam", "run", str(here / f"{which}-{n}.json"), "--shard", f"{n}/{AT_ONCE}"] for n in range(1, AT_ONCE + 1)), LOCAL_LLM_MODEL=model, **settings)
        do(f"old-questions-{which}", [python, "-m", "tests.ai_evaluation", str(here / f"old_questions_{which}.md")], LOCAL_LLM_MODEL=model, **settings)

    if a.plans:
        def reads(which: str, model: str) -> None:
            do(f"exam-{which}", [python, "-m", "tests.plan_words_exam", "run", str(here / f"{which}.json"), "--drawings", "42", "--seed", "2"], LOCAL_VISION_MODEL=model, **settings)

        do("drawing-plans", [python, "-m", "training.plan_examples", str(here / "sheets"), "--sheets", str(a.drawings)])
        reads("today", SEES)
        free_the_card()
        do("quantizer", ["bash", "training/build_quantizer.sh", str(here / "llama.cpp")])
        do("training", [a.trainer, "-u", "training/train_plans.py", str(here / "sheets"), str(here), "--minutes", str(a.minutes)])
        do("merging", [a.trainer, "training/train.py", "merge", str(here), "--tidy"])
        do("to-ollama", [a.trainer, "training/to_ollama.py", str(here), "--sees", "--like", SEES, "--name", NEW_SEES, "--llama-cpp", str(here / "llama.cpp")])
        reads("trained", NEW_SEES)
        sys.path.insert(0, str(ROOT))
        from tests import plan_words_exam as words
        was, now = words.load([here / "today.json"]), words.load([here / "trained.json"])
        better, said = words.verdict(was, now)
        lines = ["# The trained model for floor plans beside today's one", "", *said, "", f"Today: {SEES}", "", *words.table(was), "", f"Trained: {NEW_SEES}", "", *words.table(now)]
        (here / "result.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        print("\n" + "\n".join(lines))
        return say("Take the new model" if better else "Keep today's model")

    do("check-apart", [python, "-m", "training.check_apart", str(a.examples)], **settings)
    exam("today", TODAY)
    free_the_card()
    do("quantizer", ["bash", "training/build_quantizer.sh", str(here / "llama.cpp")])
    do("training", [a.trainer, "-u", "training/train.py", "tune", str(a.examples), str(here), "--minutes", str(a.minutes)])
    do("merging", [a.trainer, "training/train.py", "merge", str(here)])
    do("to-ollama", [a.trainer, "training/to_ollama.py", str(here), "--like", TODAY, "--name", NEW, "--llama-cpp", str(here / "llama.cpp")])
    free_the_card()
    do("same-answers", [a.trainer, "training/same_answers.py", str(a.examples), str(here / "merged"), NEW])
    exam("trained", NEW)

    sys.path.insert(0, str(ROOT))
    from tests.assistant_exam import load, table, take, verdict
    if a.exam:
        take(a.exam)
    before, after = (load(sorted(here.glob(f"{which}-*.json"))) for which in ("today", "trained"))
    good, said = verdict(before, after)
    training = json.loads((here / "training.json").read_text(encoding="utf-8"))
    sides = {f"today: {TODAY}": before, f"trained: {NEW}": after}
    lines = ["# The trained model beside today's one", "", *said, "", *(table(sides) if a.exam else [*table(sides, "sealed"), "", *table(sides, "open")]), "",
             f"Learned from {training['examples']} examples in {training['minutes']} minutes on {training['card']}. Loss on examples kept out: " + ", ".join(f"{h['kept_out']} after {h['step']} steps" for h in training["history"]) + "."]
    (here / "result.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n" + "\n".join(lines))
    say("Take the new model" if good else "Keep today's model")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""
The whole training on one graphics card, from the examples to the comparison: notebooks/train_assistant.ipynb runs this in Google Colab or in Kaggle.

    /content/venv/bin/python training/on_a_card.py folder --trainer python3 [--minutes 75] [--two-cards]
    /content/venv/bin/python training/on_a_card.py folder --trainer python3 --plans qwen3-vl:8b-instruct      (the model that reads floor plans: notebooks/train_plans.ipynb)

With --keep, everything that is needed to go on is also copied every few minutes into a folder that outlives a stop, and taken from there when `folder` is empty.

--trainer is a Python with torch, transformers, peft and bitsandbytes; the Python that runs this one has the packages of the app. Each step
that is done is remembered in the folder, so after a problem the same command goes on where it stopped. In the end folder/result.md says,
by numbers, whether the new model may take the place of today's one.
"""

from __future__ import annotations

import argparse
import atexit
import json
import os
import re
import shutil
import subprocess  # nosec B404 - programs of this computer, with fixed arguments
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
TODAY, NEW, MEANING = "qwen3:4b-instruct", "omnispace-4b", "bge-m3"
OLLAMA = "http://127.0.0.1:11434"
AT_ONCE = 3
QUIET = 60.0  # seconds without a line; then a sign of life
NOT_KEPT = ("drawing", "quantizer", "merging", "to-ollama", "same-answers")  # steps whose results are too large to keep, or done in minutes: made once more after a stop
ROOMY = 65  # GB: with less, the plan model that was downloaded is deleted between the two merges and downloaded once more
PICTURE_MODELS = {"qwen3-vl:4b-instruct": "Qwen/Qwen3-VL-4B-Instruct", "qwen3-vl:8b-instruct": "Qwen/Qwen3-VL-8B-Instruct"}


def main() -> None:
    args = argparse.ArgumentParser()
    args.add_argument("folder", type=Path)
    args.add_argument("--trainer", default="python3")
    args.add_argument("--minutes", type=float, default=75)
    args.add_argument("--examples", type=Path, default=ROOT / "training" / "examples.jsonl")
    args.add_argument("--exam", type=Path, nargs="*", default=[], help="files with the exam that was kept for the end. Without them, the questions that were worked with are asked")
    args.add_argument("--pairs", type=Path, default=ROOT / "training" / "pairs.jsonl", help="answers with their points, for the part with rewards and penalties")
    args.add_argument("--reward-minutes", type=float, default=30, help="0: without that part")
    args.add_argument("--plans", choices=PICTURE_MODELS, help="train this model that reads floor plans instead of the one that talks")
    args.add_argument("--seed", type=int, default=2, help="for --plans, which drawings the exam has")
    args.add_argument("--drawings", type=int, default=480, help="for --plans, how many are drawn to learn from")
    args.add_argument("--two-cards", action="store_true", help="Ollama was started on the second card (CUDA_VISIBLE_DEVICES=1), so today's model is examined while the first card trains")
    args.add_argument("--keep", type=Path, help="a folder that is still there after a stop, /kaggle/working for example")
    a = args.parse_args()
    sees, new_sees = a.plans or "", "omnispace-plans"
    a.folder.mkdir(parents=True, exist_ok=True)
    if a.keep and a.keep.exists() and not any(a.folder.iterdir()):
        shutil.copytree(a.keep, a.folder, dirs_exist_ok=True)
        print("Goes on with what was kept from before the stop.", flush=True)
    log = (a.folder / "log.txt").open("a", encoding="utf-8")
    began = time.monotonic()

    def say(text: str) -> None:
        line = f"[{(time.monotonic() - began) / 60:5.1f} min] {text}"
        print(line, flush=True)
        log.write(line + "\n")
        log.flush()

    one_at_a_time, kept_at = threading.Lock(), [time.monotonic()]

    def keep(minutes: float = 0.0) -> None:
        """What a stop must not cost: the answers, the steps that are done, and what the model has learned so far."""
        if not a.keep or (time.monotonic() - kept_at[0]) / 60 < minutes:
            return
        with one_at_a_time:
            kept_at[0] = time.monotonic()
            for file in sorted((f for part in ("", "addition", "rewarded", "rewarded/addition") for f in (a.folder / part).glob("*")), key=lambda f: f.suffix == ".done"):  # that a step is done comes after its results
                into = a.keep / file.relative_to(a.folder)
                if not file.is_file() or file.suffix == ".new" or file.name.startswith(NOT_KEPT) or into.exists() and into.stat().st_mtime_ns == file.stat().st_mtime_ns:
                    continue
                into.parent.mkdir(parents=True, exist_ok=True)
                try:
                    shutil.copy2(file, into.with_name(into.name + ".new"))
                    into.with_name(into.name + ".new").replace(into)
                except OSError as problem:  # the training itself does not need it
                    say(f"{file.name} could not be kept: {problem}")
            for name in ("going_on.pt", "rewarded/going_on.pt"):  # not needed any more once that part is done
                if not (a.folder / name).exists():
                    (a.keep / name).unlink(missing_ok=True)

    def room() -> str:
        """How much memory and disk is left, because too little of either ends a program without a word."""
        try:
            memory = next(int(line.split()[1]) / 1e6 for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines() if line.startswith("MemAvailable"))
        except (OSError, StopIteration):
            memory = -1.0
        return f"{memory:.0f} GB of memory and {shutil.disk_usage(a.folder).free / 1e9:.0f} GB of the disk are free"

    alive: List[Any] = []
    atexit.register(lambda: [p.kill() for p in alive if p.poll() is None])

    def start(name: str, *commands: List[str], **more: str) -> List[Any]:
        """All of them at the same time. Done once, then remembered. Nothing in the list: it was done before."""
        if (a.folder / f"{name}.done").exists():
            say(f"{name}: done before")
            return []
        say(f"{name} ...")
        env = {**os.environ, "PYTHONPATH": str(ROOT), **({"CUDA_VISIBLE_DEVICES": "0"} if a.two_cards else {}), **more}  # the other card belongs to Ollama
        running = []
        for n, command in enumerate(commands):
            out = (a.folder / f"{name}{'' if len(commands) == 1 else f'-{n + 1}'}.txt")
            running.append((name, out, subprocess.Popen(command, cwd=ROOT, env=env, stdout=out.open("w"), stderr=subprocess.STDOUT)))  # nosec B603
        alive.extend(p for *_, p in running)
        return running

    def wait(running: List[Any]) -> None:
        if not running:
            return
        name, shown, spoke = running[0][0], 0, time.monotonic()
        while any(p.poll() is None for _, _, p in running):
            time.sleep(5)
            text = running[0][1].read_text(encoding="utf-8", errors="replace")
            for line in text[shown:].splitlines() if name in ("training", "rewards") else []:
                if line.strip() and "\r" not in line and "it/s" not in line:
                    print("   ", line, flush=True)
                    spoke = time.monotonic()
            shown = len(text)
            if time.monotonic() - spoke > QUIET:
                spoke = time.monotonic()
                answered = sum(len(re.findall(r"^(?:PASS|FAIL|\d+ \w+:)", out.read_text(encoding="utf-8", errors="replace"), re.M)) for _, out, _ in running)
                say(f"{name}: still at it{f', {answered} answered' if answered else ''}; {room()}")
            keep(5)
        for _, out, p in running:
            if p.returncode:
                log.write(out.read_text(encoding="utf-8", errors="replace")[-6000:])
                log.flush()
                print(out.read_text(encoding="utf-8", errors="replace")[-3000:])
                keep()
                killed = " The computer ended it from outside, most often because the memory is full." if p.returncode in (-9, 137) else ""
                raise SystemExit(f"This step did not work: {name}.{killed} {room()}. Everything about it is in the folder; give the zip to Claude.")
        (a.folder / f"{name}.done").touch()
        say(f"{name}: done")
        keep()

    def do(name: str, *commands: List[str], **more: str) -> None:
        wait(start(name, *commands, **more))

    def free_the_card() -> None:
        for m in (sees, new_sees, f"{new_sees}-rewarded") if a.plans else (TODAY, NEW, f"{NEW}-rewarded", MEANING):
            try:
                urllib.request.urlopen(urllib.request.Request(f"{OLLAMA}/api/generate", json.dumps({"model": m, "keep_alive": 0}).encode(), {"Content-Type": "application/json"}), timeout=60).close()  # nosec B310
            except OSError:
                pass

    python, here = sys.executable, a.folder.resolve()
    settings = {"LOCAL_LLM_URL": f"{OLLAMA}/v1", "LOCAL_EMBED_MODEL": MEANING, "LOCAL_LLM_THINKING": "no", "LOCAL_LLM_SECONDS": "120", "GO_ON": "yes"}
    sys.path.insert(0, str(ROOT))

    def rewarded() -> bool:
        """Whether the part with rewards made something that is worth an exam."""
        file = here / "rewarded" / "training.json"
        return file.exists() and bool(json.loads(file.read_text(encoding="utf-8"))["used"])

    def into_ollama(folder: Path, name: str, like: str, *more: str, last: bool) -> None:
        free_the_card()
        free = shutil.disk_usage(here).free / 1e9
        say(f"{free:.0f} GB of the disk are free")
        do(f"merging-{name}", [a.trainer, "training/train.py", "merge", str(folder), *(["--tidy"] if a.plans and (last or free < ROOMY) else [])])
        do(f"to-ollama-{name}", [a.trainer, "training/to_ollama.py", str(folder), "--like", like, "--name", name, "--llama-cpp", str(here / "llama.cpp"), *more])
        free_the_card()

    def finish(good: bool, lines: List[str]) -> None:
        for part in (here / "training.json", here / "rewarded" / "training.json"):
            if part.exists():
                lines += ["", f"`{part.relative_to(here)}`: {json.dumps(json.loads(part.read_text(encoding='utf-8')))}"]
        (here / "result.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        print("\n" + "\n".join(lines))
        say("Take the new model" if good else "Keep today's model")
        if a.keep:  # all of it is in the results now
            shutil.rmtree(a.keep, ignore_errors=True)

    if a.plans:
        from tests import plan_words_exam as reading

        def begin(which: str, model: str, drawings: int, seed: int) -> List[Any]:
            return start(f"exam-{which}", [python, "-m", "tests.plan_words_exam", "run", str(here / f"{which}.json"), "--drawings", str(drawings), "--seed", str(seed)], LOCAL_VISION_MODEL=model, **settings)

        def reads(which: str, model: str, drawings: int, seed: int) -> List[Dict[str, Any]]:
            wait(begin(which, model, drawings, seed))
            return reading.load([here / f"{which}.json"])

        do("drawing-plans", [python, "-m", "training.plan_examples", str(here / "sheets"), "--sheets", str(a.drawings)])
        do("drawing-small-plans", [python, "-m", "training.plan_examples", str(here / "small_sheets"), "--sheets", str(a.drawings // 4), "--seed", "5", "--together", "4"])
        first = begin("today", sees, 42, a.seed)
        if not a.two_cards:
            wait(first)
            free_the_card()
        do("quantizer", ["bash", "training/build_quantizer.sh", str(here / "llama.cpp")])
        do("training", [a.trainer, "-u", "training/train_plans.py", str(here / "sheets"), str(here), "--minutes", str(a.minutes), "--base", PICTURE_MODELS[sees]])
        if a.reward_minutes:
            do("rewards", [a.trainer, "-u", "training/rewards.py", "plans", str(here / "small_sheets"), str(here), "--minutes", str(a.reward_minutes)])
        if a.two_cards:
            wait(first)
        was = reading.load([here / "today.json"])
        into_ollama(here, new_sees, sees, "--sees", "--tidy", last=not rewarded())
        best, choice = new_sees, []
        if rewarded():  # which of the two is better is decided on other drawings than those of the last word
            into_ollama(here / "rewarded", f"{new_sees}-rewarded", sees, "--sees", "--tidy", last=True)
            one, two = (sum(reading.counted(reads(f"choice-{n}", m, 18, 1000 + a.seed), tuple(reading.GROUPS))[k] * f for k, f in (("words", 1), ("invented", -1))) for n, m in enumerate((new_sees, f"{new_sees}-rewarded")))
            best = f"{new_sees}-rewarded" if two > one else new_sees
            choice = [f"With rewards and penalties {two}, without {one} (rooms read right, less those with something invented), on 18 other drawings. So {best} goes into the last exam."]
        now = reads("trained", best, 42, a.seed)
        better, said = reading.verdict(was, now)
        return finish(better, ["# The trained model for floor plans beside today's one", "", *said, "", *choice, "", f"Today: {sees}", "", *reading.table(was), "", f"Trained: {best}", "", *reading.table(now)])

    from tests import assistant_exam as asking

    def questions(last: bool) -> List[Any]:
        """The files with the questions of the last exam, or of the one that everybody has worked with."""
        return list(a.exam) if last and a.exam else [None]

    def ask_part(which: str, model: str, last: bool, n: int) -> List[Any]:
        file = questions(last)[n - 1]
        return start(f"exam-{which}-{n}", *([python, "-m", "tests.assistant_exam", "run", str(here / f"{which}-{n}-{k}.json"), "--shard", f"{k}/{AT_ONCE}"] for k in range(1, AT_ONCE + 1)),
                     LOCAL_LLM_MODEL=model, **settings, **({"EXAM_FILE": str(file.resolve())} if file else {}))

    def exam(which: str, model: str, last: bool) -> List[List[Path]]:
        for n in range(1, len(questions(last)) + 1):
            wait(ask_part(which, model, last, n))
        return answers(which, last)

    def answers(which: str, last: bool) -> List[List[Path]]:
        return [sorted(here.glob(f"{which}-{n}-[0-9].json")) for n in range(1, len(questions(last)) + 1)]

    do("check-apart", [python, "-m", "training.check_apart", str(a.examples)])
    for n, file in enumerate(a.exam, 1):
        do(f"check-apart-from-the-last-exam-{n}", [python, "-m", "training.check_apart", str(a.examples)], EXAM_FILE=str(file.resolve()))
    today: List[BaseException] = []

    def examine_today() -> None:
        try:
            exam("today", TODAY, True)
        except BaseException as problem:  # noqa: BLE001 - said once more by the main part, which waits for it
            today.append(problem)

    beside = threading.Thread(target=examine_today, daemon=True)
    beside.start()
    if not a.two_cards:
        beside.join()
        free_the_card()
    do("quantizer", ["bash", "training/build_quantizer.sh", str(here / "llama.cpp")])
    do("training", [a.trainer, "-u", "training/train.py", "tune", str(a.examples), str(here), "--minutes", str(a.minutes)])
    if a.reward_minutes and a.pairs.exists():
        do("rewards", [a.trainer, "-u", "training/rewards.py", "words", str(a.pairs), str(here), "--minutes", str(a.reward_minutes)])
    beside.join()
    if today:
        raise today[0]
    before = answers("today", True)
    into_ollama(here, NEW, TODAY, last=not rewarded())
    do("same-answers", [a.trainer, "training/same_answers.py", str(a.examples), str(here / "merged"), NEW])
    shutil.rmtree(here / "merged", ignore_errors=True)  # 8 GB that nobody needs any more
    free_the_card()
    best, choice = NEW, []
    if rewarded():
        into_ollama(here / "rewarded", f"{NEW}-rewarded", TODAY, last=True)
        both = [asking.load(exam(f"choice-{n}", m, False)[0]) for n, m in enumerate((NEW, f"{NEW}-rewarded"))]
        plain, with_rewards = (sum(not r["wrong"] for r in side.values()) for side in both)
        best = f"{NEW}-rewarded" if with_rewards > plain else NEW
        choice = [f"With rewards and penalties {with_rewards} right, without {plain}, of the {len(both[0])} questions that were worked with. So {best} goes into the last exam."]
    after = exam("trained", best, True)
    (was, now), cases = asking.several(questions(True), [before, after])  # judged by the rules of each exam
    good, said = asking.verdict(was, now, cases)
    finish(good, ["# The trained model beside today's one", "", *said, "", *choice, "", *asking.how_good(f"Trained, {best}", now), "", *asking.how_good(f"Today, {TODAY}", was), "", *asking.table({f"today: {TODAY}": was, f"trained: {best}": now})])


if __name__ == "__main__":
    main()

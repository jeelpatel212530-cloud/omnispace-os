#!/usr/bin/env python3
"""
The same questions for several models of the assistant, side by side: which one is better in each kind, and whether it reaches the bar for the pilot.

    python training/compare_models.py folder --exam one.py two.py --model qwen3:4b-instruct=http://127.0.0.1:11434 --model gemma4:12b=http://127.0.0.1:11435

Nothing is trained. The first model is today's one, and the others are compared with it. Every part that is done stays in `folder`, so after a stop the same command goes on
with the next one. In the end folder/result.md and folder/result.json hold counts and which questions were right, by number: no question and no answer, so
that an exam that is kept for the end stays closed. notebooks/compare_models.ipynb runs this in Kaggle or in Google Colab.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess  # nosec B404 - programs of this computer, with fixed arguments
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Tuple

ROOT = Path(__file__).resolve().parent.parent
MEANING = "bge-m3"
PARTS = 6  # of each exam: what is lost by a stop is one of them at most
TRIES = 3


def file_name(model: str) -> str:
    return re.sub(r"[^\w.-]+", "-", model)


def places(folder: Path, model: str, exams: int) -> List[List[Path]]:
    """One file for each part of each exam."""
    return [[folder / f"{file_name(model)}-{n}-{k}.json" for k in range(1, PARTS + 1)] for n in range(1, exams + 1)]


class Asking:
    """The questions for one model, a few at the same time."""

    def __init__(self, folder: Path, exams: List[Path], python: str = sys.executable) -> None:
        self.folder, self.exams, self.python, self.one_at_a_time = folder, exams, python, threading.Lock()
        self.began, self.done, self.all = time.monotonic(), 0, 0

    def say(self, text: str) -> None:
        with self.one_at_a_time:
            print(f"{(time.monotonic() - self.began) / 60:5.0f} min  {text}", flush=True)

    def part(self, model: str, url: str, exam: int, part: int) -> None:
        file = places(self.folder, model, len(self.exams))[exam - 1][part - 1]
        whole = file.with_suffix(".whole")  # written when every question of this part has an answer
        if not whole.exists():
            settings = {**os.environ, "EXAM_FILE": str(self.exams[exam - 1].resolve()), "LOCAL_LLM_URL": f"{url}/v1", "LOCAL_LLM_MODEL": model, "LOCAL_EMBED_MODEL": MEANING, "LOCAL_LLM_THINKING": "sums" if "gemma4" in model else "no", "LOCAL_LLM_SECONDS": os.getenv("LOCAL_LLM_SECONDS") or "300", "GO_ON": "1", "PYTHONPATH": str(ROOT)}
            log = file.with_suffix(".log")
            for _ in range(TRIES):
                with log.open("a", encoding="utf-8") as out:
                    code = subprocess.run([self.python, "-m", "tests.assistant_exam", "run", str(file), "--shard", f"{part}/{PARTS}"], cwd=ROOT, env=settings, stdout=out, stderr=subprocess.STDOUT, check=False).returncode  # nosec B603
                if code == 0:
                    break
                self.say(f"{model}: exam {exam}, part {part} stopped and is asked again")
                time.sleep(5)
            else:
                raise SystemExit(f"{model}: exam {exam}, part {part} stopped {TRIES} times. The end of {log}:\n" + "\n".join(line for line in log.read_text(encoding="utf-8").splitlines()[-15:] if not line.startswith(("PASS", "FAIL", "SAID"))))
            whole.touch()
        self.done += 1
        self.say(f"{model}: exam {exam}, part {part} of {PARTS} is done ({self.done} of {self.all} parts of all)")

    def everything(self, models: List[Tuple[str, str, int]]) -> None:
        """
        `models`: the name, where its Ollama is, and how many questions at the same time. Two models with the same Ollama take turns, because one card has no
        room for both. One model with two of them, a card each, shares its questions between them.
        """
        names = list(dict.fromkeys(name for name, _, _ in models))
        self.all = len(names) * len(self.exams) * PARTS
        cards = list(dict.fromkeys(url for _, url, _ in models))
        left = {name: [(n, k) for n in range(1, len(self.exams) + 1) for k in range(1, PARTS + 1)][::-1] for name in names}

        def some_of(name: str, card: str) -> None:
            while left[name]:
                try:
                    job = left[name].pop()  # one at a time, whoever asks
                except IndexError:
                    return
                self.part(name, card, *job)

        def one_card(card: str) -> None:
            for name, url, at_once in models:
                if url == card:
                    with ThreadPoolExecutor(at_once) as some:
                        list(some.map(lambda _: some_of(name, card), range(at_once)))  # noqa: B023 - used at once

        with ThreadPoolExecutor(len(cards)) as side_by_side:
            list(side_by_side.map(one_card, cards))


def result(folder: Path, exams: List[Path], models: List[str]) -> Tuple[str, Dict[str, Any]]:
    """Counts for each kind, and how sure they are. Never a question or an answer."""
    from tests import assistant_exam as asking

    sides, cases = asking.several(list(exams), [places(folder, m, len(exams)) for m in models])
    lines = ["# Which model is better" if len(models) > 1 else f"# How good {models[0]} is", "", *asking.table(dict(zip(models, sides, strict=True))), ""]
    for name, side in zip(models, sides, strict=True):
        seconds = sorted(a["seconds"] for a in side.values())
        lines += ["", *asking.how_good(name, side), f"Half of the answers took less than {seconds[len(seconds) // 2]:.0f} seconds, nine of ten less than {seconds[len(seconds) * 9 // 10]:.0f}."]
        kinds: Dict[str, List[bool]] = {}
        for n, a in side.items():
            kinds.setdefault(n.rsplit(" ", 1)[0], []).append(not a["wrong"])
        below = [f"{kind} {sum(some)} of {len(some)}" for kind, some in kinds.items() if sum(some) <= 0.95 * len(some)]
        lines.append(f"Kinds that are not above 95 %: {', '.join(below) or 'none'}.")
    for name, side in list(zip(models, sides, strict=True))[1:]:
        lines += ["", f"## {name} in the place of {models[0]}", "", *asking.verdict(sides[0], side, cases)[1]]
    return "\n".join(lines) + "\n", {name: {n: {"right": not a["wrong"], "mistake": a["mistake"] if a["wrong"] else "", "seconds": a["seconds"]} for n, a in side.items()} for name, side in zip(models, sides, strict=True)}


def main() -> None:
    args = argparse.ArgumentParser(description="The same questions for several models")
    args.add_argument("folder", type=Path)
    args.add_argument("--exam", type=Path, nargs="+", required=True)
    args.add_argument("--model", action="append", required=True, help="name=address of its Ollama, and =how many at the same time if not 3")
    a = args.parse_args()
    a.folder.mkdir(parents=True, exist_ok=True)
    models = [(name, url, int(more[0]) if more else 3) for name, url, *more in (m.split("=") for m in a.model)]
    Asking(a.folder, a.exam).everything(models)
    text, flags = result(a.folder, a.exam, list(dict.fromkeys(name for name, *_ in models)))
    (a.folder / "result.json").write_text(json.dumps(flags, indent=1), encoding="utf-8")
    (a.folder / "result.md").write_text(text, encoding="utf-8")
    print(text, flush=True)


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    main()

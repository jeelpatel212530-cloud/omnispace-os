#!/usr/bin/env python3
"""
How often the language model puts a question into the right English, on the questions of the practice colleges (training/colleges.py), whose English the
program knows. Also how close the embedding model finds a question and its translation, for right and for wrong ones. No question of an exam is asked.

    python -m tests.translations_exam [--first 120]
"""

from __future__ import annotations

import argparse
import collections
import random
from typing import Any, Dict, List

from training.colleges import FREE_ASKS, ROOM_ASKS, TOPICS, UNKNOWN, WISH_ASKS


def questions() -> List[Any]:
    slots = {"r": "B204", "n": "46", "a": "11:00", "b": "13:00"}
    found = []
    for ways in (*(t.asks for t in TOPICS), UNKNOWN, *ROOM_ASKS.values(), FREE_ASKS, *WISH_ASKS.values()):
        for language, texts in ways.items():
            found += [(language, text.format(**slots)) for text in texts if language != "en"]
    return list(dict.fromkeys(found))


def main() -> None:
    from backend.assistant_model import in_simple_english, to_translate
    from backend.local_llm import LocalModel, alike, pack_vector, unpack_vector
    from training.gather import means_the_same
    args = argparse.ArgumentParser()
    args.add_argument("--first", type=int, default=150)
    model, asked = LocalModel.from_env(), questions()
    random.Random(4).shuffle(asked)
    right: Dict[str, List[int]] = collections.defaultdict(lambda: [0, 0, 0])
    close: Dict[bool, List[float]] = {True: [], False: []}
    for language, question in asked[:args.parse_args().first]:
        raw = (model.chat(to_translate(question), None, None, short=True)["content"] or "").strip()
        same = means_the_same(question, raw)
        used = in_simple_english(model, question)  # what the app takes, after its own checks
        one, two = (unpack_vector(pack_vector(v)) for v in model.embed([question, raw or "nothing"]))
        near = alike(one, two) or 0.0
        close[same].append(near)
        for n, true in enumerate((True, same, bool(used) and means_the_same(question, used or ""))):
            right[language][n] += true
        print(f"{'right' if same else 'WRONG'} {near:.2f} {language}: {question} -> {raw[:120]}" + ("" if used else " (not used)"), flush=True)
    for language, (all_of_them, good, after) in sorted(right.items()):
        print(f"{language}: {good} of {all_of_them}, used and right {after}")
    print("all:", sum(r[1] for r in right.values()), "of", sum(r[0] for r in right.values()), "used and right", sum(r[2] for r in right.values()))
    for same, how in close.items():
        print("right" if same else "wrong", " ".join(f"{x:.2f}" for x in sorted(how)))


if __name__ == "__main__":
    main()

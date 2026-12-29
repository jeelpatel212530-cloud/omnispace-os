#!/usr/bin/env python3
"""
How well a model that sees pictures reads what is written in the rooms of a floor plan. A program draws the plans (training/plan_examples.py, with names,
codes and letters that the training doesn't have), so every word is known. It counts a room as right only if every letter and digit of it is right.

    python -m tests.plan_words_exam run answers.json [--drawings 48] [--seed 1] [--shard 1/8]
    python -m tests.plan_words_exam show answers*.json

LOCAL_LLM_URL and LOCAL_VISION_MODEL say which model. Another --seed gives an exam that nobody has seen.
"""

from __future__ import annotations

import argparse
import collections
import json
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple

GROUPS = {"clean": "clean drawings", "scan": "scans", "photo": "ordinary photos", "poor photo": "poor photos"}
TARGET = ("clean", "scan", "photo")  # the 95 % is for these; a poor photo is counted on its own
Asked = List[Dict[str, str]]


def plain(text: Any) -> str:
    return "".join(c for c in str(text or "").lower() if c.isalnum())


def run(out: Path, drawings: int, seed: int, shard: Tuple[int, int]) -> None:
    from backend.local_llm import LocalModel, LocalModelError
    from backend.plan_reading import ask_names
    from training.plan_examples import one
    model = LocalModel.that_sees()
    model.seconds = 1500
    made: List[Dict[str, Any]] = []
    for k in range(shard[0] - 1, drawings, shard[1]):
        for sheet in one((seed * 100_000 + k, True)):
            began, said, wrong = time.monotonic(), "", ""
            try:
                said = model.chat([{"role": "system", "content": sheet["system"]}, {"role": "user", "content": [{"text": sheet["ask"]}, {"mime": "image/jpeg", "data": sheet["picture"]}]}])["content"]
            except LocalModelError as problem:
                wrong = str(problem)
            read = _as_the_app(ask_names, said, len(sheet["answer"]))
            rooms = [{"wanted": w["text"], "kind": w["kind"], "said": read.get(n, ("", ""))[0], "said_kind": read.get(n, ("", ""))[1]} for n, w in enumerate(sheet["answer"].values())]
            made.append({"how": sheet["how"], "drawing": k, "seconds": round(time.monotonic() - began), "problem": wrong, "rooms": rooms})
            print(f"{k} {sheet['how']}: {sum(plain(r['wanted']) == plain(r['said']) for r in rooms)} of {len(rooms)} in {made[-1]['seconds']} s {wrong}", flush=True)
            out.write_text(json.dumps({"model": model.model, "seed": seed, "sheets": made}, ensure_ascii=False), encoding="utf-8")


def _as_the_app(ask_names: Any, said: str, rooms: int) -> Dict[int, Tuple[str, str]]:
    """What the app takes from this answer, with its own rules."""
    import backend.plan_reading as reading
    from backend.plan_reading import json_in
    before = reading._cut_out
    try:
        reading._cut_out = lambda sheet, numbers: ""  # the picture was made and shown already
        return dict(ask_names({}, list(range(rooms)), lambda prompt, content: (json_in(said), ""))[0])
    finally:
        reading._cut_out = before


def show(files: List[Path]) -> None:
    sheets = [s for f in files for s in json.loads(f.read_text(encoding="utf-8"))["sheets"]]
    count: Dict[str, collections.Counter[str]] = {how: collections.Counter() for how in GROUPS}
    for sheet in sheets:
        c = count[sheet["how"]]
        c["no answer"] += bool(sheet["problem"])
        for r in sheet["rooms"]:
            written = bool(plain(r["wanted"]))
            c["rooms" if written else "blank"] += 1
            c["words" if written else "left blank"] += plain(r["wanted"]) == plain(r["said"])
            c["kind"] += written and r["kind"] == r["said_kind"]
            c["number"] += written and plain(r["wanted"].split("\n")[0]) in plain(r["said"])
    print(f"{'':18}rooms with words | every letter right | first line right | kind right | empty rooms left empty")
    for name, some in [*((GROUPS[how], (how,)) for how in GROUPS), ("without poor ones", TARGET)]:
        c = sum((count[how] for how in some), collections.Counter())
        n = c["rooms"] or 1
        print(f"{name:18}{c['rooms']:16} | {c['words']:6} ({c['words'] / n:6.1%}) | {c['number']:6} ({c['number'] / n:6.1%}) | {c['kind'] / n:10.1%} | {c['left blank']} of {c['blank']}" + (f", {c['no answer']} sheets without an answer" if c["no answer"] else ""))
    seconds = sorted(s["seconds"] for s in sheets)
    print(f"{len(sheets)} sheets, {seconds[len(seconds) // 2] if seconds else 0} s for one in the middle")
    for sheet in sheets:
        for r in sheet["rooms"]:
            if plain(r["wanted"]) != plain(r["said"]) or r["kind"] != r["said_kind"]:
                print(f"WRONG {sheet['how']}: {r['wanted']!r} {r['kind']} -> {r['said']!r} {r['said_kind']}")


def main() -> None:
    args = argparse.ArgumentParser()
    args.add_argument("what", choices=("run", "show"))
    args.add_argument("files", nargs="+", type=Path)
    args.add_argument("--drawings", type=int, default=48)
    args.add_argument("--seed", type=int, default=1)
    args.add_argument("--shard", default="1/1")
    a = args.parse_args()
    if a.what == "show":
        return show(a.files)
    n, of = a.shard.split("/")
    run(a.files[0], a.drawings, a.seed, (int(n), int(of)))


if __name__ == "__main__":
    main()

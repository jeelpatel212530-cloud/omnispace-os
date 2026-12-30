#!/usr/bin/env python3
"""
How well a model that sees pictures reads what is written in the rooms of a floor plan. A program draws the plans (training/plan_examples.py, with names,
codes and letters that the training doesn't have), so every word is known. It counts a room as right only if every letter and digit of it is right.

    python -m tests.plan_words_exam run answers.json [--drawings 48] [--seed 1] [--shard 1/8]
    python -m tests.plan_words_exam show answers*.json

--twice: every sheet is read a second time with its rooms in the other order. Where both readings differ, the app could say that it is not sure.
LOCAL_LLM_URL and LOCAL_VISION_MODEL say which model. Another --seed gives an exam that nobody has seen.
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple

GROUPS = {"clean": "clean drawings", "scan": "scans", "photo": "ordinary photos", "poor photo": "poor photos"}
TARGET = ("clean", "scan", "photo")  # the 95 % is for these; a poor photo is counted on its own
Asked = List[Dict[str, str]]


def plain(text: Any) -> str:
    return "".join(c for c in str(text or "").lower() if c.isalnum())


def run(out: Path, drawings: int, seed: int, shard: Tuple[int, int], twice: bool = False) -> None:
    from backend.local_llm import LocalModel, LocalModelError
    from backend.plan_reading import ask_names
    from training.plan_examples import apart, one
    model = LocalModel.that_sees()
    model.seconds = 1500
    made: List[Dict[str, Any]] = []
    if os.getenv("GO_ON") and out.exists():  # the program was stopped in the middle: what was read then is not read again
        there = json.loads(out.read_text(encoding="utf-8"))
        made = there["sheets"] if (there["model"], there["seed"]) == (model.model, seed) else []
    left = len(made)

    def reading(sheet: Dict[str, Any], picture: str) -> Tuple[Dict[int, Tuple[str, str]], str]:
        try:
            said = model.chat([{"role": "system", "content": sheet["system"]}, {"role": "user", "content": [{"text": sheet["ask"]}, {"mime": "image/jpeg", "data": picture}]}])["content"]
        except LocalModelError as problem:
            return {}, str(problem)
        return _as_the_app(ask_names, said, len(sheet["answer"])), ""

    numbers = range(shard[0] - 1, drawings, shard[1])
    with apart() as pool:
        drawn = pool.map(one, [(seed * 100_000 + k, True) for k in numbers], chunksize=1)
    for k, sheets in zip(numbers, drawn, strict=True):
        for sheet in sheets:
            if left:
                left -= 1
                continue
            began = time.monotonic()
            read, wrong = reading(sheet, sheet["picture"])
            rooms = [{"wanted": w["text"], "kind": w["kind"], "said": read.get(n, ("", ""))[0], "said_kind": read.get(n, ("", ""))[1]} for n, w in enumerate(sheet["answer"].values())]
            if twice:
                other, _ = reading(sheet, sheet["again"])
                for n, r in enumerate(rooms):
                    r["said_again"] = other.get(len(rooms) - 1 - n, ("", ""))[0]
            made.append({"how": sheet["how"], "drawing": k, "seconds": round(time.monotonic() - began), "problem": wrong, "picture": hashlib.sha256(sheet["picture"].encode()).hexdigest()[:12], "rooms": rooms})
            print(f"{k} {sheet['how']}: {sum(plain(r['wanted']) == plain(r['said']) for r in rooms)} of {len(rooms)} in {made[-1]['seconds']} s, picture {made[-1]['picture']} {wrong}", flush=True)
            if os.getenv("SHOW_WRONG") and sheet["how"] == "clean" and any(plain(r["wanted"]) != plain(r["said"]) for r in rooms):
                print("PICTURE", k, sheet["picture"])  # a clean drawing that was read wrongly is worth a look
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


def kinds(room: Dict[str, Any]) -> Tuple[str, str]:
    """What the app takes such a room for: it goes by the words, and by what the model says only where the words don't tell."""
    from backend.plan_reading import understood
    return understood(room["wanted"]).kind or room["kind"], understood(room["said"]).kind or room["said_kind"]


def load(files: List[Path]) -> List[Dict[str, Any]]:
    return [s for f in files for s in json.loads(f.read_text(encoding="utf-8"))["sheets"]]


def counted(sheets: List[Dict[str, Any]], groups: Tuple[str, ...]) -> Dict[str, int]:
    c: collections.Counter[str] = collections.Counter({"rooms": 0, "words": 0, "blank": 0, "left blank": 0, "kind": 0, "first line": 0, "no answer": 0, "invented": 0})
    for sheet in sheets:
        if sheet["how"] not in groups:
            continue
        c["no answer"] += bool(sheet["problem"])
        for r in sheet["rooms"]:
            wanted, read = plain(r["wanted"]), plain(r["said"])
            c["rooms" if wanted else "blank"] += 1
            c["words" if wanted else "left blank"] += wanted == read
            c["kind"] += bool(wanted) and len(set(kinds(r))) == 1
            c["first line"] += bool(wanted) and plain(r["wanted"].split("\n")[0]) in read
            c["invented"] += bool(read) and wanted != read  # words that are not there look right to a person
    return dict(c)


def table(sheets: List[Dict[str, Any]]) -> List[str]:
    lines = ["| | rooms with words | every letter right | first line right | kind right | something wrong was read | empty rooms left empty |", "|---|---|---|---|---|---|---|"]
    for name, groups in [*((GROUPS[how], (how,)) for how in GROUPS), ("without the poor photos", TARGET)]:
        c = counted(sheets, groups)
        n = c["rooms"] or 1
        lines.append(f"| {name} | {c['rooms']} | {c['words']} ({c['words'] / n:.1%}) | {c['first line']} ({c['first line'] / n:.1%}) | {c['kind'] / n:.1%} | {c['invented']} | {c['left blank']} of {c['blank']}" + (f", {c['no answer']} sheets without an answer" if c["no answer"] else "") + " |")
    return lines


def verdict(before: List[Dict[str, Any]], after: List[Dict[str, Any]]) -> Tuple[bool, List[str]]:
    """Whether the trained model may take the place of today's one: clearly more rooms right in all together, and in no group and in nothing else worse."""
    def same(sheets: List[Dict[str, Any]]) -> List[Any]:
        return [[s["drawing"], s["how"], [r["wanted"] for r in s["rooms"]]] for s in sorted(sheets, key=lambda s: (s["drawing"], s["rooms"][0]["wanted"], len(s["rooms"])))]

    if same(before) != same(after) or not before:
        return False, ["The two did not answer the same sheets, so nothing can be said."]
    b, a, why = counted(before, tuple(GROUPS)), counted(after, tuple(GROUPS)), []
    if a["words"] - b["words"] < 0.02 * b["rooms"]:
        why.append(f"Not clearly better: {b['words']} before, {a['words']} after, of {b['rooms']}.")
    for how, name in GROUPS.items():
        x, y = counted(before, (how,)), counted(after, (how,))
        for key, what in (("words", "rooms read right"), ("kind", "kinds"), ("left blank", "empty rooms left empty")):
            if y[key] < x[key] - 0.01 * x["rooms"]:
                why.append(f"Worse on {name}, {what}: {x[key]} before, {y[key]} after.")
        if y["no answer"] > x["no answer"]:
            why.append(f"More sheets without an answer on {name}.")
    if a["invented"] > b["invented"]:
        why.append(f"More rooms with something wrong in them: {b['invented']} before, {a['invented']} after.")
    a = counted(after, TARGET)
    share = a["words"] / (a["rooms"] or 1)
    return not why, [("Better: the trained model may take the place of today's one." if not why else "Keep today's model."), *why,
                     f"Every letter right in {share:.1%} of the rooms with words, without the poor photos. " + ("That is more than 95 %." if share > 0.95 else "That is not more than 95 %.")]


def show(files: List[Path]) -> None:
    sheets = load(files)
    print("\n".join(table(sheets)))
    seconds = sorted(s["seconds"] for s in sheets)
    twice = [(s["how"], r) for s in sheets for r in s["rooms"] if "said_again" in r and plain(r["wanted"])]
    for how, name in GROUPS.items():
        some = [(plain(r["wanted"]) == plain(r["said"]), plain(r["said"]) == plain(r["said_again"])) for h, r in twice if h == how]
        if some:
            print(f"read twice, {name}: both readings the same for {sum(same for _, same in some)} of {len(some)}, {sum(same and not right for right, same in some)} of those wrong; different for {sum(not same for _, same in some)}, {sum(right and not same for right, same in some)} of those right the first time")
    print(f"{len(sheets)} sheets, {seconds[len(seconds) // 2] if seconds else 0} s for one in the middle")
    for sheet in sheets:
        for r in sheet["rooms"]:
            right, taken = kinds(r)
            if plain(r["wanted"]) != plain(r["said"]) or right != taken:
                print(f"WRONG {sheet['how']}: {r['wanted']!r} {right} -> {r['said']!r} {taken}")


def main() -> None:
    args = argparse.ArgumentParser()
    args.add_argument("what", choices=("run", "show"))
    args.add_argument("files", nargs="+", type=Path)
    args.add_argument("--drawings", type=int, default=48)
    args.add_argument("--seed", type=int, default=1)
    args.add_argument("--shard", default="1/1")
    args.add_argument("--twice", action="store_true")
    a = args.parse_args()
    if a.what == "show":
        return show(a.files)
    n, of = a.shard.split("/")
    run(a.files[0], a.drawings, a.seed, (int(n), int(of)), a.twice)


if __name__ == "__main__":
    main()

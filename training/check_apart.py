#!/usr/bin/env python3
"""
Proves that the model never practised on the exam: no question of the exam, no document and no fact of it is in the examples, also not in
other numbers or room codes. A comparison is worth nothing without that.

    python -m training.check_apart examples.jsonl        (EXAM_FILE=file.py: another exam than those in the repository)
"""

from __future__ import annotations

import json
import os
import re
import sys
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Dict, Iterator, List, Tuple

from tests import assistant_exam as other
from tests.assistant_exam import plain

ROOT = Path(__file__).resolve().parents[1]


def bare(text: str) -> str:
    """Without room codes, numbers and signs, so that only the wording is compared."""
    text = re.sub(r"\b[A-Z]{1,3}-?\d+\w*\b|\d+", " ", plain(text))
    return " ".join(re.findall(r"[^\W\d_\u0964]+(?:[\u0900-\u0dff]*)", text.lower()))


def exam_words() -> Iterator[str]:
    for case in other.CASES:
        yield case.ask
        if case.before:
            yield case.before
    for wish in other.WISHES:
        yield wish.ask


def alike(asks: List[str], most: float = 0.9) -> List[str]:
    """Questions of the training that are, but for numbers and rooms, nearly a question of the exam."""
    exam = [(e, bare(e)) for e in dict.fromkeys(exam_words())]
    found = []
    for ask in dict.fromkeys(asks):
        words = bare(ask)
        for original, theirs in exam:
            if words == theirs or SequenceMatcher(None, words, theirs, autojunk=False).ratio() >= most:
                found.append(f"{ask}  ~  {original}")
    return found


def _same_form(row: Dict[str, Any], wishes: Dict[Tuple[Any, ...], str]) -> str:
    if row["kind"] != "forms" or "learn" not in row:
        return ""
    try:
        said = json.loads(str(row["messages"][-1].get("content")))
        form = (said.pop("task", ""), *sorted((k, str(v)) for k, v in said.items() if k != "only_trouble"))
    except (ValueError, AttributeError):
        return ""
    return f"the same form as: {wishes[form]}" if form in wishes else ""


def in_common(rows: List[Dict[str, Any]]) -> List[Tuple[int, str]]:
    """Which examples have something in common with the exam that is read at the moment, and what."""
    # What is learned counts as well: a translation can be a question of the exam although the question it came from is in Marathi, and so can a filled form.
    english = {n: str(r["messages"][-1].get("content") or "") for n, r in enumerate(rows) if r["kind"] == "into English" and "learn" in r}
    asks = {why.split("  ~  ")[0]: why for why in alike([*(r["ask"] for r in rows), *english.values()])}
    wishes = {(w.task, *sorted((k, str(v)) for k, v in w.args.items() if k != "only_trouble")): w.ask for w in other.WISHES}
    facts = [(name, s) for name, (_, text) in other.DOCUMENTS.items() for s in re.split(r"(?<=[.!?])\s+", text) if len(s) > 30]
    found = []
    for n, r in enumerate(rows):
        said = "\n".join(str(m.get("content") or "") for m in r["messages"])
        why = asks.get(r["ask"]) or asks.get(english.get(n, "")) or _same_form(r, wishes) or next((f"{name}: {s[:80]}" for name, s in facts if s in said), "")
        if why:
            found.append((n, why))
    return found


def exams() -> List[Path]:
    """All the exams that are open, or the one that EXAM_FILE names."""
    return [Path(os.environ["EXAM_FILE"])] if os.getenv("EXAM_FILE") else [ROOT / f"tests/{name}.py" for name in ("assistant_exam", "assistant_exam_two", "assistant_exam_three", "assistant_exam_four", "assistant_exam_five", "assistant_exam_six", "assistant_exam_seven", "assistant_exam_eight", "assistant_exam_nine")]


def main() -> None:
    rows = [json.loads(line) for line in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines() if line.strip()]
    wrong = False
    for exam in exams():
        other.take(exam)
        problems = in_common(rows)
        wrong |= bool(problems)
        print(f"{exam.stem}: {len(rows)} examples with {len({r['ask'] for r in rows})} different questions, {len(list(exam_words()))} sentences of the exam: " + ("nothing in common" if not problems else "TOO ALIKE"))
        print("".join(f"  line {n + 1}: {why}\n" for n, why in problems), end="")
    sys.exit(wrong)


if __name__ == "__main__":
    main()

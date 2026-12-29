#!/usr/bin/env python3
"""
Proves that the model never practised on the exam: no question of the exam, no document and no fact of it is in the examples, also not in
other numbers or room codes. A comparison is worth nothing without that.

    python -m training.check_apart examples.jsonl        (EXAM_FILE=file.py: another exam than the one in the repository)
"""

from __future__ import annotations

import json
import os
import re
import sys
from difflib import SequenceMatcher
from pathlib import Path
from typing import Iterator, List

from tests import assistant_exam as other
from tests.assistant_exam import plain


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


def main() -> None:
    if os.getenv("EXAM_FILE"):
        other.take(Path(os.environ["EXAM_FILE"]))
    rows = [json.loads(line) for line in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines() if line.strip()]
    problems = alike([r["ask"] for r in rows])
    everything = "\n".join(str(m.get("content") or "") for r in rows for m in r["messages"])
    for name, (_, text) in other.DOCUMENTS.items():
        problems += [f"{name}: {s[:80]}" for s in re.split(r"(?<=[.!?])\s+", text) if len(s) > 30 and s in everything]
    print(f"{len(rows)} examples with {len({r['ask'] for r in rows})} different questions, {len(list(exam_words()))} sentences of the exam: " + ("nothing in common" if not problems else "TOO ALIKE"))
    print("\n".join(problems))
    sys.exit(bool(problems))


if __name__ == "__main__":
    main()

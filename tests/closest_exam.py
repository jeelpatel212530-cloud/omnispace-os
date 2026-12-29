#!/usr/bin/env python3
"""
How well the embedding model finds the sentence that answers a question, before any language model reads it. For the questions of the working exams whose
answer is a number or a time: at which place that sentence stands (1 is best), alone and with the title of its document in front, and how close the best
sentence is where nothing is known. Needs LOCAL_LLM_URL and LOCAL_EMBED_MODEL. Only the open exams are asked.

    python -m tests.closest_exam tests/assistant_exam_two.py
"""

from __future__ import annotations

import collections
import re
import sys
from pathlib import Path
from typing import Any, Dict, List


def main() -> None:
    from backend.knowledge import _SENTENCE, for_readers
    from backend.local_llm import LocalModel, alike, pack_vector, unpack_vector
    from tests import assistant_exam as exam
    model = LocalModel.from_env()

    def meant(texts: List[str]) -> List[Any]:
        return [unpack_vector(pack_vector(v)) for v in model.embed(texts)]

    for name in ("", *sys.argv[1:]):
        if name:
            exam.take(Path(name))
        alone, titled = [], []
        for text in (t for _, t in exam.DOCUMENTS.values()):
            sentences = [s.strip() for s in _SENTENCE.split(for_readers(text)) if len(s.strip()) >= 12]
            title = re.split(r"[.\n]", text.strip())[0]
            alone += sentences
            titled += [s if s.startswith(title) else f"{title}: {s}" for s in sentences]
        vectors = {"alone": meant(alone), "with title": meant(titled)}
        places: Dict[Any, List[int]] = collections.defaultdict(list)
        near: Dict[Any, List[float]] = collections.defaultdict(list)
        for case in exam.CASES:
            wanted = [h for h in case.has if h.startswith("TIME ") or re.search(r"\\d|\d", h)]
            if case.kind not in (exam.FACT, exam.WORLD, exam.MADE_UP, exam.ORDER) or not wanted and case.kind != exam.MADE_UP:
                continue
            [asked] = meant([case.ask])
            for way, of_them in vectors.items():
                order = sorted(range(len(alone)), key=lambda k: -(alike(asked, of_them[k]) or 0))
                close = alike(asked, of_them[order[0]]) or 0.0
                if case.kind == exam.MADE_UP:
                    near[(way, "nothing is known")].append(close)
                    continue
                place = next((n for n, k in enumerate(order, 1) if any(exam.there(h, alone[k]) for h in wanted)), 99)
                places[(way, "English" if case.language == "en" else "other languages")].append(place)
                near[(way, "known")].append(close)
                if way == "with title" and place > 2:
                    print(f"  {place}: {case.ask} | first: {titled[order[0]][:110]}")
        print(f"\n{name or 'first exam'}: {len(alone)} sentences")
        for key, of_it in sorted(places.items()):
            print(f"  {key}: {len(of_it)} questions, first {sum(p == 1 for p in of_it)}, among two {sum(p <= 2 for p in of_it)}, among three {sum(p <= 3 for p in of_it)}, among five {sum(p <= 5 for p in of_it)}")
        for key, how in sorted(near.items()):
            print(f"  {key}: closest from {min(how):.2f} to {max(how):.2f}, {' '.join(f'{x:.2f}' for x in sorted(how))}")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""
Whether the passages that the assistant's language model gets hold the answer, before any language model reads them. For the questions of the working exams
that are answered from a document: how many find everything that the answer needs, as the search chooses now, and without looking at single sentences.
Needs LOCAL_LLM_URL and LOCAL_EMBED_MODEL. Only the open exams are asked.

    python -m tests.search_exam tests/assistant_exam_two.py tests/assistant_exam_three.py
"""

from __future__ import annotations

import base64
import logging
import re
import sys
import time
from pathlib import Path


def main() -> None:
    import tests.conftest  # noqa: F401
    from backend import knowledge as documents
    from backend.local_llm import LocalModel
    from backend.deps import knowledge
    from tests import assistant_exam as exam
    from tests.ai_evaluation import COLLEGE, Evaluation

    logging.disable(logging.WARNING)
    print(LocalModel.from_env().embed_model)
    for name in ("", *sys.argv[1:]):
        if name:
            exam.take(Path(name))
        college = Evaluation()
        college.setUp()
        college.fresh("LOCAL_LLM")
        for file, (audience, text) in exam.DOCUMENTS.items():
            college.call("POST", f"/api/v1/knowledge/{COLLEGE}", college.admin, {"file_name": file, "file_base64": base64.b64encode(text.encode()).decode(), "audience": audience})
        for looks in (0, 6, 10, 16):
            found, asked, seconds, missed = 0, 0, 0.0, []
            for case in exam.CASES:
                wanted = [h for h in case.has if case.language == "en" or h.startswith("TIME ") or re.search(r"\\d|\d", h)]
                if case.kind not in (exam.FACT, exam.ELSE, exam.ORDER, exam.TWO) or not wanted or case.before:
                    continue
                began = time.monotonic()
                documents.LOOK_CLOSER = looks
                there = " ".join(p.text for p in knowledge.search(COLLEGE, "INSTRUCTOR", case.ask))
                seconds += time.monotonic() - began
                right = all(exam.there(h, there) for h in wanted)
                asked, found = asked + 1, found + right
                missed += [] if right else [case.ask]
            print(f"{name or 'first exam'}, {looks} passages looked at closely: {found} of {asked}, {seconds / max(1, asked):.2f} s each")
            for ask in missed:
                print(f"    {ask}")
        college.tearDown()


if __name__ == "__main__":
    main()

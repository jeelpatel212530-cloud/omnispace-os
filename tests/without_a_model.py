#!/usr/bin/env python3
"""
What the app answers from a question set when its language model is switched off: only rules, in a few seconds. Shows what went wrong, and how many are right.

    python -m tests.without_a_model tests/assistant_exam_rooms.py [Rooms]
"""

from __future__ import annotations

import contextlib
import io
import json
import logging
import os
import sys
import tempfile
from pathlib import Path
from typing import Any


def main() -> None:
    os.environ.update(LOCAL_LLM_URL="http://127.0.0.1:9/v1", LOCAL_LLM_MODEL="switched off", LOCAL_EMBED_MODEL="")
    import tests.conftest  # noqa: F401  its settings have to be there before the app is loaded
    from backend.local_llm import LocalModel, LocalModelError
    from tests import assistant_exam as exam
    logging.disable(logging.CRITICAL)

    def nothing(*_: Any, **__: Any) -> Any:
        raise LocalModelError("switched off")

    LocalModel.chat = LocalModel.embed = nothing  # type: ignore[method-assign]
    exam.take(Path(sys.argv[1]))
    if len(sys.argv) > 2:
        exam.CASES[:] = [c for c in exam.CASES if sys.argv[2] in c.kind]
        exam.WISHES[:] = []
    with tempfile.TemporaryDirectory() as folder:
        found = Path(folder) / "answers.json"
        with contextlib.redirect_stdout(io.StringIO()):
            exam.run(found, "open", "1/1", "")
        answers = json.loads(found.read_text(encoding="utf-8"))["answers"]
    for a in answers:
        if a["wrong"]:
            print("WRONG", a["ask"], "=>", a["text"][:250].replace("\n", " "), a["wrong"])
    print(sum(not a["wrong"] for a in answers), "of", len(answers))


if __name__ == "__main__":
    main()

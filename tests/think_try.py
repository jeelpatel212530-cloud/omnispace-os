"""
A measurement, not a test: does a model that may think first work out more of the open sums than the same model answering at once?
No part of the app is in it, only the document, two others and the question. Usage: python -m tests.think_try 1/6
"""

import json
import os
import re
import sys
import urllib.request
from time import monotonic

from tests import assistant_exam_eighteen, assistant_exam_sums, assistant_exam_sums_three, assistant_exam_sums_two
from tests.assistant_exam import FACT, wrong_in

SYSTEM = """You answer the questions of people at a college from its documents. Today is Friday, 1 January 2027, 14:00.
Use only the documents. Work out sums, dates and times yourself and check them. Answer in one or two short sentences, with the result first. If the documents do not say it, say that you do not know."""


def ask(question: str, documents: str, think: bool) -> dict:
    body = {"model": os.environ["LOCAL_LLM_MODEL"], "think": think, "stream": False, "options": {"temperature": 0, "num_predict": 2500, "num_ctx": 8192},
            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": f"{documents}\n\nQuestion: {question}"}]}
    request = urllib.request.Request("http://127.0.0.1:11434/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
    begun = monotonic()
    try:
        with urllib.request.urlopen(request, timeout=1500) as reply:
            said = json.load(reply)
    except OSError as exc:
        return {"text": f"PROBLEM {exc} {getattr(exc, 'read', lambda: b'')()[:200]!r}", "tokens": 0, "seconds": monotonic() - begun}
    return {"text": said["message"]["content"].strip(), "tokens": said.get("eval_count", 0), "seconds": monotonic() - begun}


def main() -> None:
    k, n = map(int, sys.argv[1].split("/"))
    began, right, both = monotonic(), {True: 0, False: 0}, 0
    todo = []
    for exam in (assistant_exam_sums, assistant_exam_sums_two, assistant_exam_sums_three, assistant_exam_eighteen):
        texts = [f"[{name}]\n{text}" for name, (who, text) in exam.DOCUMENTS.items() if who == "EVERYBODY"]
        for case in exam.CASES:
            if case.kind == FACT and case.language == "en" and not case.before:
                words = {w[:5] for w in re.findall(r"[a-z]{4,}", case.ask.lower())}
                todo.append((exam.__name__.split("exam_")[1], case, sorted(texts, key=lambda t: -len(words & {w[:5] for w in re.findall(r"[a-z]{4,}", t.lower())}))[:4]))
    for where, case, documents in todo[k - 1::n]:
        if monotonic() - began > 74 * 60:
            break
        line = {}
        for think in (False, True):
            said = ask(case.ask, "\n\n".join(documents), think)
            wrong = wrong_in(case, said["text"], "")
            right[think] += not wrong
            line[think] = f"{'ok ' if not wrong else 'NOT'} {said['tokens']} tokens {said['seconds']:.0f} s: {said['text'][:220]!r}{' ' + str(wrong)[:120] if wrong else ''}"
        both += 1
        print(f"TRY {where} | {case.ask}\n   at once {line[False]}\n   thought {line[True]}", flush=True)
    print(f"RESULT {k}/{n}: of {both} questions {right[False]} right at once, {right[True]} after thinking", flush=True)


if __name__ == "__main__":
    main()

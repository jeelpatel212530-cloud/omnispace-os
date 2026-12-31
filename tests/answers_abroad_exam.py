#!/usr/bin/env python3
"""
How often the language model puts a finished English answer into another language so that the app takes it: every number, time, day and code kept, and
nothing left in English. Whether the words are good has to be read. No answer of an exam is among them. Needs LOCAL_LLM_URL and LOCAL_LLM_MODEL.

    python -m tests.answers_abroad_exam
"""

from __future__ import annotations

import collections
from typing import Dict, List

QUESTIONS = {"hi": "यह कैसे होता है?", "hinglish": "yeh kaise hota hai bhai, kitna lagega?", "gu": "આ કેવી રીતે થાય છે?", "mr": "हे कसे होते आणि किती आहे?", "ta": "இது எப்படி நடக்கிறது?", "bn": "এটা কীভাবে হয়?",
             "es": "¿Cómo funciona esto y cuánto cuesta?", "fr": "Comment est-ce que ça marche et combien ça coûte ?", "de": "Wie funktioniert das und was kostet es?"}
ANSWERS = """The locker costs 180 rupees a term, and the key is handed out at the front office.
No, singing lessons are not offered. However, the choir meets on Tuesdays and Saturdays from 14:00 to 18:30.
B204 is in Garden House, Floor 2. It has 46 seats and a projector.
Yes, you may keep the camera for 5 days.
You have to hand in the form by 14 March, otherwise it costs 50 rupees more.
There is no lesson on Wednesday. The next one is on Friday, 8 January, from 09:15 to 10:45.
2 rooms are free tomorrow from 11:00 to 13:00: B204 (46 seats) and B210 (80 seats).
No. At most 12 people may be in the workshop at the same time.
The sauna is open on clear Fridays from 20:30 to 23:15.
B204 is taken on Thursday from 10:00 to 12:00: Statistics.
Your mentor changes only if you write to the student office before 28 August.
From Sauna.txt: “Towels are lent for 20 rupees.”""".split("\n")


def main() -> None:
    from backend.assistant_model import in_their_language
    from backend.local_llm import LocalModel
    from backend.other_languages import language_of
    model = LocalModel.from_env()
    chat, tries = model.chat, []  # type: ignore[var-annotated]

    def seen(*a, **k):  # type: ignore[no-untyped-def]
        said = chat(*a, **k)
        tries.append(said["content"])
        return said

    model.chat = seen  # type: ignore[method-assign]
    good: Dict[str, List[int]] = collections.defaultdict(lambda: [0, 0, 0])
    for language, question in QUESTIONS.items():
        assert language_of(question) == language, (language, language_of(question))
        for answer in ANSWERS:
            tries.clear()
            said = in_their_language(model, answer, question)
            for n, true in enumerate((True, bool(said), bool(said) and len(tries) == 1)):
                good[language][n] += true
            print(f"{'good ' if said and len(tries) == 1 else 'again' if said else 'NONE '} {language}: {answer} -> " + " || ".join(tries), flush=True)
    for language, (asked, taken, at_once) in good.items():
        print(f"{language}: {taken} of {asked} taken, {at_once} at the first try")


if __name__ == "__main__":
    main()

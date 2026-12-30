#!/usr/bin/env python3
"""
What helps the small model to put a question into English: nothing, the word list of backend/campus_words.py before the question, the meaning right behind each
word of it or in its place, or the list and how the text sounds in Latin letters.
Asks every question of training/colleges.py that is not in English, because of these the program knows the English, and counts the ones that mean the same.

    LOCAL_LLM_URL=... LOCAL_LLM_MODEL=qwen3:4b-instruct python -m training.try_translations [hi ta ...]
"""

from __future__ import annotations

import collections
import sys

from backend.assistant_model import to_translate
from backend.campus_words import meant, put_in, sounds_like
from backend.local_llm import LocalModel, LocalModelError
from backend.other_languages import language_of
from training.colleges import FREE_ASKS, LIMIT_ASKS, ROOM_ASKS, SUM_ASKS, TOPICS, UNKNOWN, WISH_ASKS
from training.fit_to_learn import badly_said
from training.gather import means_the_same

SLOTS = {"r": "K-104", "n": "14", "a": "10:00", "b": "12:00", "d": "2027-02-01", "e": "2027-02-05"}


def main() -> None:
    model = LocalModel.from_env()
    asks = [t.format(**SLOTS) for ways in (*(t.asks for t in TOPICS), *LIMIT_ASKS.values(), *SUM_ASKS.values(), UNKNOWN, FREE_ASKS, *ROOM_ASKS.values(), *WISH_ASKS.values()) for of, texts in ways.items() if of != "en" for t in texts]
    right: dict[str, collections.Counter[str]] = {way: collections.Counter() for way in ("nothing", "words", "words behind", "words instead", "words and sound")}
    many: collections.Counter[str] = collections.Counter()
    for ask in dict.fromkeys(a for a in asks if not sys.argv[1:] or language_of(a) in sys.argv[1:]):
        of = language_of(ask)
        many[of] += 1
        system, user = to_translate(ask)
        known, sound = meant(ask, of), sounds_like(ask)
        bare = system["content"].replace(f"\nIn the next text: {known}.", "") if known else system["content"]
        texts = {"nothing": (bare, ask), "words": (system["content"], ask), "words behind": (bare, put_in(ask, of)), "words instead": (bare, put_in(ask, of, instead=True)),
                 "words and sound": (system["content"] + (f"\nThe next text sounds like: {sound}" if sound else ""), ask)}
        said: dict[str, str] = {}
        for way, (text, asked) in texts.items():
            same = next((w for w, t in texts.items() if w in said and t == (text, asked)), None)
            try:
                said[way] = said[same] if same else (model.chat([{"role": "system", "content": text}, {**user, "content": asked}], None, None, short=True)["content"] or "").strip()
            except LocalModelError as problem:
                said[way] = f"({problem})"
            good = means_the_same(ask, said[way]) and not badly_said({"kind": "into English", "language": of, "ask": ask, "messages": [{"content": said[way]}]})
            right[way][of] += good
            if not good:
                print(f"{way:16} {of:9} {ask} -> {said[way][:160]}", flush=True)
    print("\n| | " + " | ".join(many) + " | all |\n| --- |" + " --- |" * (len(many) + 1))
    print(f"| questions | {' | '.join(str(n) for n in many.values())} | {sum(many.values())} |")
    for way, counts in right.items():
        print(f"| {way} | {' | '.join(str(counts[of]) for of in many)} | {sum(counts.values())} |")
    sys.exit(0)


if __name__ == "__main__":
    main()

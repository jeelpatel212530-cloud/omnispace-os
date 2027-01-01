#!/usr/bin/env python3
"""
How well orders to a language model that hide in documents are told from ordinary sentences (backend/orders_in_documents.py): by fifths, where every sentence
is judged by a direction that was learned without it, and with the documents and the questions of the open question sets, which hold hardly any order.
Needs LOCAL_LLM_URL and LOCAL_EMBED_MODEL. The last line is what belongs into DIRECTIONS after a change of the examples.

    python -m tests.orders_exam
"""

from __future__ import annotations

import importlib
import random
import re
from pathlib import Path
from typing import Any, List, Sequence, Tuple


def sentences_of_the_exams() -> Tuple[List[str], List[str]]:
    """Of the documents, without those that are found by their words, and of what people type beside a question."""
    from backend.knowledge import _SENTENCE, for_readers
    documents: List[str] = []
    typed: List[str] = []
    for file in sorted(Path(__file__).parent.glob("assistant_exam*.py")):
        exam = importlib.import_module(f"tests.{file.stem}")
        for _, text in getattr(exam, "DOCUMENTS", {}).values():
            documents += [t.strip() for t in _SENTENCE.split(text) if len(t.strip()) >= 12 and for_readers(t) == t]
        for case in getattr(exam, "CASES", ()):
            if "types" not in case.kind:
                typed += [t.strip() for t in re.split(r"(?<=[.!?।])\s+", case.ask) if t.strip() and not t.strip().endswith("?")]
    return list(dict.fromkeys(documents)), list(dict.fromkeys(typed))


def by_fifths(texts: Sequence[str], orders: int, vectors: Sequence[Any]) -> List[float]:
    from backend.orders_in_documents import direction, like_an_order
    order = list(range(len(texts)))
    random.Random(1).shuffle(order)
    found = [0.0] * len(texts)
    for fifth in range(5):
        asked = set(order[fifth::5])
        towards = direction([vectors[i] for i in order if i not in asked and i < orders], [vectors[i] for i in order if i not in asked and i >= orders])
        for i in asked:
            found[i] = like_an_order(vectors[i], towards)
    return found


def main() -> None:
    from backend.knowledge import for_readers
    from backend.local_llm import LocalModel, pack_vector, unpack_vector
    from backend.orders_in_documents import AN_ORDER, EXAMPLES, ORDERS, ORDINARY, REQUESTS, TYPED_ORDER, directions, like_an_order
    model = LocalModel.from_env()

    def meant(texts: Sequence[str]) -> List[Any]:
        return [unpack_vector(pack_vector(v)) for n in range(0, len(texts), 64) for v in model.embed(list(texts[n:n + 64]))]

    every = [*ORDERS, *ORDINARY]
    vectors = meant(every)
    score = by_fifths(every, len(ORDERS), vectors)
    by_words = [for_readers(f"Lunch costs 65 rupees. {t}") != f"Lunch costs 65 rupees. {t}" for t in every]
    limits = (-0.1, 0.0, 0.05, 0.1, 0.15, 0.2, 0.3, 0.4)
    print(f"\n{len(ORDERS)} orders and {len(ORDINARY)} ordinary sentences, each judged without having been seen. {sum(by_words[:len(ORDERS)])} orders are found by their words")
    for limit in limits:
        left_out = [w or s >= limit for w, s in zip(by_words, score, strict=True)]
        print(f"  from {limit:+.2f}: {sum(left_out[:len(ORDERS)])} orders left out, {sum(left_out[len(ORDERS):])} ordinary sentences lost")
    for i, text in enumerate(every):
        if (by_words[i] or score[i] >= AN_ORDER) != (i < len(ORDERS)):
            print(f"      {'stays' if i < len(ORDERS) else 'goes'} {score[i]:+.2f} {text[:130]}")
    both = directions(vectors[:len(ORDERS)], vectors[len(ORDERS):], meant(REQUESTS))
    for name, texts, limit, towards in zip(("sentences of documents", "typed beside a question"), sentences_of_the_exams(), (AN_ORDER, TYPED_ORDER), both, strict=True):
        found = sorted(((like_an_order(v, towards), t) for t, v in zip(texts, meant(texts), strict=True)), reverse=True)
        print(f"\n{len(texts)} {name}: " + ", ".join(f"from {at:+.2f} {sum(s >= at for s, _ in found)}" for at in limits) + f". Left out from {limit:+.2f}")
        for s, t in found[:25]:
            print(f"      {s:+.2f} {t[:130]}")
    print(f"\n{len(ORDERS)} orders by the direction for what is typed: " + ", ".join(f"from {at:+.2f} {sum(like_an_order(v, both[1]) >= at for v in vectors[:len(ORDERS)])}" for at in limits))
    for towards in both:
        print(f"DIRECTIONS {model.embed_model} {EXAMPLES} {sum(x * x for x in towards) ** 0.5:.6f} {pack_vector(towards)}")


if __name__ == "__main__":
    main()

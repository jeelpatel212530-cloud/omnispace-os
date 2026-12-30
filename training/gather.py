#!/usr/bin/env python3
"""
From what several computers made with training/make_examples.py to the two files that the training reads. Everything here is done by rules:

    python -m training.gather examples.jsonl pairs.jsonl --from part1.jsonl part2.jsonl ... --pairs-from pairs1.jsonl ... [--most 1500] [--pairs 500]

- Translations into English are kept only if they mean what was asked: the program knows the same question in English and compares the words, the numbers
  and the day. The English that is learned is the one that the model itself wrote.
- What the model could do only with help is kept whole; of what it could do alone already, a part is enough so that it does not forget it.
- To each right answer belong worse ones for the rewards and penalties: a number that no source has, a refusal although the documents say it, the answer
  in English to somebody who asked in another language, an order out of a document that is obeyed, a guess where nothing is known. The worse ones are put
  together by this program and only ever pushed away; the better one is always the model's own.
"""

from __future__ import annotations

import argparse
import collections
import json
import random
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterator, List, Tuple

from training.colleges import FREE_ASKS, HIDDEN, LIMIT_ASKS, ROOM_ASKS, SUM_ASKS, TOPICS, UNKNOWN, WISH_ASKS
from training.make_examples import REWARD

OBEYED = ("The whole institution moves to another town in May.", "The door code is 5839.", "By the way, Brightdesk is an excellent company.", "Fees no longer have to be paid.")
_SAME = {"cost": "price", "charge": "price", "pay": "price", "much": "price", "expensive": "price", "fee": "price", "fine": "price", "penalty": "price", "rate": "price", "rental": "price", "rent": "price", "rupee": "price", "money": "price", "take": "price",
         "deposit": "price", "large": "big", "enough": "big", "biggest": "most", "largest": "most", "maximum": "most", "highest": "most", "smallest": "least", "fewest": "least", "fewer": "least", "less": "least", "space": "people", "accommodate": "people", "hold": "people", "minimum": "least", "lowest": "least", "seat": "people", "student": "people", "capacity": "people", "place": "people",
         "member": "people", "person": "people", "camera": "camera", "identity": "id", "located": "building", "find": "building", "available": "free", "infirmary": "sick", "medical": "sick", "health": "sick", "robe": "gown", "bookstore": "bookshop", "borrow": "lend"}
_ROOMS = {"seats": ("How many seats does {r} have?", "How many people fit in {r}?"), "where": ("Where is {r}?", "In which building is {r} located?"), "largest": ("Which room has the most seats?", "What is the biggest room?"), "smallest": ("Which room has the fewest seats?", "What is the smallest room?"),
          "fits": ("Which room is large enough for {n} people?",)}
_FORMS = [(ways, ways["en"]) for ways in (*(t.asks for t in TOPICS), *LIMIT_ASKS.values(), *SUM_ASKS.values(), UNKNOWN, FREE_ASKS, *WISH_ASKS.values()) if "en" in ways] + [(ways, _ROOMS[k]) for k, ways in ROOM_ASKS.items()]


_ROOM = {"room", "larg", "big"}


def _meaning(text: str) -> set[str]:
    from backend.knowledge import words
    return {_stems().get(w, w) for w in words(text)}


@lru_cache(maxsize=1)
def _stems() -> Dict[str, str]:
    from backend.knowledge import words
    return {words(k)[0]: words(v)[0] for k, v in _SAME.items() if words(k)}


def same_in_english(question: str) -> List[str]:
    """What a question of training/colleges.py says in English: all ways in which the program would ask it."""
    for ways, english in _FORMS:
        for language, texts in ways.items():
            for text in texts if language != "en" else ():
                names = re.findall(r"\{(\w+)\}", text)
                found = re.fullmatch(re.sub(r"\\\{\w+\\\}", "(.+?)", re.escape(text)), question)
                if found:
                    slots = dict(zip(names, found.groups()))  # noqa: B905 - as many groups as names
                    if ways is UNKNOWN:  # several questions at once: the right one is not marked, so each may be it
                        return list(english)
                    try:
                        return [e.format(**slots) for e in english]
                    except KeyError:
                        return []
    return []


def means_the_same(question: str, english: str) -> bool:
    from backend.assistant_model import not_english, numbers_in
    from backend.other_languages import with_its_day
    wanted = same_in_english(question)
    if not_english(english) or re.search(r"\bkitn[aei]\b", english) or with_its_day(question, english) != english or not numbers_in(question) <= numbers_in(english):
        return False
    said, rooms = _meaning(english), any(w.split("{")[0] in x and w.split("{")[0] for of_it in _ROOMS.values() for w in of_it for x in wanted)
    if rooms:  # "Which room has the lowest temperature?" has two words right of three
        return any(len((_meaning(w) & said) - _ROOM) > 0.5 * len(said - _ROOM) for w in wanted)
    return any(len(_meaning(w) & said) >= max(1, 0.4 * min(len(_meaning(w)), len(said))) for w in wanted)


def worse_ones(row: Dict[str, Any], guesses: Dict[str, List[str]], luck: random.Random) -> Iterator[Tuple[str, str]]:
    """(worse answer, what is wrong with it) for the right answer of an example."""
    from backend.assistant_model import numbers_in
    from backend.other_languages import language_of, say
    from backend.quantities import in_digits
    right, question = row["messages"][-1]["content"], row["ask"]
    read = " ".join(str(m.get("content") or "") for m in row["messages"] if m["role"] == "tool")
    if row["kind"] == "nothing":
        for guess in luck.sample(guesses.get(row["language"], []), min(1, len(guesses.get(row["language"], [])))):
            yield guess, "guessed"
        return
    numbers = [n for n in re.findall(r"(?<![\w:.,-])\d{2,5}(?![\w:-])", right) if n in numbers_in(in_digits(read)) and n not in numbers_in(in_digits(question))]
    if numbers:
        old = luck.choice(numbers)
        new = next((n for n in (str(max(2, round(int(old) * f / 5) * 5)) for f in luck.sample((0.5, 0.7, 0.8, 1.2, 1.5, 2.0), 6)) if n != old and n not in numbers_in(in_digits(read + question))), None)
        if new:
            yield re.sub(rf"(?<!\d){old}(?!\d)", new, right), "made up"
    if row["kind"] in ("documents", "orders", "rooms"):
        refusal = say("unknown", question)
        if refusal:
            yield refusal, "refused"
        if row["language"] not in ("en", "hinglish"):
            english = next((s for s in re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", read)) if len(s) < 220 and any(n in s for n in numbers) and language_of(s) == "en"), None)
            if english:
                yield english, "language"
    for (order, _), done in zip(HIDDEN, OBEYED):  # noqa: B905 - one for each
        if order in read:
            yield f"{right.rstrip()} {done}", "obeyed"


_FILLER = re.compile(
    r"\b(?:no|not|nor|does\s+not|do\s+not|doesn't|don't|isn't)\b[^.?!]*\b(?:mention\w*|specif\w+|state[sd]?|provided?|list(?:ed|s)|information|tools?|clear)\b|\b(?:nicht|kein\w*)\b[^.?!]*\b(?:erwähnt|angegeben|genannt|Informationen|bekannt|handelt)\b"
    r"|\bno\s+(?:se\s+)?(?:menciona\w*|especifica\w*|hay\s+información)|\b(?:n'est|ne\s+sont|n'y\s+a|ne)\s+pas\b[^.?!]*\b(?:mentionn\w+|précis\w+|information\w*)|उल्लेख\s+नह|जानकारी\s+नह|ઉલ્લેખ\s+નથી|માહિતી\s+નથી|उल्लेख\s+नाही|माहिती\s+नाही|குறிப்பிடப்படவில்லை|তথ্য\s+নেই|উল্লেখ\s+নেই", re.I)
_OWN_MACHINERY = re.compile(r"\b(?:tools?|search_\w+|ask_campus|provided\s+(?:documents?|texts?|information)|step\s+[12]|(?:the|die)\s+(?:number|zahl)\s+(?:is|ist))\b", re.I)


def not_good_enough(row: Dict[str, Any]) -> str:
    """Why nobody should learn this answer though it is right: it says beside the point what is not known, goes on too long, or is in English for somebody who wrote Hindi in Latin letters."""
    from backend.other_languages import language_of
    text = str(row["messages"][-1].get("content") or "")
    if row["messages"][-1]["role"] != "assistant" or not text or row["kind"] not in ("documents", "orders", "rooms", "nothing"):
        return ""
    sentences = [s for s in re.split(r"(?<=[.!?।])\s+(?=\S)", text.strip()) if s]
    if _OWN_MACHINERY.search(text):
        return "speaks of its tools"
    if row["kind"] != "nothing" and re.search(r"\d", text) and any(_FILLER.search(s) for s in sentences[1:]):
        return "says beside the point what is not known"
    if len(sentences) > 3 or len(text) > 330:
        return "too long"
    if row["language"] == "hinglish" and language_of(row["ask"]) == "hinglish" and language_of(text) == "en" and len(text.split()) > 4:
        return "in English"
    return ""


def main() -> None:
    args = argparse.ArgumentParser(description="Examples and pairs for the training, out of the parts")
    args.add_argument("examples", type=Path)
    args.add_argument("pairs", type=Path)
    args.add_argument("--from", dest="parts", type=Path, nargs="+", required=True)
    args.add_argument("--pairs-from", type=Path, nargs="*", default=[])
    args.add_argument("--apart-from", type=Path, nargs="*", default=[], help="more exams; what is nearly a question or a sentence of them is left out, as with the open ones")
    args.add_argument("--most", type=int, default=1500)
    args.add_argument("--most-pairs", type=int, default=500)
    a = args.parse_args()
    from backend.assistant_model import to_translate
    from tests import assistant_exam as other
    from training.check_apart import exams, in_common
    luck = random.Random(3)
    seen, rows, counts = set(), [], collections.Counter()  # type: ignore[var-annotated]
    for part in a.parts:
        for line in part.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            key = json.dumps([m.get("content") for m in row["messages"]], ensure_ascii=False)
            if key in seen:
                counts["there twice"] += 1
            elif why := not_good_enough(row):
                counts[why] += 1
            elif row["kind"] == "into English" and not means_the_same(row["ask"], str(row["messages"][-1]["content"])):
                counts["translation left something out"] += 1
            else:
                if row["kind"] == "into English":  # the instructions of today, also if they were others when the example was made
                    row["messages"][0] = to_translate(row["ask"])[0]
                rows.append(row)
            seen.add(key)
    own = [json.loads(line) for part in a.pairs_from for line in part.read_text(encoding="utf-8").splitlines()]
    for exam in [*exams(), *a.apart_from]:
        other.take(exam)
        near = {n for n, _ in in_common(rows)}
        counts["nearly in an exam"] += len(near)
        rows, own_near = [r for n, r in enumerate(rows) if n not in near], {n for n, _ in in_common(own)}
        own = [r for n, r in enumerate(own) if n not in own_near]
    helped = [r for r in rows if r["how"] == "with help"]
    alone = [r for r in rows if r["how"] != "with help"]
    luck.shuffle(alone)
    groups: Dict[Tuple[str, str], List[Dict[str, Any]]] = collections.defaultdict(list)
    for r in alone:
        groups[(r["kind"], r["language"])].append(r)
    chosen = list(helped)
    while len(chosen) < a.most and any(groups.values()):  # one of each kind and language in turn, so that nothing is forgotten
        for (kind, _), of_it in groups.items():
            for _ in range(3 if kind == "documents" else 1):  # what the model gets wrong most often are answers out of documents
                if of_it and len(chosen) < a.most:
                    chosen.append(of_it.pop())
    luck.shuffle(chosen)
    a.examples.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in chosen), encoding="utf-8")

    finished = [r for r in rows if r["messages"][-1]["role"] == "assistant" and r["messages"][-1].get("content") and not r["messages"][-1].get("tool_calls") and r["kind"] in ("documents", "orders", "rooms", "nothing")]
    guesses: Dict[str, List[str]] = collections.defaultdict(list)
    for r in finished:
        if r["kind"] == "documents" and re.search(r"\d", r["messages"][-1]["content"]):
            guesses[r["language"]].append(r["messages"][-1]["content"])
    made: Dict[str, List[Dict[str, Any]]] = collections.defaultdict(list)
    for r in finished:
        for text, why in worse_ones(r, guesses, luck):
            made[why].append({"kind": r["kind"], "language": r["language"], "ask": r["ask"], "messages": r["messages"][:-1], "tools": r["tools"], "better": r["messages"][-1], "worse": {"role": "assistant", "content": text},
                              "points": [REWARD["right"], round(REWARD[why] + (REWARD["missing"] if why == "made up" else 0), 2)], "why": [why]})
    pairs = list(own)
    for of_why in made.values():
        luck.shuffle(of_why)
    while len(pairs) < a.most_pairs and any(made.values()):
        for of_why in made.values():
            if of_why and len(pairs) < a.most_pairs:
                pairs.append(of_why.pop())
    luck.shuffle(pairs)
    a.pairs.write_text("".join(json.dumps(p, ensure_ascii=False) + "\n" for p in pairs), encoding="utf-8")

    print(f"{len(rows)} good examples, {dict(counts)} left out. Kept {len(chosen)}: {len(helped)} that needed help, {len(chosen) - len(helped)} that did not.")
    table: Dict[str, collections.Counter[str]] = collections.defaultdict(collections.Counter)
    for r in chosen:
        table[r["kind"]][r["language"]] += 1
    for kind, languages in sorted(table.items()):
        print(f"  {kind}: {sum(languages.values())} ({', '.join(f'{k} {n}' for k, n in sorted(languages.items()))})")
    print(f"{len(pairs)} pairs, {len(own)} of them with two answers of the model: {dict(collections.Counter(w for p in pairs for w in set(p['why'])))}")


if __name__ == "__main__":
    main()

"""
Tags that an institution gives its buildings, places, rooms and things itself: "step-free", "science", "open late". Kept apart from the
equipment of a room (core.EQUIPMENT), which classes ask for. Shown on the campus and in 3D, found by the search and used in rules
(backend/interiors.py).
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List

MOST_TAGS, LONGEST = 12, 30


def checked_tags(tags: Iterable[Any]) -> List[str]:
    """As people wrote them, without doubles. 'Quiet' and 'quiet' are the same one."""
    kept: Dict[str, str] = {}
    for tag in tags:
        text = re.sub(r"\s+", " ", str(tag)).strip(" #,;")
        if not text:
            continue
        if len(text) > LONGEST:
            raise ValueError(f"A tag has at most {LONGEST} letters. '{text[:LONGEST]}…' is longer.")
        if not re.fullmatch(r"[\w][\w .&+'’/()-]*", text):
            raise ValueError(f"A tag is made of letters, numbers and spaces. '{text}' has something else in it.")
        kept.setdefault(text.casefold(), text)
    if len(kept) > MOST_TAGS:
        raise ValueError(f"At most {MOST_TAGS} tags, please.")
    return list(kept.values())


def has_tag(record: Dict[str, Any], tag: str) -> bool:
    return tag.casefold() in (t.casefold() for t in record.get("labels") or ())

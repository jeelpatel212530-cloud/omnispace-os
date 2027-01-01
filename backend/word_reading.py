"""
The words in a picture with their places, read by a small program for letters (RapidOCR with the models of PaddleOCR, 31 MB, on the processor, nothing leaves the computer).

It needs seconds where a language model that sees pictures needs minutes, and it says where each word stands. It does not understand what it reads: that is done in
backend/plan_reading.py. Where it is not installed there are no words, and the names of the rooms are read by a language model or typed by a person, as before.
"""

from __future__ import annotations

import functools
import logging
from typing import Any, List, NamedTuple, Optional

import numpy as np

from backend import pictures
from backend.plan_files import CORES

Grey = np.ndarray
SIDE, OVER = 2000, 250  # pixels of each part that the program looks at in one piece, and how far they overlap
WHOLE = 2400  # up to this size there is one part: two that are nearly the same cost twice the time
LARGE = 3200  # pixels of the longer side: a smaller picture is enlarged to that, but at most twice
SURE = 0.6  # below that it is mostly furniture


class Seen(NamedTuple):
    text: str
    x: float  # the middle
    y: float
    w: float
    h: float
    sure: float


@functools.cache
def _reader() -> Optional[Any]:
    try:
        from rapidocr import RapidOCR
    except ImportError:
        return None
    logging.getLogger("RapidOCR").setLevel(logging.ERROR)
    return RapidOCR(params={"Global.log_level": "error", "Global.max_side_len": WHOLE, "EngineConfig.onnxruntime.intra_op_num_threads": CORES})


def can_read() -> bool:
    return _reader() is not None


def words(picture: Grey, sure: float = SURE) -> List[Seen]:
    """A small picture is enlarged first, and looked at in parts that overlap: letters of ten pixels are hard to tell apart."""
    reader = _reader()
    if reader is None:
        return []
    zoom = min(2.0, max(1.0, LARGE / max(picture.shape)))
    large = picture if zoom < 1.05 else pictures.resized(picture, round(picture.shape[1] * zoom), round(picture.shape[0] * zoom))
    zoom = large.shape[0] / picture.shape[0]
    large = large.copy()
    found: List[Seen] = []
    deep, wide = (size if size <= WHOLE else SIDE for size in large.shape[:2])
    for top in _starts(large.shape[0]):
        for left in _starts(large.shape[1]):
            part = large[top:top + deep, left:left + wide]
            said = reader(np.repeat(part[:, :, None], 3, axis=2))
            for box, text, how in zip([] if said.boxes is None else said.boxes, said.txts or (), said.scores or (), strict=True):
                if how >= sure and text.strip():
                    (x0, y0), (x1, y1) = box.min(0), box.max(0)
                    # A word that touches the edge of this part goes on in the next one, which sees all of it.
                    if (x0 > 3 or not left) and (y0 > 3 or not top) and (x1 < part.shape[1] - 3 or left + wide >= large.shape[1]) and (y1 < part.shape[0] - 3 or top + deep >= large.shape[0]):
                        found.append(Seen(text.strip(), float(left + (x0 + x1) / 2) / zoom, float(top + (y0 + y1) / 2) / zoom, float(x1 - x0) / zoom, float(y1 - y0) / zoom, float(how)))
                        if how > 0.9:  # the next part sees this place too, and need not read it again: that is most of the work
                            large[round(top + y0):round(top + y1) + 1, round(left + x0):round(left + x1) + 1] = 255
    return once(found)


def once(found: List[Seen]) -> List[Seen]:
    """What was seen twice, by two parts or in two looks, as it was read best."""
    kept: List[Seen] = []
    for one in sorted(found, key=lambda s: -s.sure * len(s.text)):
        if not any(_same_place(one, other) for other in kept):
            kept.append(one)
    return sorted(kept, key=lambda s: (s.y, s.x))


def _starts(size: int) -> List[int]:
    """Where the parts begin: as few as possible, each at least OVER into the next."""
    count = 1 if size <= WHOLE else 1 + -(-(size - SIDE) // (SIDE - OVER))
    return [round(k * (size - SIDE) / (count - 1)) for k in range(count)] if count > 1 else [0]


def _same_place(a: Seen, b: Seen) -> bool:
    wide = min(a.x + a.w / 2, b.x + b.w / 2) - max(a.x - a.w / 2, b.x - b.w / 2)
    high = min(a.y + a.h / 2, b.y + b.h / 2) - max(a.y - a.h / 2, b.y - b.h / 2)
    return wide > 0 and high > 0 and wide * high > 0.4 * min(a.w * a.h, b.w * b.h)

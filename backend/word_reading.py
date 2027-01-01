"""
The words in a picture with their places, read by a small program for letters (RapidOCR with the models of PaddleOCR, 31 MB, on the processor, nothing leaves the computer).

It needs seconds where a language model that sees pictures needs minutes, and it says where each word stands. It does not understand what it reads: that is done in
backend/plan_reading.py. Where it is not installed there are no words, and the names of the rooms are read by a language model or typed by a person, as before.
"""

from __future__ import annotations

import functools
import logging
from typing import Any, List, NamedTuple, Optional, Tuple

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
        from rapidocr.main import RapidOCRError
    except ImportError:
        return None
    _wait_quietly()

    class Reader(RapidOCR):  # type: ignore[misc]
        """Finding the words is quick, reading them takes the time: what the part before has read is found again, and not read again."""
        known: List[Tuple[float, float, float, float]] = []

        def detect_and_crop(self, img: np.ndarray, op_record: Any) -> Any:
            crops, found = super().detect_and_crop(img, op_record)
            fresh = [n for n, box in enumerate(found.boxes) if not any(_covers(k, box) for k in self.known)]
            if len(fresh) < len(crops):
                if not fresh:
                    raise RapidOCRError("All of it is read already.")
                crops, found.boxes, found.scores = [crops[n] for n in fresh], found.boxes[fresh], [found.scores[n] for n in fresh]
            return crops, found

    logging.getLogger("RapidOCR").setLevel(logging.ERROR)
    return Reader(params={"Global.log_level": "error", "Global.max_side_len": WHOLE, "EngineConfig.onnxruntime.intra_op_num_threads": CORES})


def _wait_quietly() -> None:
    """Threads that wait for work turn in circles by default. On a busy computer that doubles the time. The package has no setting for it."""
    try:
        from rapidocr.inference_engine.onnxruntime.main import OrtInferSession
        usual = OrtInferSession._init_sess_opts

        def quiet(settings: Any) -> Any:
            options = usual(settings)
            options.add_session_config_entry("session.intra_op.allow_spinning", "0")
            return options

        OrtInferSession._init_sess_opts = staticmethod(quiet)
    except (ImportError, AttributeError):  # another version of the package: slower, and just as right
        logging.getLogger(__name__).info("The letter reader waits busily.")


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
    found: List[Seen] = []
    deep, wide = (size if size <= WHOLE else SIDE for size in large.shape[:2])
    for top in _starts(large.shape[0]):
        for left in _starts(large.shape[1]):
            part = large[top:top + deep, left:left + wide]
            reader.known = [((s.x - s.w / 2) * zoom - left, (s.y - s.h / 2) * zoom - top, (s.x + s.w / 2) * zoom - left, (s.y + s.h / 2) * zoom - top) for s in found if s.sure > 0.9]
            said = reader(np.repeat(part[:, :, None], 3, axis=2))
            for box, text, how in zip([] if said.boxes is None else said.boxes, said.txts or (), said.scores or (), strict=True):
                if how >= sure and text.strip():
                    (x0, y0), (x1, y1) = box.min(0), box.max(0)
                    # A word that touches the edge of this part goes on in the next one, which sees all of it.
                    if (x0 > 3 or not left) and (y0 > 3 or not top) and (x1 < part.shape[1] - 3 or left + wide >= large.shape[1]) and (y1 < part.shape[0] - 3 or top + deep >= large.shape[0]):
                        found.append(Seen(text.strip(), float(left + (x0 + x1) / 2) / zoom, float(top + (y0 + y1) / 2) / zoom, float(x1 - x0) / zoom, float(y1 - y0) / zoom, float(how)))
    return once(found)


def _covers(known: Tuple[float, float, float, float], box: np.ndarray) -> bool:
    (x0, y0), (x1, y1) = box.min(0), box.max(0)
    wide, high = min(x1, known[2]) - max(x0, known[0]), min(y1, known[3]) - max(y0, known[1])
    return bool(wide > 0 and high > 0 and wide * high > 0.7 * (x1 - x0) * (y1 - y0))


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

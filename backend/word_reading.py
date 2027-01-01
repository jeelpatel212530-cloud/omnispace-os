"""
The words in a picture with their places, read by three small nets on the processor. Nothing leaves the computer.

The nets are those of PaddleOCR (PP-OCRv6 small, and the one of version 2 for words on their head), as RapidOCR has saved them for onnxruntime: both are under the Apache
licence 2.0, see backend/models/README.md. What goes in and what comes out is worked out here, the same way as in RapidOCR, because that package needs Pillow
(docs/handover.md: why it is not used).

It needs seconds where a language model that sees pictures needs minutes, and it says where each word stands. It does not understand what it reads: that is done in
backend/plan_reading.py. Where onnxruntime or the memory is missing there are no words, and the names of the rooms are read by a language model or typed by a person, as before.
"""

from __future__ import annotations

import functools
import itertools
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, NamedTuple, Optional, Sequence, Tuple

import numpy as np

from backend import pictures
from backend.plan_files import CORES, has_room_for_nets

Grey = np.ndarray
Box = Tuple[float, float, float, float]  # left, top, right, bottom
MODELS = Path(__file__).parent / "models"
NETS = ("words_find", "words_turn", "words_read")
FIND_SIDE, LEAST_HEIGHT, LONGEST = 736, 60, 4  # pixels: what the first net wants at least, and how narrow a strip may be
TILE, AROUND = 1472, 128  # pixels that the first net looks at in one go at most, and how much of them is only there to see what is around
HIGH, TURN_WIDE, READ_WIDE = 48, 192, 320  # the size of one word for the other two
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


class _Reader:
    """Three small nets, one after the other: where there are words, which of them stand on their head, and which letters they are."""

    def __init__(self, load: Callable[[Path], Any]) -> None:
        self.find, self.turn, self.read = (load(MODELS / f"{name}.onnx") for name in NETS)
        self.letters = ["", *self.read.get_modelmeta().custom_metadata_map["character"].splitlines(), " "]  # the first: nothing new here

    def __call__(self, picture: Grey, known: Sequence[Box] = ()) -> List[Tuple[np.ndarray, str, float]]:
        """The four corners of each word, its letters, and how sure they are. Finding words is quick and reading them takes the time: what is in `known` is not read again."""
        corners = [c for c in self._places(picture) if not any(_covers(k, c) for k in known)]
        said = self._letters(self._upright([pictures.straight(picture, c) for c in corners]))
        return [(c, text, sure) for c, (text, sure) in zip(corners, said, strict=True) if text.strip()]

    def _places(self, picture: Grey) -> List[np.ndarray]:
        above = max(0, LEAST_HEIGHT - picture.shape[0], picture.shape[1] // LONGEST - picture.shape[0]) // 2 + 1  # a narrow strip gets paper above and below
        paper = np.pad(picture, ((above, above), (0, 0)), constant_values=255) if above > 1 else picture
        high, wide = paper.shape
        zoom = max(1.0, FIND_SIDE / min(high, wide))
        small = pictures.scaled(paper, max(1, round(wide * zoom / 32)) * 32, max(1, round(high * zoom / 32)) * 32)
        share = np.zeros(small.shape, np.float32)
        for y0, y1, top, low in _tiles(small.shape[0]):  # one after the other: all at once would take a gigabyte
            for x0, x1, left, right in _tiles(small.shape[1]):
                said = self._ask(self.find, _for_the_net(small[top:low, left:right])[None])[0, 0]
                share[y0:y1, x0:x1] = said[y0 - top:y1 - top, x0 - left:x1 - left]
        by = np.float32([wide / share.shape[1], high / share.shape[0]])
        down = np.float32([0, above if above > 1 else 0])
        found = [np.clip(np.round(c * by) - down, 0, (picture.shape[1] - 1, picture.shape[0] - 1)).astype(np.float32) for c in pictures.word_places(share)]
        return [c for c in found if min(np.linalg.norm(c[0] - c[1]), np.linalg.norm(c[0] - c[3])) >= 4]

    def _upright(self, lines: List[Grey]) -> List[Grey]:
        """A word that was written from top to bottom has been turned the wrong way. The middle of it is enough to see that."""
        middle = [line[:, (line.shape[1] - 4 * line.shape[0]) // 2:][:, :4 * line.shape[0]] if line.shape[1] > 4 * line.shape[0] else line for line in lines]
        said = [one for some in _by_sixes(middle) for one in self._ask(self.turn, np.stack([_line(x, TURN_WIDE) for x in some]))]
        return [line[::-1, ::-1] if how[1] > 0.9 else line for line, how in zip(lines, said, strict=True)]

    def _letters(self, lines: List[Grey]) -> List[Tuple[str, float]]:
        order = sorted(range(len(lines)), key=lambda n: lines[n].shape[1] / lines[n].shape[0])  # those of the same length together
        said: Dict[int, Tuple[str, float]] = {}
        for some in _by_sixes(order):
            wide = max(READ_WIDE, int(HIGH * max(lines[n].shape[1] / lines[n].shape[0] for n in some)))
            shares = self._ask(self.read, np.stack([_line(lines[n], wide) for n in some]))
            for n, best, sure in zip(some, shares.argmax(2), shares.max(2), strict=True):
                new = (best != 0) & np.append(True, best[1:] != best[:-1])
                said[n] = "".join(self.letters[k] for k in best[new]), float(sure[new].mean()) if new.any() else 0.0
        return [said[n] for n in range(len(lines))]

    @staticmethod
    def _ask(net: Any, given: np.ndarray) -> np.ndarray:
        return np.asarray(net.run(None, {net.get_inputs()[0].name: given})[0])


def _tiles(size: int) -> List[Tuple[int, int, int, int]]:
    """As few pieces as possible: where each starts and ends, and the same with what is around it. All are multiples of 32, as the net wants it."""
    count = 1 if size <= TILE else -(-(size - 2 * AROUND) // (TILE - 2 * AROUND))
    at = [round(size * n / count / 32) * 32 for n in range(count + 1)]
    return [(a, b, max(0, a - AROUND), min(size, b + AROUND)) for a, b in itertools.pairwise(at)]


def _by_sixes(some: List[Any]) -> Iterator[List[Any]]:
    return (some[n:n + 6] for n in range(0, len(some), 6))


def _for_the_net(grey: Grey) -> np.ndarray:
    """The nets learned from pictures in colour, from -1 to 1."""
    return np.repeat((grey.astype(np.float32) / 127.5 - 1)[None], 3, axis=0)


def _line(grey: Grey, wide: int) -> np.ndarray:
    """One word as high as the net wants it, and what is missing on the right in the grey in the middle."""
    own = min(wide, -(-HIGH * grey.shape[1] // grey.shape[0]))
    return np.pad(_for_the_net(pictures.scaled(grey, own, HIGH)), ((0, 0), (0, 0), (0, wide - own)))


@functools.cache
def _reader() -> Optional[_Reader]:
    if not has_room_for_nets() or not all((MODELS / f"{name}.onnx").is_file() for name in NETS):
        return None
    try:
        import onnxruntime
    except ImportError:
        return None
    how = onnxruntime.SessionOptions()
    how.intra_op_num_threads = CORES
    how.log_severity_level = 3
    how.enable_cpu_mem_arena = False  # words of many sizes: the memory for each is given back
    how.add_session_config_entry("session.intra_op.allow_spinning", "0")  # waiting threads leave the processor to others
    return _Reader(lambda file: onnxruntime.InferenceSession(str(file), how, providers=["CPUExecutionProvider"]))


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
            known = [((s.x - s.w / 2) * zoom - left, (s.y - s.h / 2) * zoom - top, (s.x + s.w / 2) * zoom - left, (s.y + s.h / 2) * zoom - top) for s in found if s.sure > 0.9]
            for box, text, how in reader(part, known):
                if how >= sure:
                    (x0, y0), (x1, y1) = box.min(0), box.max(0)
                    # A word that touches the edge of this part goes on in the next one, which sees all of it.
                    if (x0 > 3 or not left) and (y0 > 3 or not top) and (x1 < part.shape[1] - 3 or left + wide >= large.shape[1]) and (y1 < part.shape[0] - 3 or top + deep >= large.shape[0]):
                        found.append(Seen(text.strip(), float(left + (x0 + x1) / 2) / zoom, float(top + (y0 + y1) / 2) / zoom, float(x1 - x0) / zoom, float(y1 - y0) / zoom, float(how)))
    return once(found)


def _covers(known: Box, box: np.ndarray) -> bool:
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

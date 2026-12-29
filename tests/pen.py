"""Drawing test pictures: ink on a numpy array, grey, 0 is black. Points may lie between the pixels."""

from __future__ import annotations

from functools import lru_cache
from typing import Any, Optional, Sequence, Tuple

import cv2
import numpy as np

from backend import pictures

Grey = np.ndarray


def paper(width: int, height: int, ink: int = 255) -> Grey:
    return np.full((height, width), ink, np.uint8)


def noise(width: int, height: int, strength: float, seed: int = 7) -> Grey:
    return np.clip(np.random.default_rng(seed).normal(128, strength, (height, width)), 0, 255).astype(np.uint8)


def paste(sheet: Grey, picture: Grey, x: int, y: int) -> None:
    sheet[y:y + picture.shape[0], x:x + picture.shape[1]] = picture


def blurred(a: Grey, radius: float) -> Grey:
    return np.asarray(cv2.GaussianBlur(a, (0, 0), radius))


def mixed(a: Grey, b: Grey, much: float) -> Grey:
    return np.asarray(cv2.addWeighted(a, 1 - much, b, much, 0))


@lru_cache(None)
def _face(font: str) -> Any:
    """Kept for good: OpenCV remembers the letters it has drawn by the place of a font in the memory, and a new font at the place of an old one got its letters."""
    return cv2.FontFace(font)


class Pen:
    def __init__(self, sheet: Grey, font: str = "sans") -> None:
        """`font`: "sans", or the file of another one."""
        self.sheet, self.font = sheet, _face(font)

    def line(self, points: Sequence[float], fill: int = 0, width: int = 1) -> None:
        pictures.lines(self.sheet, list(zip(points[::2], points[1::2])), fill, width)

    def rectangle(self, box: Sequence[float], fill: Optional[int] = None, outline: Optional[int] = None, width: int = 1) -> None:
        x0, y0, x1, y1 = (round(v) for v in box)
        if x1 < x0 or y1 < y0:
            return
        if fill is not None:
            pictures.box(self.sheet, x0, y0, x1, y1, fill, -1)
        for n in range(width if outline is not None else 0):  # the line lies inside the box
            pictures.box(self.sheet, x0 + n, y0 + n, x1 - n, y1 - n, outline or 0, 1)

    def arc(self, box: Sequence[float], start: float = 0, end: float = 360, fill: int = 0, width: int = 1) -> None:
        """`width` -1: a full disc."""
        x0, y0, x1, y1 = box
        if x1 > x0 and y1 > y0:
            cv2.ellipse(self.sheet, (round((x0 + x1) / 2), round((y0 + y1) / 2)), (round((x1 - x0) / 2), round((y1 - y0) / 2)), 0, start, end, (fill,), width)

    def text(self, at: Tuple[float, float], words: str, size: float, middle: bool = True, paper: bool = False) -> None:
        """`middle`: `at` is the middle of the words, otherwise their upper left corner. `paper`: on a clean white box."""
        px, (x, y), lines = max(8, round(size)), at, words.split("\n")
        wide = [cv2.getTextSize((0, 0), line, (0, 0), self.font, px)[2] for line in lines]
        high = 1.25 * px * len(lines)
        if paper:
            self.rectangle((x - max(wide) / 2 - 3, y - high / 2 - 1, x + max(wide) / 2 + 3, y + high / 2 + 1), fill=255)
        for n, line in enumerate(lines):
            left, low = (x - wide[n] / 2, y - high / 2 + (n + 0.8) * 1.25 * px) if middle else (x, y + (n + 0.8) * 1.25 * px)
            cv2.putText(self.sheet, line, (round(left), round(low)), (0,), self.font, px)


def far(a: Grey, corners: Sequence[Tuple[float, float]], ground: int) -> Grey:
    """The picture as a sheet that lies between these four corners (upper left, lower left, lower right, upper right) on ground of this brightness."""
    h, w = a.shape
    change = cv2.getPerspectiveTransform(np.float32([(0, 0), (0, h), (w, h), (w, 0)]), np.float32(corners))  # type: ignore[call-overload]
    return np.asarray(cv2.warpPerspective(a, change, (w, h), flags=cv2.INTER_AREA, borderMode=cv2.BORDER_CONSTANT, borderValue=(ground,)))

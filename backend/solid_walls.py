"""
The plan of an architect has walls that are filled, and a hundred thin lines that are none: measures, furniture, tiles, the axes of the building.
Here only the walls are kept, as a clean picture that backend/plan_sight.py can read. A window is a gap in such a wall with thin lines along it: it is closed.

Plans with walls of thin or double lines have nothing to keep here, and are read as before.
"""

from __future__ import annotations

from typing import List, Optional, Tuple

import cv2
import numpy as np

Grey = np.ndarray
Mask = np.ndarray
SIDE = 1600  # pixels of the longer side that are looked at


def _runs(mask: Mask) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(row, start, end) of each stretch of True."""
    edges = np.diff(np.pad(mask.astype(np.int8), ((0, 0), (1, 1))), axis=1)
    rows, starts = np.nonzero(edges == 1)
    return rows, starts, np.nonzero(edges == -1)[1]


def _opened(mask: Mask, size: int) -> Mask:
    return cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_OPEN, np.ones((size, size), np.uint8)).astype(bool)


def _dark(grey: Grey) -> Mask:
    """Lines and fillings, also grey ones: clearly darker than the paper, which is the most common light colour."""
    paper = 128 + int(np.bincount(grey.ravel(), minlength=256)[128:].argmax())
    return grey < paper - 45


def _long_ones(mask: Mask, least: int) -> Mask:
    """Without the pieces that are short in both directions: letters, the numbers of the axes, a basin."""
    count, pieces, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    keep = np.maximum(stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT]) >= least
    keep[0] = False
    return keep[pieces]


def thickness(dark: Mask) -> int:
    """How thick the walls are: the size at which most of what is thicker than a line disappears. 0: nothing is."""
    side = max(dark.shape)
    sizes = list(range(4, max(6, round(0.03 * side))))
    left = [int(_long_ones(_opened(dark, size), round(0.04 * side)).sum()) for size in sizes]
    if left[0] < 0.004 * dark.size:
        return 0
    lost = np.array([a - b for a, b in zip(left, [*left[1:], 0], strict=True)], float)
    lost[-1] = 0
    return sizes[int(np.convolve(lost, np.ones(3), "same").argmax())]


def _windows(walls: Mask, dark: Mask, wall: int, most: int) -> Mask:
    """The gaps between two ends of a wall in one line, seen along the rows, in which thin lines go from one end to the other."""
    closed = np.zeros_like(walls)
    rows, starts, ends = _runs(walls)
    same = np.nonzero((rows[1:] == rows[:-1]))[0]
    size = ends - starts
    # A wall goes on beyond the window: a long piece on one side, or the two corners of a room. What only crosses here is the wall at the end of a room.
    gaps = [(rows[n], ends[n], starts[n + 1]) for n in same
            if (max(size[n], size[n + 1]) >= 4 * wall or min(size[n], size[n + 1]) >= 1.7 * wall) and 1.2 * wall <= starts[n + 1] - ends[n] <= most]
    # Rows with the same gap belong to one opening.
    openings: List[List[int]] = []
    for row, left, right in sorted(gaps, key=lambda g: (g[1] // 4, g[0])):
        one = next((o for o in openings if abs(o[2] - left) <= 4 and abs(o[3] - right) <= 4 and row - o[1] <= 2), None)
        if one:
            one[1] = row
        else:
            openings.append([row, row, left, right])
    for top, low, left, right in openings:
        if low - top + 1 < 0.4 * wall:
            continue
        band = dark[max(0, top - 1):low + 2, left:right]
        along = np.nonzero(cv2.morphologyEx(band.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((1, 7), np.uint8)).mean(1) > 0.85)[0]
        # A window has a line on each of its sides. One line alone in the middle of the walls is an axis of the building, and goes through doors too.
        if len(along) and along[-1] - along[0] >= 0.3 * (low - top + 1):
            closed[top:low + 1, left:right] = True
    return closed


def only_walls(picture: Grey) -> Optional[Grey]:
    """A picture of the same size with nothing but the walls, black on white. None: the walls of this plan are not filled."""
    zoom = min(1.0, SIDE / max(picture.shape))
    grey = picture if zoom == 1 else cv2.resize(picture, None, fx=zoom, fy=zoom, interpolation=cv2.INTER_AREA)
    dark = _dark(grey)
    wall = thickness(dark)
    if not wall:
        return None
    walls = _long_ones(_opened(dark, max(4, round(0.45 * wall))), round(2.6 * wall))
    side = max(grey.shape)
    walls |= _windows(walls, dark, wall, side // 4) | _windows(walls.T, dark.T, wall, side // 4).T
    clean = np.where(walls, 0, 255).astype(np.uint8)
    return clean if zoom == 1 else cv2.resize(clean, picture.shape[::-1], interpolation=cv2.INTER_NEAREST)

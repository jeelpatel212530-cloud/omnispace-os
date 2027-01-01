"""
Pictures as numpy arrays: grey, height x width, 0 is black. Opening them, making them larger, smaller, straight, and saving them as JPEG.
The work is done by OpenCV. This is the only place that calls it, so that another library can take its place.

A file from outside is only ever opened in the separate program with limits (backend/plan_files.py).
"""

from __future__ import annotations

import os
import struct
from typing import Iterator, List, Sequence, Tuple

import numpy as np

MOST_PIXELS = 80_000_000
os.environ.setdefault("OPENCV_IO_MAX_IMAGE_PIXELS", str(MOST_PIXELS))  # read by OpenCV when it is loaded, looked at before anything is unpacked
import cv2  # noqa: E402

Grey = np.ndarray
KINDS = {b"\x89PNG": "png", b"\xff\xd8\xff": "jpeg", b"RIFF": "webp", b"GIF8": "gif", b"BM": "bmp", b"II*\x00": "tiff", b"MM\x00*": "tiff"}
cv2.setNumThreads(1)  # the server has other work too, and the program with limits has little memory for threads


class TooLarge(ValueError):
    pass


class NotReadable(ValueError):
    pass


def kind_of(data: bytes) -> str:
    kind = next((k for start, k in KINDS.items() if data.startswith(start)), "")
    return "" if kind == "webp" and data[8:12] != b"WEBP" else kind


# ---- opening ---------------------------------------------------------------------------------------------------------
def opened(data: bytes, most_pages: int = 1) -> List[Grey]:
    """The picture as somebody sees it: upright, on white paper. Only a TIFF has several pages; of a GIF that moves the first picture counts."""
    kind, raw = kind_of(data), np.frombuffer(data, np.uint8)
    if not kind:
        raise NotReadable("not a picture")
    try:
        width, height = _size(data, kind)
    except (struct.error, IndexError) as exc:
        raise NotReadable("broken") from exc
    if width * height > MOST_PIXELS:
        raise TooLarge(f"{width} x {height}")
    try:
        if kind == "tiff":
            if _tag(data, 0x0115) == 2:  # grey with transparency: OpenCV would show what is hidden
                raise NotReadable("grey with transparency")
            pages: List[Grey] = []
            for n in range(most_pages):  # OpenCV has the same limit for the pages after the first
                ok, some = cv2.imdecodemulti(raw, cv2.IMREAD_UNCHANGED, range=(n, n + 1))
                if not ok or not some:
                    break
                pages.append(_grey(some[0], True))  # turned upright by the decoder already
        else:
            page = cv2.imdecode(raw, cv2.IMREAD_UNCHANGED)
            pages = [] if page is None else [_upright(_grey(page, False), _turned(data, kind))]
    except cv2.error as exc:
        raise (TooLarge if "MAX_IMAGE" in str(exc) else NotReadable)(str(exc)[:200]) from exc
    if not pages:
        raise NotReadable("broken")
    return pages


def in_colour(data: bytes) -> np.ndarray:
    """The first page in blue, green and red, upright and on white paper, after the same checks as in opened()."""
    grey = opened(data)[0]
    page = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
    if page is None or page.dtype != np.uint8 or page.ndim == 2 or page.shape[2] < 3:
        return np.repeat(grey[:, :, None], 3, axis=2)
    there = page[:, :, 3:4].astype(np.float32) / 255 if page.shape[2] == 4 else 1.0
    page = (255 + (page[:, :, :3] - 255.0) * there).round().astype(np.uint8)
    kind = kind_of(data)
    turned = 1 if kind == "tiff" else _turned(data, kind)
    return np.dstack([_upright(page[:, :, n], turned) for n in range(3)])


def grey_of(colours: np.ndarray) -> Grey:
    return np.asarray(cv2.cvtColor(colours, cv2.COLOR_BGR2GRAY))


def _size(data: bytes, kind: str) -> Tuple[int, int]:
    """Width and height as the head of the file says, before anything is unpacked: a small file can claim to be enormous."""
    if kind == "png":
        return struct.unpack(">II", data[16:24])  # type: ignore[return-value]
    if kind == "gif":
        return struct.unpack("<HH", data[6:10])  # type: ignore[return-value]
    if kind == "bmp":
        if data[14:18] == b"\x0c\0\0\0":
            return struct.unpack("<HH", data[18:22])  # type: ignore[return-value]
        width, height = struct.unpack("<ii", data[18:26])
        return abs(width), abs(height)
    if kind == "tiff":
        return _tag(data, 0x0100), _tag(data, 0x0101)
    if kind == "webp":
        if data[12:16] == b"VP8X":
            return int.from_bytes(data[24:27], "little") + 1, int.from_bytes(data[27:30], "little") + 1
        if data[12:16] == b"VP8L":
            both = struct.unpack("<I", data[21:25])[0]
            return (both & 0x3FFF) + 1, (both >> 14 & 0x3FFF) + 1
        width, height = struct.unpack("<HH", data[26:30])
        return width & 0x3FFF, height & 0x3FFF
    for name, at, _ in _pieces(data):
        if 0xC0 <= name <= 0xCF and name not in (0xC4, 0xC8, 0xCC):
            height, width = struct.unpack(">HH", data[at + 1:at + 5])
            return width, height
    return 0, 0


def _pieces(data: bytes) -> Iterator[Tuple[int, int, int]]:
    """The pieces of a JPEG before its picture: what each is, where it starts and where it ends."""
    at = 2
    while at + 4 <= len(data) and data[at] == 0xFF:
        name = data[at + 1]
        if name == 0xFF:  # only filled up
            at += 1
            continue
        if name in (0xDA, 0xD9):
            return
        size = struct.unpack(">H", data[at + 2:at + 4])[0]
        yield name, at + 4, at + 2 + size
        at += 2 + size


def _grey(a: np.ndarray, is_mixed: bool) -> Grey:
    """`is_mixed`: what is half clear has been darkened by the decoder already."""
    if a.dtype == np.uint16:
        a = (a / 257.0).round().astype(np.uint8)
    elif a.dtype != np.uint8:
        raise NotReadable(f"numbers of the kind {a.dtype}")
    if a.ndim == 2:
        return a
    if a.shape[2] == 1:
        return a[:, :, 0]
    grey = cv2.cvtColor(a[:, :, :3], cv2.COLOR_BGR2GRAY)
    if a.shape[2] == 3:
        return np.asarray(grey)
    there = a[:, :, 3].astype(np.float32) / 255  # what is clear is paper
    return (np.minimum(255, grey + 255 * (1 - there)) if is_mixed else 255 + (grey - 255.0) * there).round().astype(np.uint8)


def _upright(a: Grey, turned: int) -> Grey:
    """What a phone notes when it was held sideways: 1 to 8, as in the EXIF standard."""
    if turned in (5, 6, 7, 8):
        a = a.T
    if turned in (2, 3, 6, 7):
        a = a[:, ::-1]
    if turned in (3, 4, 7, 8):
        a = a[::-1]
    return np.ascontiguousarray(a)


def _turned(data: bytes, kind: str) -> int:
    """How the phone was held: the number 0x0112 in the EXIF data of the file. 1 when nothing is said."""
    if kind == "jpeg":
        for piece, start, end in _pieces(data):
            if piece == 0xE1 and data[start:start + 6] == b"Exif\0\0":
                return _orientation(data[start + 6:end])
    elif kind == "png":
        at = 8
        while at + 8 <= len(data):
            size, name = struct.unpack(">I4s", data[at:at + 8])
            if name == b"eXIf":
                return _orientation(data[at + 8:at + 8 + size])
            at += 12 + size
    elif kind == "webp":
        at = 12
        while at + 8 <= len(data):
            name, size = struct.unpack("<4sI", data[at:at + 8])
            if name == b"EXIF":
                return _orientation(data[at + 8:at + 8 + size].removeprefix(b"Exif\0\0"))
            at += 8 + size + size % 2
    return 1


def _orientation(exif: bytes) -> int:
    value = _tag(exif, 0x0112)
    return value if 1 <= value <= 8 else 1


def _tag(exif: bytes, number: int) -> int:
    """One number from the first list of a TIFF, which is what EXIF data are too. 0: not there."""
    order = {b"II*\x00": "<", b"MM\x00*": ">"}.get(exif[:4])
    if order is None or len(exif) < 10:
        return 0
    at = struct.unpack(order + "I", exif[4:8])[0]
    if at + 2 > len(exif):
        return 0
    for n in range(min(struct.unpack(order + "H", exif[at:at + 2])[0], 200)):
        entry = exif[at + 2 + 12 * n:at + 14 + 12 * n]
        if len(entry) == 12 and struct.unpack(order + "H", entry[:2])[0] == number:
            is_long = struct.unpack(order + "H", entry[2:4])[0] == 4
            return int(struct.unpack(order + "I", entry[8:12])[0] if is_long else struct.unpack(order + "H", entry[8:10])[0])
    return 0


# ---- changing --------------------------------------------------------------------------------------------------------
def resized(a: Grey, width: int, height: int) -> Grey:
    if (height, width) == a.shape:
        return a
    return np.asarray(cv2.resize(a, (width, height), interpolation=cv2.INTER_AREA if width * height < a.size else cv2.INTER_CUBIC))


def rotated(a: Grey, degrees: float, larger: bool = False, fill: int = 0, fine: bool = True) -> Grey:
    """Turned to the left around its middle. `larger`: the paper grows, so that no corner is lost."""
    h, w = a.shape
    turn = cv2.getRotationMatrix2D(((w - 1) / 2, (h - 1) / 2), degrees, 1.0)
    to = (w, h)
    if larger:
        c, s = abs(turn[0, 0]), abs(turn[0, 1])
        to = (int(np.ceil(w * c + h * s)), int(np.ceil(w * s + h * c)))
        turn[:, 2] += ((to[0] - w) / 2, (to[1] - h) / 2)
    return np.asarray(cv2.warpAffine(a, turn, to, flags=cv2.INTER_CUBIC if fine else cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(fill,)))


def seen_from_above(a: Grey, corners: Sequence[Tuple[float, float]], target: Sequence[Tuple[float, float]], width: int, height: int) -> Grey:
    """What lies between four corners of a picture, pulled straight onto these four points of a new one."""
    change = cv2.getPerspectiveTransform(np.float32(corners) - 0.5, np.float32(target) - 0.5)  # type: ignore[operator, call-overload]
    return np.asarray(cv2.warpPerspective(a, change, (width, height), flags=cv2.INTER_CUBIC))


def more_contrast(a: Grey, cut: float = 1.0) -> Grey:
    """The darkest and the lightest percent become black and white."""
    low, high = np.percentile(a, (cut, 100 - cut))
    return a if high <= low else np.clip((a - low) * (255.0 / (high - low)), 0, 255).astype(np.uint8)


def scaled(a: Grey, width: int, height: int) -> Grey:
    """For a net that learned from pictures made larger and smaller in the simple way."""
    return np.asarray(cv2.resize(a, (width, height), interpolation=cv2.INTER_LINEAR))


def straight(a: Grey, corners: np.ndarray) -> Grey:
    """The piece between four corners (top left, top right, bottom right, bottom left of a word) as a picture of its own. What is higher than wide is turned to the left."""
    wide, high = (max(1, int(max(np.linalg.norm(corners[i] - corners[j]), np.linalg.norm(corners[k] - corners[m])))) for i, j, k, m in ((0, 1, 2, 3), (0, 3, 1, 2)))
    change = cv2.getPerspectiveTransform(corners, np.float32([(0, 0), (wide, 0), (wide, high), (0, high)]))  # type: ignore[call-overload, arg-type]
    own = np.asarray(cv2.warpPerspective(a, change, (wide, high), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE))
    return np.rot90(own) if high >= 1.5 * wide else own


def word_places(share: np.ndarray, sure: float = 0.5) -> List[np.ndarray]:
    """From a net that says for each pixel how likely it is the core of a word: the four corners of each word, from the top left one around, in reading order."""
    core = cv2.dilate((share > 0.3).astype(np.uint8), np.ones((2, 2), np.uint8))
    found = []
    for edge in cv2.findContours(core, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)[0]:
        middle, (w, h), turned = cv2.minAreaRect(edge)
        if min(w, h) < 3:
            continue
        own = cv2.boxPoints((middle, (w, h), turned))
        x0, y0 = np.maximum(0, np.floor(own.min(0))).astype(int)
        x1, y1 = np.minimum((share.shape[1] - 1, share.shape[0] - 1), np.ceil(own.max(0))).astype(int)
        inside = np.zeros((y1 - y0 + 1, x1 - x0 + 1), np.uint8)
        cv2.fillPoly(inside, [(own - (x0, y0)).astype(np.int32)], (1,))
        if cv2.mean(share[y0:y1 + 1, x0:x1 + 1], inside)[0] < sure:
            continue
        more = 1.6 * w * h / (w + h)  # the net learned the core only, which is that much smaller than the word
        corners = cv2.boxPoints((middle, (w + more, h + more), turned))
        corners = corners[np.argsort(corners[:, 0], kind="stable")]
        left, right = (two[np.argsort(two[:, 1], kind="stable")] for two in (corners[:2], corners[2:]))
        found.append(np.float32([left[0], right[0], right[1], left[1]]))
    return sorted(found, key=lambda c: (c[0][1], c[0][0]))


# ---- masks: what is ink and what is not ------------------------------------------------------------------------------
def softer(a: Grey, by: float) -> Grey:
    """Without the grain of a photo."""
    return cv2.GaussianBlur(a, (0, 0), by)


def most_around(a: Grey, size: int) -> Grey:
    """The colour that the middle one of the pixels around each pixel has, in a square as wide as `size` twice."""
    h, w = a.shape
    half = cv2.resize(a, (max(1, w // 2), max(1, h // 2)), interpolation=cv2.INTER_AREA).astype(np.uint8)
    return cv2.resize(cv2.medianBlur(half, min(255, size | 1)), (w, h))


def pieces(mask: np.ndarray) -> Tuple[np.ndarray, int]:
    """Every True pixel gets the number of the connected piece that it belongs to, from 1. Pixels that only touch at a corner are not connected."""
    count, numbers = cv2.connectedComponents(mask.view(np.uint8) if mask.flags.c_contiguous else mask.astype(np.uint8), connectivity=4, ltype=cv2.CV_32S)
    return np.asarray(numbers), count - 1


def thicker(mask: np.ndarray, by: int) -> np.ndarray:
    """What is True grows by so many pixels upwards and downwards."""
    grown = cv2.dilate(mask.astype(np.uint8), np.ones((2 * by + 1, 1), np.uint8), borderType=cv2.BORDER_CONSTANT, borderValue=(0,))
    return np.asarray(grown).astype(bool)


# ---- drawing and saving ----------------------------------------------------------------------------------------------
def lines(a: Grey, points: Sequence[Tuple[float, float]], ink: int = 0, thick: int = 2) -> None:
    cv2.polylines(a, [np.round(np.asarray(points, np.float64)).astype(np.int32)], False, (ink,), thick)


def box(a: Grey, x0: int, y0: int, x1: int, y1: int, ink: int = 0, thick: int = 2) -> None:
    """`thick` -1: filled."""
    cv2.rectangle(a, (x0, y0), (x1, y1), (ink,), thick)


def words(a: Grey, text: str, x: int, y: int, size: int, ink: int = 0) -> None:
    """Plain letters; x and y are the left end of the line they stand on."""
    cv2.putText(a, text, (x, y), (ink,), cv2.FontFace("sans"), size)


def for_the_web(data: bytes, most: int) -> Tuple[bytes, int, int]:
    """In colour, upright, at most this many pixels wide or high, saved anew as WebP: the picture and nothing else that was in the file."""
    kind = kind_of(data)
    if kind not in ("png", "jpeg", "webp", "gif"):
        raise NotReadable("not a picture for the web")
    try:
        width, height = _size(data, kind)
    except (struct.error, IndexError) as exc:
        raise NotReadable("broken") from exc
    if width * height > MOST_PIXELS:
        raise TooLarge(f"{width} x {height}")
    try:
        a = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
    except cv2.error as exc:
        raise NotReadable(str(exc)[:200]) from exc
    if a is None or a.dtype not in (np.uint8, np.uint16) or not min(a.shape[:2]):
        raise NotReadable("broken")
    if a.dtype == np.uint16:
        a = (a / 257.0).round().astype(np.uint8)
    if a.ndim == 2:
        a = cv2.cvtColor(a, cv2.COLOR_GRAY2BGR)
    turned = _turned(data, kind)  # as in _upright(), with colours
    if turned in (5, 6, 7, 8):
        a = a.transpose(1, 0, 2)
    if turned in (2, 3, 6, 7):
        a = a[:, ::-1]
    if turned in (3, 4, 7, 8):
        a = a[::-1]
    share = min(1.0, most / max(a.shape[:2]))
    if share < 1:
        a = cv2.resize(np.ascontiguousarray(a), (max(1, round(a.shape[1] * share)), max(1, round(a.shape[0] * share))), interpolation=cv2.INTER_AREA)
    ok, out = cv2.imencode(".webp", np.ascontiguousarray(a), [cv2.IMWRITE_WEBP_QUALITY, 84])
    if not ok:
        raise NotReadable("could not be saved")
    return bytes(out), int(a.shape[1]), int(a.shape[0])


def jpeg(a: Grey, quality: int = 80) -> bytes:
    ok, out = cv2.imencode(".jpg", a, [cv2.IMWRITE_JPEG_QUALITY, quality, cv2.IMWRITE_JPEG_OPTIMIZE, 1])
    if not ok:
        raise ValueError("The picture could not be saved.")
    return bytes(out)

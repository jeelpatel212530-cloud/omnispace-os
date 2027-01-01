"""Files of pictures as they come from phones, scanners and drawing programs: each one opens the way somebody sees it."""

import os
import struct
import subprocess
import sys
import unittest
import zlib
from pathlib import Path

import cv2
import numpy as np

from backend import pictures
from tests.pen import Pen, paper


def marked() -> np.ndarray:
    """Wider than high, with a dark corner at the upper left and a grey one at the upper right, so that every way of turning it looks different."""
    sheet = paper(400, 300)
    pen = Pen(sheet)
    pen.rectangle((0, 0, 99, 99), fill=0)
    pen.rectangle((300, 0, 399, 99), fill=128)
    return sheet


def exif(number: int, order: str = ">") -> bytes:
    return (b"MM\x00*" if order == ">" else b"II*\x00") + struct.pack(order + "IHHHIHHI", 8, 1, 0x0112, 3, 1, number, 0, 0)


def with_exif(data: bytes, about: bytes) -> bytes:
    if data[:2] == b"\xff\xd8":
        return data[:2] + b"\xff\xe1" + struct.pack(">H", len(about) + 8) + b"Exif\0\0" + about + data[2:]
    if data[:4] == b"RIFF":
        flags = b"VP8X" + struct.pack("<I", 10) + b"\x08\0\0\0" + b"".join((n - 1).to_bytes(3, "little") for n in cv2.imdecode(np.frombuffer(data, np.uint8), 0).shape[::-1])
        body = b"WEBP" + flags + data[12:] + b"EXIF" + struct.pack("<I", len(about)) + about
        return b"RIFF" + struct.pack("<I", len(body)) + body
    chunk = b"eXIf" + about
    return data[:33] + struct.pack(">I", len(about)) + chunk + struct.pack(">I", zlib.crc32(chunk)) + data[33:]


def encoded(kind: str, picture: np.ndarray, *more: int) -> bytes:
    return bytes(cv2.imencode(f".{kind}", picture, more)[1])


class TestOpening(unittest.TestCase):
    def same(self, got: np.ndarray, wanted: np.ndarray, off: float = 1.5) -> None:
        self.assertEqual(got.shape, wanted.shape)
        self.assertLess(np.abs(got.astype(int) - wanted.astype(int)).mean(), off)

    def test_every_kind_that_people_send(self) -> None:
        for kind in ("png", "jpg", "webp", "bmp", "tiff", "gif"):
            for colour in (False, True):
                with self.subTest(kind=kind, colour=colour):
                    data = encoded(kind, cv2.cvtColor(marked(), cv2.COLOR_GRAY2BGR) if colour or kind == "gif" else marked())
                    self.same(pictures.opened(data)[0], marked(), 5 if kind == "gif" else 1.5)  # a GIF has few colours

    def test_a_scan_with_several_pages(self) -> None:
        pages = [marked(), 255 - marked(), marked()[:, ::-1]]
        data = bytes(cv2.imencodemulti(".tiff", pages)[1])
        got = pictures.opened(data, 8)
        self.assertEqual(len(got), 3)
        for one, wanted in zip(got, pages):
            self.same(one, wanted)
        self.assertEqual(len(pictures.opened(data, 2)), 2)

    def test_a_phone_held_in_any_way(self) -> None:
        upright = marked()
        # What the phone saves for each number, so that it is upright once it has been turned.
        saved = {1: upright, 2: upright[:, ::-1], 3: upright[::-1, ::-1], 4: upright[::-1], 5: upright.T, 6: np.rot90(upright, 1), 7: np.rot90(upright, 2).T, 8: np.rot90(upright, -1)}
        for number, stored in saved.items():
            for kind, order in (("jpg", ">"), ("jpg", "<"), ("png", ">"), ("webp", "<")):
                with self.subTest(number=number, kind=kind, order=order):
                    self.same(pictures.opened(with_exif(encoded(kind, np.ascontiguousarray(stored)), exif(number, order)))[0], upright)

    def test_nonsense_about_how_the_phone_was_held(self) -> None:
        for about in (exif(0), exif(99), b"MM\x00*", b"MM\x00*\xff\xff\xff\xff", b"", b"what", b"II*\x00" + struct.pack("<IH", 8, 65535)):
            with self.subTest(about=about):
                self.same(pictures.opened(with_exif(encoded("jpg", marked()), about))[0], marked())

    def test_what_is_clear_is_paper(self) -> None:
        for kind in ("png", "webp", "tiff"):
            with self.subTest(kind):
                self.same(pictures.opened(encoded(kind, cv2.merge([np.zeros_like(marked())] * 3 + [255 - marked()])))[0], marked())

    def test_a_grey_tiff_with_transparency_is_refused(self) -> None:
        """OpenCV would show what is hidden in it. Hardly any program writes this kind."""
        about = [(256, 3, 1, 300), (257, 3, 1, 200), (258, 3, 2, 8 | 8 << 16), (259, 3, 1, 1), (262, 3, 1, 1), (273, 4, 1, 200), (277, 3, 1, 2), (278, 3, 1, 200), (279, 4, 1, 120_000), (338, 3, 1, 2)]
        data = b"II*\0" + struct.pack("<IH", 8, len(about)) + b"".join(struct.pack("<HHII", *one) for one in about) + b"\0\0\0\0"
        with self.assertRaises(pictures.NotReadable):
            pictures.opened(data.ljust(200, b"\0") + b"\x80" * 120_000)

    def test_a_scanner_with_16_bits(self) -> None:
        self.same(pictures.opened(encoded("png", marked().astype(np.uint16) * 257))[0], marked())

    def test_too_many_pixels_are_not_unpacked(self) -> None:
        large = paper(10_000, 8_001)
        for kind in ("png", "jpg", "tiff", "bmp"):
            with self.subTest(kind), self.assertRaises(pictures.TooLarge):
                pictures.opened(encoded(kind, large))
        head = struct.pack(">IIBBBBB", 60_000, 60_000, 8, 0, 0, 0, 0)  # a small file that says it is enormous
        bomb = b"\x89PNG\r\n\x1a\n" + b"".join(struct.pack(">I", len(b)) + n + b + struct.pack(">I", zlib.crc32(n + b)) for n, b in ((b"IHDR", head), (b"IDAT", zlib.compress(b"\0" * 1000)), (b"IEND", b"")))
        with self.assertRaises(pictures.TooLarge):
            pictures.opened(bomb)

    def test_opencv_has_the_limit_whichever_part_loads_it_first(self) -> None:
        """OpenCV reads its limit while it is loaded. A new part that loaded it before backend/pictures.py had taken the limit away."""
        large = encoded("png", paper(10_000, 8_001))
        without = {k: v for k, v in os.environ.items() if k != "OPENCV_IO_MAX_IMAGE_PIXELS"}  # the tests themselves have it already
        for part in ("pictures", "wall_model", "plan_sight", "campus_map", "solid_walls", "word_reading", "plan_files"):
            code = f"import sys; from backend import {part}; import cv2, numpy; cv2.imdecode(numpy.frombuffer(sys.stdin.buffer.read(), numpy.uint8), 0)"
            with self.subTest(part):
                done = subprocess.run([sys.executable, "-c", code], input=large, capture_output=True, timeout=60, env=without, cwd=Path(__file__).resolve().parent.parent)
                self.assertIn(b"CV_IO_MAX_IMAGE_PIXELS", done.stderr)

    def test_what_is_broken_or_no_picture(self) -> None:
        whole = {kind: encoded(kind, marked()) for kind in ("png", "jpg", "webp", "tiff", "bmp")}
        for name, data in {"empty": b"", "words": b"hello", "sound": b"RIFF\0\0\0\0WAVE" + b"0" * 99, "only a start": b"\x89PNG broken", **{f"half of a {k}": d[:len(d) // 2] for k, d in whole.items()}}.items():
            with self.subTest(name), self.assertRaises(pictures.NotReadable):
                pictures.opened(data)

    def test_kinds_that_are_not_on_the_list_are_not_opened(self) -> None:
        """OpenCV could open more, each with a reader of its own. None of them is needed, so none of them gets a file from outside."""
        for kind in ("jp2", "avif", "hdr", "ppm", "pbm", "ras", "exr"):
            picture = cv2.cvtColor(marked(), cv2.COLOR_GRAY2BGR)
            try:
                data = encoded(kind, picture.astype(np.float32) / 255 if kind in ("hdr", "exr") else picture)
            except cv2.error:
                continue  # not in this build
            with self.subTest(kind), self.assertRaisesRegex(pictures.NotReadable, "not a picture"):
                pictures.opened(data)


class TestChanging(unittest.TestCase):
    def test_turning_and_back(self) -> None:
        turned = pictures.rotated(marked(), 10, larger=True, fill=255)
        self.assertGreater(turned.shape, marked().shape)
        back = pictures.rotated(turned, -10, fill=255)
        (h, w), (a, b) = marked().shape, turned.shape
        middle = back[(a - h) // 2:(a - h) // 2 + h, (b - w) // 2:(b - w) // 2 + w]
        self.assertLess(np.abs(middle.astype(int) - marked()).mean(), 6)
        self.assertGreater(int(pictures.rotated(marked(), 90, larger=True)[-50, 50]), -1)
        self.assertLess(int(pictures.rotated(marked(), 90, larger=True)[-50, 50]), 20)  # to the left: the dark corner is below now

    def test_four_corners_become_a_sheet(self) -> None:
        seen = pictures.seen_from_above(marked(), [(0, 0), (0, 100), (100, 100), (100, 0)], [(0, 0), (0, 200), (200, 200), (200, 0)], 200, 200)
        self.assertEqual(seen.shape, (200, 200))
        self.assertLess(seen[5:190, 5:190].max(), 10)

    def test_smaller_keeps_thin_lines(self) -> None:
        sheet = paper(1000, 1000)
        Pen(sheet).line((0, 501, 999, 501))
        self.assertLess(pictures.resized(sheet, 300, 300).min(), 200)

    def test_words_and_contrast(self) -> None:
        sheet = paper(200, 60)
        pictures.words(sheet, "No. 12", 10, 40, 30)
        self.assertGreater((sheet < 100).sum(), 150)
        pale = (sheet // 4 + 150).astype(np.uint8)
        self.assertEqual((pictures.more_contrast(pale).min(), pictures.more_contrast(pale).max()), (0, 255))
        self.assertEqual(pictures.more_contrast(paper(9, 9)).min(), 255)
        self.assertEqual(pictures.opened(pictures.jpeg(sheet))[0].shape, sheet.shape)


if __name__ == "__main__":
    unittest.main()

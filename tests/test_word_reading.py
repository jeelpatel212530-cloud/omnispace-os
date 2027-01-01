"""The words in a picture (backend/word_reading.py): which ones, where they stand, in every direction, and nothing that comes with a known weakness."""

import re
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from backend import pictures, plan_files, word_reading

ROOT = Path(__file__).resolve().parent.parent


def sheet(*written: tuple) -> np.ndarray:
    page = np.full((700, 1000), 255, np.uint8)
    for text, x, y, size in written:
        pictures.words(page, text, x, y, size)
    return page


@unittest.skipUnless(word_reading.can_read(), "onnxruntime is not installed")
class TestWords(unittest.TestCase):
    def read(self, page: np.ndarray) -> dict:
        return {s.text.replace(" ", "").lower(): s for s in word_reading.words(page)}

    def test_words_and_their_places(self) -> None:
        seen = self.read(sheet(("Library", 100, 120, 40), ("Computer lab", 560, 380, 32), ("12.50 m", 120, 600, 26)))
        self.assertEqual(set(seen), {"library", "computerlab", "12.50m"})
        for text, x, y in (("library", 165, 106), ("computerlab", 655, 370), ("12.50m", 165, 590)):
            self.assertLess(abs(seen[text].x - x) + abs(seen[text].y - y), 40, seen[text])

    def test_words_that_are_turned(self) -> None:
        page = sheet(("Library", 100, 120, 40), ("Office 12", 560, 380, 36))
        for name, turned in (("left", np.rot90(page)), ("right", np.rot90(page, 3)), ("on its head", page[::-1, ::-1])):
            with self.subTest(name):
                self.assertEqual(set(self.read(np.ascontiguousarray(turned))), {"library", "office12"})

    def test_a_large_sheet_is_read_in_parts_and_each_word_once(self) -> None:
        page = np.full((3000, 4300), 255, np.uint8)
        names = [f"Room {n}{k}" for n in range(1, 4) for k in range(1, 7)]
        for n, name in enumerate(names):
            pictures.words(page, name, 150 + 680 * (n % 6), 500 + 900 * (n // 6), 60)
        self.assertEqual(sorted(s.text.replace(" ", "") for s in word_reading.words(page)), sorted(n.replace(" ", "") for n in names))

    def test_nothing_is_read_where_nothing_is_written(self) -> None:
        self.assertEqual(word_reading.words(np.full((400, 600), 255, np.uint8)), [])
        strip = sheet()[:24]
        self.assertEqual(word_reading.words(np.ascontiguousarray(strip)), [])
        self.assertEqual(word_reading.words(np.full((3, 900), 255, np.uint8)), [])


class TestSmallServer(unittest.TestCase):
    def test_a_server_with_little_memory_reads_without_the_nets(self) -> None:
        for said, fits in (("536870912\n", False), ("2147483648\n", True), ("max\n", True)):
            with self.subTest(said), patch.object(Path, "read_text", lambda *_, said=said: said):
                plan_files.has_room_for_nets.cache_clear()
                self.assertEqual(plan_files.has_room_for_nets(), fits)
        plan_files.has_room_for_nets.cache_clear()


class TestPackages(unittest.TestCase):
    def test_pillow_stays_out(self) -> None:
        """It has a weakness without a corrected version (docs/handover.md), and the usual packages that read letters bring it along."""
        for file in ("requirements.lock", "requirements-dev.lock"):
            self.assertFalse(re.search(r"^(?:pillow|rapidocr)==", (ROOT / file).read_text(), re.M | re.I), file)

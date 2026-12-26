"""One person cannot fill the storage or keep the server busy with a huge text or file."""

import ast
from pathlib import Path
from time import monotonic

from tests.campus_case import COLLEGE, CampusCase


class TestSizeLimits(CampusCase):
    def test_texts_have_a_limit_and_files_a_larger_one(self) -> None:
        long = "x" * 200_000
        for path, who, body in (
            (f"/api/v1/org-workspace/{COLLEGE}/materials", self.teacher, {"title": long}),
            (f"/api/v1/spatial/{COLLEGE}/generate-from-prompt", self.admin, {"prompt": "Add 2 labs " * 20_000}),
            (f"/api/v1/copilot/chat", self.student, {"prompt": long}),
        ):
            start = monotonic()
            res = self.post(path, who, **body)
            self.assertEqual(res.status_code, 422, path)
            self.assertLess(len(res.content), 500)  # what was typed in is not sent back
            self.assertLess(monotonic() - start, 1, path)
        week = "BEGIN:VCALENDAR\r\nX-NOTE:" + long + "\r\nEND:VCALENDAR\r\n"
        self.assertEqual(self.post("/api/v1/connectors/calendar/ics-import", self.teacher, ics_text=week).status_code, 200)

    def test_a_request_has_a_limit(self) -> None:
        res = self.post("/api/v1/connectors/calendar/ics-import", self.teacher, ics_text="x" * 17_000_000)
        self.assertEqual(res.status_code, 413)
        self.assertIn("too large", res.json()["detail"])

    def test_also_when_its_size_is_not_said(self) -> None:
        def pieces():
            yield b'{"tenant_id": "north-college", "ics_text": "'
            for _ in range(20):
                yield b"x" * 1_000_000
            yield b'"}'

        res = self.client.post("/api/v1/connectors/calendar/ics-import", content=pieces(), headers={**self.teacher, "content-type": "application/json"})
        self.assertEqual(res.status_code, 413)

    def test_every_request_is_built_on_the_limited_one(self) -> None:
        for file in Path("backend/routers").glob("*.py"):
            for node in ast.parse(file.read_text()).body:
                if isinstance(node, ast.ClassDef) and node.name != "Body":
                    self.assertNotIn("BaseModel", [getattr(b, "id", "") for b in node.bases], f"{file.name}: {node.name}")

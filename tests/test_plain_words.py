"""What people read when something they typed is wrong: a sentence that helps, without names from the code."""

import re

from backend.connectors import CalendarICSConnector
from tests.campus_case import COLLEGE, CampusCase

CODE_WORDS = re.compile(r"\w+_\w+|tenant|record|payload|hostname|SSRF|BYOC|URI\b|Errno|token|'[A-Z]{3,}'", re.IGNORECASE)


class TestPlainWords(CampusCase):
    def told(self, who, method: str, path: str, body: dict, *expected: str) -> None:
        reply = self.call(method, path, who, {"tenant_id": COLLEGE, "role": "", **body})
        self.assertIn(reply.status_code, (400, 403, 404), reply.text)
        text = reply.json()["detail"]
        self.assertIsNone(CODE_WORDS.search(text), text)
        for word in expected:
            self.assertIn(word, text)

    def test_wrong_input_is_answered_with_a_sentence_that_helps(self) -> None:
        self.told(self.manager, "POST", f"/api/v1/gatepasses/{COLLEGE}/scan", {"qr_token": "Probe", "action": "CHECK_IN"}, "No visitor pass has this code")
        self.told(self.manager, "POST", f"/api/v1/gatepasses/{COLLEGE}/scan", {"qr_token": "OSGP1|a|other|b", "action": "CHECK_IN"}, "another institution")
        self.told(self.teacher, "POST", f"/api/v1/org-workspace/{COLLEGE}/materials", {"title": "Notes", "resource_url": "Probe"}, "https://")
        self.told(self.admin, "PUT", f"/api/v1/voice/{COLLEGE}/config", {"tenant_id": COLLEGE, "stt_provider": "BYOC_WHISPER", "stt_endpoint_url": "Probe"}, "https://")
        self.told(self.teacher, "POST", "/api/v1/connectors/calendar/ics-import", {"tenant_id": COLLEGE, "ics_url": "Probe"}, "https://")
        self.told(self.teacher, "POST", "/api/v1/connectors/calendar/ics-import", {"tenant_id": COLLEGE, "ics_url": "http://10.0.0.8/a.ics"}, "private network")

    def test_something_that_is_gone(self) -> None:
        self.told(self.manager, "PUT", "/api/v1/bms/spaces/gone/device", {"tenant_id": COLLEGE, "device_id": "x"}, "may have been removed")

    def test_a_calendar_that_does_not_exist(self) -> None:
        with self.assertRaisesRegex(ValueError, "no calendar at nowhere.invalid"):
            CalendarICSConnector._validate_safe_url("https://nowhere.invalid/a.ics")

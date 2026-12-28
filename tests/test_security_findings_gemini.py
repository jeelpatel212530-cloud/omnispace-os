"""The seven findings of the security test of 26 December 2026, by Gemini."""

import socket
from unittest.mock import patch

from backend import outbound
from backend.stage6_hardening import NotificationDispatcher
from tests.campus_case import COLLEGE, CampusCase


class TestFindings(CampusCase):
    def test_1_a_student_cannot_make_the_server_fetch_a_calendar(self) -> None:
        with patch("backend.routers.telemetry.calendar_connector.fetch_ics_url", side_effect=AssertionError("fetched")):
            res = self.post("/api/v1/connectors/calendar/ics-import", self.student, ics_url="https://example.com/a.ics")
        self.assertEqual(res.status_code, 403, res.text)

    def test_2_only_the_office_approves_visitors(self) -> None:
        passes = f"/api/v1/gatepasses/{COLLEGE}"
        own = self.post(passes, self.teacher, visitor_label="Guest").json()["pass_id"]
        self.refused(self.post(f"{passes}/{own}/approve", self.teacher), 403, "the admin or the facility manager")
        self.assertEqual(self.post(f"{passes}/{own}/approve", self.manager).status_code, 200)

    def test_3_a_storage_address_that_leads_inside(self) -> None:
        inside = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.7", 443))]
        with patch("backend.outbound.socket.getaddrinfo", return_value=inside):
            res = self.post(f"/api/v1/storage/{COLLEGE}/connections", self.admin, provider="S3_COMPATIBLE", name="S3", bucket_or_container="files", endpoint_url="https://files.example.com")
        self.assertIn(res.status_code, (400, 403), res.text)
        self.assertIn("internal", res.text)

    def test_4_the_door_page_does_not_tell_which_rooms_exist(self) -> None:
        here, nowhere = (self.client.get(f"/kiosk/{place}") for place in (f"{COLLEGE}/A101", "no-such-college/Z9"))
        self.assertEqual((here.status_code, here.text), (nowhere.status_code, nowhere.text))

    def test_5_the_owner_cannot_find_out_who_has_an_account(self) -> None:
        owner = self.login("MASTER_OWNER", "omnispace-platform", "owner@example.com")
        there, missing = (self.call("PATCH", f"/api/auth/users/{who}@example.com", owner, {"role": "INSTRUCTOR"}) for who in ("standard_user.north-college", "nobody"))
        self.assertEqual((there.status_code, there.json()), (missing.status_code, missing.json()))
        self.assertEqual(there.status_code, 403)

    def test_6_mail_checks_the_address_before_it_connects(self) -> None:
        inside = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.7", 465))]
        with patch("backend.outbound.socket.getaddrinfo", return_value=inside), patch("smtplib.SMTP_SSL", side_effect=AssertionError("connected")):
            with self.assertRaises(outbound.PermissionDeniedError), NotificationDispatcher._connect_mail("mail.example.com", 465, True):
                pass

    def test_7_students_and_teachers_do_not_get_the_news_of_the_office(self) -> None:
        self.store.emit_event(COLLEGE, "GUEST_TOKEN_ISSUED", {"label": "Secret guest"})
        self.store.emit_event(COLLEGE, "SCHEDULE_BOOKED", {"room": "A101", "course": "Physics"})
        for who, sees in ((self.student, False), (self.teacher, False), (self.manager, True), (self.admin, True)):
            kinds = {e["event_type"] for e in self.state(who)["events"]}
            self.assertEqual("GUEST_TOKEN_ISSUED" in kinds, sees)
            self.assertIn("SCHEDULE_BOOKED", kinds)
            self.assertEqual("Secret guest" in self.call("GET", f"/api/v1/stream/{COLLEGE}", who, max_events=2).text, sees)


class TestAnotherSite(CampusCase):
    """A page on another site must not press a button here in the name of somebody who is signed in."""

    def switch(self, **headers: str):
        return self.call("PUT", f"/api/v1/institution/{COLLEGE}/parts", {**self.admin, **headers}, {"off": []})

    def test_a_change_from_another_site_is_refused(self) -> None:
        self.assertEqual(self.switch(**{"Sec-Fetch-Site": "cross-site"}).status_code, 403)
        for own in ("same-origin", "same-site", "none"):
            self.assertNotEqual(self.switch(**{"Sec-Fetch-Site": own}).status_code, 403, own)
        self.assertNotEqual(self.switch().status_code, 403)  # a device or an old browser does not send it

    def test_looking_and_coming_back_from_the_sign_in_still_work(self) -> None:
        self.assertEqual(self.call("GET", "/health/live", {"Sec-Fetch-Site": "cross-site"}).status_code, 200)

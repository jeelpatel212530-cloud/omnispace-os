"""Regression tests for bugs that would affect a real campus pilot: time, kiosks, background jobs and storage."""

from __future__ import annotations

import asyncio
import os
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import backend.main as main_mod
from backend.core import OmniSpaceStore, campus_timezone, utc_now
from backend.engines import AssetAndWorkOrderEngine, RBACEnforcer, TelemetryAndGhostRoomEngine
from backend.persistence import DatabaseUnavailableError, PersistenceManager

HOME = "horizon-univ"


def add_class(store, event_id, space_id, start, end, weight=50):
    store.schedules[event_id] = {
        "event_id": event_id, "tenant_id": HOME, "space_id": space_id, "course_or_dept_code": event_id,
        "cohort_id": "x", "start_time": start.isoformat(), "end_time": end.isoformat(),
        "priority_weight": weight, "buffer_mins": 10, "status": "ACTIVE", "attendee_count": 50,
    }


class TestGhostRooms(unittest.TestCase):
    def setUp(self) -> None:
        self.store = OmniSpaceStore()
        self.store.schedules.clear()
        for building in self.store.buildings.values():
            building["operational_mode"] = "ACTIVE_RELEASE"
        live = self.store.space_live_state["sp-sh203"]
        live.update(is_occupied=False, anon_device_count=0)
        self.engine = TelemetryAndGhostRoomEngine(self.store, RBACEnforcer(self.store))

    def status_after_scan(self, start_minutes: int, end_minutes: int) -> str:
        now = utc_now()
        add_class(self.store, "CLASS", "sp-sh203", now + timedelta(minutes=start_minutes), now + timedelta(minutes=end_minutes))
        self.engine.run_ghost_room_evaluation(HOME)
        return self.store.schedules["CLASS"]["status"]

    def test_only_a_running_class_past_fifteen_minutes_is_released(self) -> None:
        self.assertEqual(self.status_after_scan(60 * 24 * 7, 60 * 24 * 7 + 60), "ACTIVE")  # next week
        self.assertEqual(self.status_after_scan(-14, 46), "ACTIVE")  # still inside the grace time
        self.assertEqual(self.status_after_scan(-120, -60), "ACTIVE")  # already over
        self.assertEqual(self.status_after_scan(-16, 44), "RELEASED_GHOST")

    def test_unknown_mode_never_releases(self) -> None:
        for building in self.store.buildings.values():
            building["operational_mode"] = "shadow"
        self.assertEqual(self.status_after_scan(-30, 30), "ACTIVE")


class TestCoPilotText(unittest.TestCase):
    def setUp(self) -> None:
        main_mod.persistence.reset_store(main_mod.store)
        self.addCleanup(main_mod.persistence.reset_store, main_mod.store)

    def ask(self, prompt: str):
        store = main_mod.store
        before = ({k: v["is_occupied"] for k, v in store.space_live_state.items()}, len(store.work_orders))
        req = main_mod.CopilotChatReq(tenant_id=HOME, role="CENTRAL_ADMIN", prompt=prompt)
        with patch("backend.routers.copilot._resolve_actor", return_value=(HOME, "CENTRAL_ADMIN")):
            main_mod.copilot_chat(req, None)
        return before == ({k: v["is_occupied"] for k, v in store.space_live_state.items()}, len(store.work_orders))

    def test_questions_and_negatives_change_nothing(self) -> None:
        for prompt in (
            "Is the projector in SH-201 working?",
            "Do not release LH-204, exam running",
            "Don't release LH-204",
            "Can you release the exam results?",
            "Why was LH-204 released?",
            "report broken projector",
        ):
            with self.subTest(prompt=prompt):
                self.assertTrue(self.ask(prompt), "the Co-Pilot changed something")

    def test_a_clear_instruction_still_works(self) -> None:
        self.assertFalse(self.ask("Release LH-204"))

    def test_voice_questions_change_nothing(self) -> None:
        tickets = len(main_mod.store.work_orders)
        main_mod.voice_engine.execute_voice_command(
            tenant_id=HOME, role="CENTRAL_ADMIN", transcript="Is the projector in SH-201 working?", require_wake_word=False
        )
        self.assertEqual(len(main_mod.store.work_orders), tickets)


class TestKioskAndOperations(unittest.TestCase):
    def setUp(self) -> None:
        main_mod.persistence.reset_store(main_mod.store)
        self.addCleanup(main_mod.persistence.reset_store, main_mod.store)
        self.store = main_mod.store

    def test_kiosk_shows_the_class_running_now(self) -> None:
        now = utc_now()
        self.store.schedules.clear()
        add_class(self.store, "YESTERDAY", "sp-lh204", now - timedelta(days=1), now - timedelta(hours=23))
        add_class(self.store, "NOW", "sp-lh204", now - timedelta(minutes=5), now + timedelta(minutes=55))
        add_class(self.store, "NEXT", "sp-lh204", now + timedelta(hours=2), now + timedelta(hours=3))
        status = main_mod.kiosk_engine.get_kiosk_status(HOME, "sp-lh204")
        self.assertEqual(status["current_booking"]["event_id"], "NOW")
        self.assertEqual(status["next_booking"]["event_id"], "NEXT")
        self.assertEqual(status["timezone"], "Asia/Kolkata")

    def test_a_late_offline_tap_does_not_occupy_the_room(self) -> None:
        self.store.space_live_state["sp-sh201"]["is_occupied"] = False
        old = (utc_now() - timedelta(hours=5)).isoformat()
        res = main_mod.kiosk_engine.execute_kiosk_action(HOME, "sp-sh201", "QR_CHECK_IN", "late-1", None, old)
        self.assertTrue(res["result"]["outcome"]["skipped"])
        self.assertFalse(self.store.space_live_state["sp-sh201"]["is_occupied"])

    def test_access_points_in_one_room_are_added_up(self) -> None:
        self.store.organizations[HOME]["wifi_polling_enabled"] = True
        collector = main_mod.wifi_snmp_collector
        collector.upsert_ap_mapping(HOME, "CENTRAL_ADMIN", "AP-EAST-LH204-B", "sp-lh204")
        readings = [{"ap_id": "AP-EAST-LH204", "client_count": 95}, {"ap_id": "AP-EAST-LH204-B", "client_count": 0}]
        collector.ingest_ap_readings(HOME, {"readings": readings}, pre_authorized=True)
        self.assertEqual(self.store.space_live_state["sp-lh204"]["anon_device_count"], 95)
        self.assertTrue(self.store.space_live_state["sp-lh204"]["is_occupied"])

    def test_access_point_mappings_survive_a_restart(self) -> None:
        main_mod.wifi_snmp_collector.upsert_ap_mapping(HOME, "CENTRAL_ADMIN", "AP-NEW", "sp-sh201")
        main_mod.persistence.save_store(self.store)
        reloaded = OmniSpaceStore()
        main_mod.persistence.load_store(reloaded)
        self.assertEqual(reloaded.ap_mappings[HOME]["AP-NEW"], "sp-sh201")

    def test_overdue_ticket_escalates_step_by_step_and_stops(self) -> None:
        self.store.work_orders.clear()
        wo = main_mod.asset_wo_engine.create_work_order(HOME, "CENTRAL_ADMIN", "sp-lh204", "AC fault")
        now = utc_now()
        main_mod.sla_engine.attach_sla_to_work_order(HOME, wo["ticket_id"], created_at_override=now - timedelta(days=2))
        ticket = self.store.work_orders[wo["ticket_id"]]
        for minute in range(5):
            main_mod.sla_engine.run_sla_watchdog(HOME, now_override=now + timedelta(minutes=minute))
        self.assertEqual(ticket["escalation_level"], 1)
        for hour in range(1, 40):
            main_mod.sla_engine.run_sla_watchdog(HOME, now_override=now + timedelta(hours=hour))
        self.assertLessEqual(ticket["escalation_level"], len(self.store.shift_rosters[HOME]))

    def test_shifts_use_campus_time(self) -> None:
        ten_am_ist = datetime(2027, 1, 5, 4, 30, tzinfo=timezone.utc)
        self.assertEqual(ten_am_ist.astimezone(campus_timezone()).hour, 10)
        self.assertEqual(main_mod.sla_engine.get_on_duty_roster(HOME, at_time=ten_am_ist)["evaluated_hour_local"], 10)

    def test_serviced_equipment_stays_healthy(self) -> None:
        engine = AssetAndWorkOrderEngine(self.store, RBACEnforcer(self.store))
        asset = next(a for a in self.store.assets.values() if a["tenant_id"] == HOME)
        asset["cumulative_runtime_hrs"] = asset["maintenance_threshold_hrs"]
        self.store.space_live_state[asset["space_id"]].update(is_occupied=True, ghost_candidate=False)
        wo = engine.create_work_order(HOME, "CENTRAL_ADMIN", asset["space_id"], "service", asset["asset_id"])
        engine.resolve_work_order(HOME, "CENTRAL_ADMIN", wo["ticket_id"])
        engine.run_runtime_tick(HOME, 1)
        self.assertEqual(asset["health_status"], "HEALTHY")


class TestStartup(unittest.TestCase):
    def test_app_startup_really_starts_the_scheduler(self) -> None:
        scheduler = main_mod.background_scheduler

        async def boot() -> int:
            async with main_mod.lifespan(main_mod.app):
                return len(scheduler._tasks)

        with patch.object(scheduler, "enabled", True):
            self.assertEqual(asyncio.run(boot()), len(scheduler.jobs))
        self.assertEqual(scheduler._tasks, [])

    def test_unreachable_database_stops_the_app_instead_of_using_a_private_copy(self) -> None:
        with patch.dict(os.environ, {"ALLOW_SQLITE_FALLBACK": ""}), self.assertRaises(DatabaseUnavailableError):
            PersistenceManager(database_url="postgresql://x:y@127.0.0.1:1/none", pool_timeout=1, pool_min_size=1, pool_max_size=2)

    def test_production_cannot_start_with_login_off(self) -> None:
        from backend.config import OmniSpaceSettings, StartupSecurityError

        env = {"DEPLOY_MODE": "saas", "REQUIRE_AUTH": "false", "JWT_SECRET": "k" * 20 + "7Hq2" * 6, "CONNECTOR_API_KEY": "c0nn-7Hq2-9sKd-22Lm"}
        with self.assertRaisesRegex(StartupSecurityError, "REQUIRE_AUTH"):
            OmniSpaceSettings.from_env(env).validate_startup_security(strict=True)

    def test_no_personal_email_is_built_in(self) -> None:
        source = "".join(p.read_text(encoding="utf-8") for p in Path(main_mod.__file__).parent.rglob("*.py"))
        self.assertNotIn("@gmail.com", source)


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "set TEST_DATABASE_URL to test against PostgreSQL")
class TestPostgres(unittest.TestCase):
    def test_check_ins_reach_the_relational_tables(self) -> None:
        with patch.dict(os.environ, {"AUTO_INIT_SQL": "true"}):
            db = PersistenceManager(database_url=os.environ["TEST_DATABASE_URL"])
        self.assertEqual(db.backend, "neon_postgresql", db.last_error)
        live = OmniSpaceStore().space_live_state["sp-lh204"]
        db.upsert_space_live_state(HOME, "sp-lh204", live)
        with db.tenant_transaction(HOME) as cur:
            cur.execute("SELECT count(*) FROM public.space_live_state WHERE space_id = 'sp-lh204'")
            self.assertEqual(cur.fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()

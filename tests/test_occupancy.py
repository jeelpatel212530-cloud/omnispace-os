"""Sensor readings: added up per hour while they are saved, kept out of memory, and enough to answer from."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from backend.core import OmniSpaceStore, utc_now
from backend.engines import PredictiveRightSizingEngine, SpaceHoardingBroker
from backend.governance import GovernanceEngine
from backend.occupancy import HOURS_COLUMNS, KEEP_HOURS_DAYS, per_hour, usual_day
from backend.persistence import PersistenceManager

HOME = "horizon-univ"
IST = ZoneInfo("Asia/Kolkata")


def reading(when: datetime, devices: int, room: str = "sp-sh201", booked: bool = True) -> dict:
    return {"timestamp": when.isoformat(), "tenant_id": HOME, "space_id": room, "anon_device_count": devices, "booked": booked}


def open_store(tmp_path) -> tuple:
    db, store = PersistenceManager(database_url="", sqlite_path=str(tmp_path / "s.db")), OmniSpaceStore()
    GovernanceEngine(store)
    db.save_store(store)
    return db, store


def hours(db, room: str = "sp-sh201") -> list:
    with db.transaction_of(HOME) as session:
        rows = session.execute(f"SELECT {', '.join(HOURS_COLUMNS)} FROM omnispace_occupancy_hours WHERE space_id = ? ORDER BY day, hour", (room,))
        return [dict(zip(HOURS_COLUMNS, row, strict=True)) for row in rows.fetchall()]


def test_readings_are_added_up_by_the_clock_on_the_campus_wall() -> None:
    # 04:20 UTC is 09:50 in India, 04:40 UTC is 10:10: two different hours there, the same one in UTC.
    base = datetime(2026, 7, 6, 4, 20, tzinfo=timezone.utc)
    rows = [dict(zip(HOURS_COLUMNS, row, strict=True)) for row in per_hour([reading(base, 3), reading(base + timedelta(minutes=20), 0)], IST)]
    assert [(row["day"], row["hour"], row["readings"], row["booked_empty"]) for row in rows] == [("2026-07-06", 9, 1, 0), ("2026-07-06", 10, 1, 1)]


def test_later_readings_are_added_to_the_same_hour(tmp_path) -> None:
    db, store = open_store(tmp_path)
    at = utc_now().replace(minute=31, second=0)
    for devices, booked in ((5, True), (0, True), (9, False)):
        with db.change(store, HOME):
            store.occupancy_logs.append(reading(at, devices, booked=booked))
    [row] = hours(db)
    assert {k: row[k] for k in HOURS_COLUMNS[3:]} == {
        "readings": 3, "devices": 14, "booked": 2, "booked_empty": 1, "booked_devices": 5, "most_devices": 9}


def test_readings_are_not_kept_in_memory(tmp_path) -> None:
    db, store = open_store(tmp_path)
    with db.change(store, HOME):
        store.occupancy_logs.append(reading(utc_now(), 5))
        assert len(store.occupancy_logs) == 1
    assert store.occupancy_logs == []
    other = OmniSpaceStore()
    db.load_store(other)
    assert other.occupancy_logs == [] and hours(db)


def test_a_refused_change_adds_nothing(tmp_path) -> None:
    db, store = open_store(tmp_path)
    try:
        with db.change(store, HOME):
            store.occupancy_logs.append(reading(utc_now(), 5))
            raise ValueError
    except ValueError:
        pass
    assert hours(db) == []


def test_the_database_and_a_plain_store_give_the_same_answer(tmp_path) -> None:
    db, saved = open_store(tmp_path)
    plain = OmniSpaceStore()
    more = [reading(utc_now() - timedelta(days=d, minutes=7 * n), (d * n) % 4, booked=n % 5 > 0) for d in range(9) for n in range(40)]
    plain.occupancy_logs += more
    with db.change(saved, HOME):
        saved.occupancy_logs += more
    assert saved.usual_day(HOME) == plain.usual_day(HOME) != []
    for engine, call in ((SpaceHoardingBroker, "analyze_and_release"), (PredictiveRightSizingEngine, "generate_recommendations")):
        assert getattr(engine(saved), call)(HOME) == getattr(engine(plain), call)(HOME)


def test_a_day_counts_once_however_often_it_was_measured() -> None:
    morning = datetime(2026, 7, 6, 4, 35, tzinfo=timezone.utc)
    many = [reading(morning + timedelta(minutes=n % 20), 0) for n in range(50)]
    assert usual_day(per_hour(many, IST)) == [("sp-sh201", 10, 1, 1, 0.0)]


def test_one_bad_day_gives_no_advice() -> None:
    store = OmniSpaceStore()
    store.occupancy_logs = [reading(utc_now(), 0) for _ in range(100)]
    assert SpaceHoardingBroker(store).analyze_and_release(HOME)["overflow_pool"] == []
    assert not [r for r in PredictiveRightSizingEngine(store).generate_recommendations(HOME)["recommendations"] if "space_id" in r]


def test_hours_are_removed_after_more_than_a_year(tmp_path) -> None:
    db, store = open_store(tmp_path)
    with db.change(store, HOME):
        store.occupancy_logs += [reading(utc_now() - timedelta(days=d), 5) for d in (KEEP_HOURS_DAYS + 2, KEEP_HOURS_DAYS - 2, 0)]
    assert len(hours(db)) == 3
    db.tidy(store)
    assert len(hours(db)) == 2

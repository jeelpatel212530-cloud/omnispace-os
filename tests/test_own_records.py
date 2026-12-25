"""A request's own copy of a collection behaves like a plain dict, and never touches the shared records."""

import copy
import json

from backend.layout import OwnRecords, Records, _by_field

SHARED = {"a": {"tenant_id": "t", "n": 1, "tags": ["x"]}, "b": {"tenant_id": "t", "n": 2, "tags": []}, "c": {"tenant_id": "t", "n": 3, "tags": []}}


def both(change):
    """Do the same to an own copy and to a plain dict. Returns the saved rows after checking that all is as it should be."""
    shared, plain = copy.deepcopy(SHARED), copy.deepcopy(SHARED)
    own = OwnRecords(shared)
    assert change(own) == change(plain)
    assert shared == SHARED, "the shared records were changed"
    assert dict(own) == plain and list(own) == list(plain)
    rows = Records(_by_field).changes(shared, own)
    assert sorted(rows, key=str) == sorted(Records(_by_field).changes(SHARED, plain), key=str)
    return rows


def set_n(record, n=9):
    record["n"] = n


def test_only_the_changed_record_is_saved():
    assert both(lambda d: set_n(d["b"])) == [("t", "b", {"tenant_id": "t", "n": 9, "tags": []})]
    assert both(lambda d: [d["a"]["n"], d.get("b"), d.get("zz"), "c" in d, len(d), list(d.values())]) == []


def test_every_way_of_reaching_a_record_gives_a_private_one():
    for reach in (
        lambda d: d["a"], lambda d: d.get("a"), lambda d: next(iter(d.values())), lambda d: next(iter(d.items()))[1],
        lambda d: dict(d)["a"], lambda d: {**d}["a"], lambda d: d.setdefault("a", {}), lambda d: next(v for v in d.values() if v["n"] == 1),
    ):
        assert len(both(lambda d, reach=reach: (reach(d)["tags"].append("y"), set_n(reach(d)))[0])) == 1
    for reach in (lambda d: copy.deepcopy(d)["a"], lambda d: d.pop("a"), lambda d: json.loads(json.dumps(d))["a"]):
        both(lambda d, reach=reach: set_n(reach(d)))


def test_adding_and_removing():
    new = {"tenant_id": "t", "n": 7}
    assert both(lambda d: d.update({"y": dict(new), "z": dict(new)})) == [("t", "y", new), ("t", "z", new)]
    assert both(lambda d: d.__delitem__("b")) == [("t", "b", None)]
    assert both(lambda d: (d.pop("a")["n"], d.pop("zz", None))) == [("t", "a", None)]
    assert len(both(lambda d: d.clear())) == 3
    both(lambda d: d.popitem())
    both(lambda d: (d.pop("a"), d.__setitem__("a", dict(new)))[1])
    both(lambda d: (d.__setitem__("n", dict(new)), d.pop("n"))[1])


def test_the_loop_may_change_records_as_it_goes():
    def change(d):
        for record in d.values():
            record["n"] += 1
    assert len(both(change)) == 3


def test_json_and_comparison():
    own = OwnRecords(SHARED)
    assert json.loads(json.dumps(own)) == SHARED and own == SHARED
    assert "a" in repr(own)


class TestDaysOfTheTimetable:
    """class_ids() may offer too many classes, never too few, whatever happened to the timetable before."""

    @staticmethod
    def a_class(day: int, hours: float = 1, tenant: str = "t", hour: int = 23, zone: str = "+05:30") -> dict:
        from datetime import datetime, timedelta

        start = datetime.fromisoformat(f"2026-07-01T{hour:02d}:30:00{zone}") + timedelta(days=day)
        return {"tenant_id": tenant, "start_time": start.isoformat(), "end_time": (start + timedelta(hours=hours)).isoformat()}

    def test_the_days_follow_every_change(self):
        import random
        from datetime import datetime, timedelta, timezone

        from backend.layout import Timetable, _by_field, class_ids

        random.seed(4)
        table, data = Timetable(_by_field), Timetable.empty()
        everything: dict = {}
        for _ in range(60):
            rows = []
            for _ in range(random.randint(1, 6)):
                key = f"c{random.randint(0, 40)}"
                gone = key in everything and random.random() < 0.3
                record = None if gone else self.a_class(random.randint(0, 20), random.choice((1, 3, 30, 80)), random.choice("tu"), random.randint(0, 23), random.choice(("+05:30", "Z", "-08:00")))
                old = everything.pop(key, None)
                if old and (gone or old["tenant_id"] != record["tenant_id"]):
                    rows.append((old["tenant_id"], key, None))
                if record:
                    rows.append((record["tenant_id"], key, record))
                    everything[key] = record
            data = table.apply(data, rows)
            assert data == everything
            start = datetime(2026, 7, 1, tzinfo=timezone.utc) + timedelta(hours=random.randint(0, 500))
            for end in (start, start + timedelta(hours=24), start + timedelta(days=90)):
                offered = set(class_ids(data, "t", start, end))
                for key, c in everything.items():
                    begins, ends = (datetime.fromisoformat(c[k].replace("Z", "+00:00")) for k in ("start_time", "end_time"))
                    if c["tenant_id"] == "t" and begins <= end and ends >= start:
                        assert key in offered

    def test_a_request_sees_its_own_new_class_and_the_shared_one_is_protected(self):
        from datetime import datetime, timedelta, timezone

        import pytest

        from backend.layout import OwnRecords, Timetable, _by_field, class_ids

        shared = Timetable(_by_field).apply(Timetable.empty(), [("t", "a", self.a_class(0)), ("t", "b", self.a_class(9))])
        own = OwnRecords(shared)
        own["new"] = self.a_class(0)
        own["b"].update(self.a_class(0))
        now = datetime(2026, 7, 1, 18, tzinfo=timezone.utc)
        assert set(class_ids(own, "t", now, now + timedelta(hours=1))) == {"a", "b", "new"}
        with pytest.raises(TypeError):
            shared["x"] = {}

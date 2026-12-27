"""
Sensor readings added up per room and hour, in the institution's own time.

A campus with a reading per room every five minutes makes hundreds of thousands a day. Questions about
use over weeks do not need each of them, so they are added up while they are saved, in the same
transaction (backend/persistence.py). The hours are kept for more than a year, to compare a term with
the same term a year before; the single readings only as long as backend/layout.py says. Neither is
kept in memory.
"""

from __future__ import annotations

from datetime import datetime, timezone, tzinfo
from typing import Any, Dict, Iterable, List, Tuple

KEEP_HOURS_DAYS = 400
LOOK_BACK_DAYS = 56

# One row per institution, room, day and hour. `booked` counts the readings taken during a class.
KEY = ("space_id", "day", "hour")
SUMS = ("readings", "devices", "booked", "booked_empty", "booked_devices")
HOURS_COLUMNS = (*KEY, *SUMS, "most_devices")


def per_hour(entries: Iterable[Dict[str, Any]], zone: tzinfo) -> List[Tuple[Any, ...]]:
    """Single readings as rows of HOURS_COLUMNS."""
    hours: Dict[Tuple[str, str, int], List[int]] = {}
    for entry in entries:
        if not entry.get("space_id"):
            continue
        try:
            when = datetime.fromisoformat(str(entry["timestamp"]).replace("Z", "+00:00"))
        except (KeyError, ValueError):
            when = datetime.now(timezone.utc)
        local = (when if when.tzinfo else when.replace(tzinfo=timezone.utc)).astimezone(zone)
        devices, booked = int(entry.get("anon_device_count") or 0), bool(entry.get("booked"))
        row = hours.setdefault((entry["space_id"], local.date().isoformat(), local.hour), [0] * 6)
        for n, add in enumerate((1, devices, booked, booked and devices == 0, devices if booked else 0)):
            row[n] += int(add)
        row[5] = max(row[5], devices)
    return [(*key, *row) for key, row in hours.items()]


# How each room is used at each hour of the day. Only hours with a class count, and a day counts once
# however many readings it has: `days` with a class, and `empty_days` on which no reading during the
# class saw a single device. usual_day() is the same for a store without a database.
USUAL_DAY = (
    "SELECT space_id, hour, COUNT(*), SUM(CASE WHEN booked_empty = booked THEN 1 ELSE 0 END), AVG(1.0 * booked_devices / booked) "
    "FROM omnispace_occupancy_hours WHERE tenant_id = ? AND day >= ? AND booked > 0 GROUP BY space_id, hour ORDER BY space_id, hour"
)
# Per day: hours of rooms in which a class was booked while a sensor watched, and in how many of them it saw nobody.
BOOKED_AND_EMPTY = (
    "SELECT day, COUNT(*), SUM(CASE WHEN booked_empty = booked THEN 1 ELSE 0 END) FROM omnispace_occupancy_hours "
    "WHERE tenant_id = ? AND day >= ? AND booked > 0 GROUP BY day ORDER BY day"
)
USUAL_DAY_COLUMNS = ("space_id", "hour", "days", "empty_days", "devices")


def usual_day(rows: Iterable[Tuple[Any, ...]]) -> List[Tuple[Any, ...]]:
    usual: Dict[Tuple[str, int], List[float]] = {}
    for space_id, _day, hour, _readings, _devices, booked, booked_empty, booked_devices, _most in rows:
        if booked:
            found = usual.setdefault((space_id, hour), [0, 0, 0.0])
            for n, add in enumerate((1, booked_empty == booked, booked_devices / booked)):
                found[n] += add
    return [(*key, days, empty, round(devices / days, 2)) for key, (days, empty, devices) in sorted(usual.items())]

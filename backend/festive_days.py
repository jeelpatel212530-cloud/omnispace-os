"""
When festivals are, with where each date comes from. Only what was read in a source stands here; nothing is worked out by this program.

Many festivals follow the moon, so their day in the ordinary calendar is another one each year, and a town may keep it a day earlier or
later than the next. So every date here is a suggestion that an institution can change, and it is told which ones are certain.
A new year: add the dates to DAYS, with the source, and the year to YEARS. A date on which the sources differ by more than a day stays out.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

READ_ON = "2026-12-30"
SOURCES = {
    "fixed": ("The same day every year", ""),
    "india": ("Holidays of the Government of India for its offices in Delhi, order 12/2/2023-JCA of 16 July 2026", "https://www.staffnews.in/2026/07/list-of-holidays-for-the-year-2027-gazetted.html"),
    "hongkong": ("Statutory holidays of the Hong Kong Labour Department", "https://www.labour.gov.hk/eng/news/latest_holidays2027.htm"),
    "toronto": ("Calendar of observances of Toronto Metropolitan University", "https://www.torontomu.ca/humanrights/religious-indigenous-and-spiritual-observances/2027-calendar/"),
    "two": ("The calendars of the University of Vermont and of the Universities of Wisconsin", "https://www.uvm.edu/d10-files/documents/2026-08/UVM-INTERFAITH-CALENDAR-Multiyear-2026-30.pdf"),
}
YEARS = (2027, 2028)


class Day(NamedTuple):
    key: str
    name: str
    scene: str  # of frontend/festive_draw.js
    fixed: str = ""  # "MM-DD" or "MM-DD/MM-DD", the same every year
    dates: Dict[int, Tuple[str, str]] = {}  # year -> ("MM-DD" or "MM-DD/MM-DD", source)
    off: bool = False  # a holiday of the government offices in India
    before: int = 0  # so many days earlier the animation begins, if nobody says something else
    after: int = 0
    note: str = ""


MOON = "It follows the sighting of the moon and can be a day earlier or later."
DAYS: Tuple[Day, ...] = (
    Day("new-year", "New Year", "newyear", "01-01", before=1, after=1),
    Day("kites", "Uttarayan and Makar Sankranti", "kites", "01-14/01-15", before=1),
    Day("pongal", "Pongal", "harvest", dates={2027: ("01-15", "india")}, before=1, after=1),
    Day("republic-day", "Republic Day (India)", "national", "01-26", off=True, before=1),
    Day("lunar-new-year", "Lunar New Year", "lanterns", dates={2027: ("02-06", "hongkong"), 2028: ("01-26", "two")}, before=2, after=3),
    Day("ramadan", "Ramadan", "moon", dates={2027: ("02-08/03-09", "toronto"), 2028: ("01-28/02-25", "two")}, note=MOON),
    Day("eid-al-fitr", "Eid al-Fitr", "moon", dates={2027: ("03-10", "india"), 2028: ("02-26", "two")}, off=True, before=1, after=1, note=MOON),
    Day("nowruz", "Nowruz", "sprouts", dates={2027: ("03-20", "toronto")}, before=2, after=2, note="Parsis in India keep their new year in August."),
    Day("holi", "Holi", "holi", dates={2027: ("03-22/03-23", "india"), 2028: ("03-10/03-11", "two")}, off=True, before=1, note="The evening before is Holika Dahan. In parts of India the colours come on the first of the two days."),
    Day("easter", "Easter", "eggs", dates={2027: ("03-28", "india"), 2028: ("04-16", "two")}, before=3, after=1),
    Day("vaisakhi", "Vaisakhi, Vishu and Bihu", "harvest", dates={2027: ("04-14/04-15", "india"), 2028: ("04-13/04-14", "two")}, before=1),
    Day("mahavir-jayanti", "Mahavir Jayanti", "lotus", dates={2027: ("04-19", "india")}, off=True, before=1),
    Day("eid-al-adha", "Eid al-Adha", "moon", dates={2027: ("05-17", "india"), 2028: ("05-05", "two")}, off=True, before=1, after=1, note=MOON),
    Day("buddha-purnima", "Buddha Purnima and Vesak", "lotus", dates={2027: ("05-20", "india"), 2028: ("05-08/05-09", "two")}, off=True, before=1),
    Day("independence-day", "Independence Day (India)", "national", "08-15", off=True, before=2),
    Day("janmashtami", "Janmashtami", "feathers", dates={2027: ("08-25", "india"), 2028: ("08-12/08-13", "two")}, off=True, before=1),
    Day("ganesh-chaturthi", "Ganesh Chaturthi", "drums", dates={2027: ("09-04", "india"), 2028: ("08-23", "two")}, before=1, after=10, note="Many keep it for ten days."),
    Day("onam", "Onam", "boats", dates={2027: ("09-12", "india")}, before=3, after=1),
    Day("mid-autumn", "Mid-Autumn Festival", "fullmoon", dates={2027: ("09-15", "hongkong")}, before=2),
    Day("navratri", "Navratri and Durga Puja", "dance", dates={2027: ("09-30/10-09", "toronto"), 2028: ("09-19/09-27", "two")}, note="The last day is Dussehra."),
    Day("dussehra", "Dussehra", "dance", dates={2027: ("10-09", "india")}, off=True),
    Day("gandhi-jayanti", "Gandhi Jayanti", "", "10-02", off=True),
    Day("diwali", "Diwali", "diwali", dates={2027: ("10-29", "india"), 2028: ("10-17", "two")}, off=True, before=3, after=2),
    Day("guru-nanak-jayanti", "Guru Nanak Jayanti", "river", dates={2027: ("11-14", "india")}, off=True, before=1),
    Day("hanukkah", "Hanukkah", "candles", dates={2027: ("12-24/01-01", "toronto"), 2028: ("12-12/12-20", "two")}, note="It begins in the evening of the first day."),
    Day("christmas", "Christmas", "christmas", "12-25", off=True, before=10, after=1),
    # seasons. In the south of the world they are half a year later: see around()
    Day("winter", "Winter", "winter", "12-01/02-28"),
    Day("spring", "Spring", "spring", "03-01/05-31"),
    Day("summer", "Summer", "summer", "06-01/08-31"),
    Day("autumn", "Autumn", "autumn", "09-01/11-30"),
    Day("monsoon", "Rainy season", "monsoon", "06-01/09-30", note="The south-west monsoon in India, as its weather service counts it."),
)
BY_KEY = {d.key: d for d in DAYS}
SEASONS = ("winter", "spring", "summer", "autumn", "monsoon")
SOUTH = ("Australia/", "Antarctica/", "Pacific/Auckland", "Africa/Johannesburg", "Africa/Maputo", "Africa/Harare", "Africa/Gaborone", "Africa/Windhoek", "America/Argentina/", "America/Buenos_Aires", "America/Santiago", "America/Montevideo", "America/Sao_Paulo", "America/Asuncion", "Indian/Mauritius")


def _span(year: int, text: str) -> Tuple[date, date]:
    first, _, last = text.partition("/")
    begin = date.fromisoformat(f"{year}-{first}")
    end = date.fromisoformat(f"{year}-{last or first}")
    return begin, end if end >= begin else end.replace(year=year + 1)


def on(key: str, year: int, zone: str = "") -> Optional[Dict[str, Any]]:
    """The day in the year in which it begins, or None if no checked date is known."""
    d = BY_KEY[key]
    text, source = (d.fixed, "fixed") if d.fixed else d.dates.get(year, ("", ""))
    if not text:
        return None
    if key in SEASONS and key != "monsoon" and zone.startswith(SOUTH):
        text = {"winter": "06-01/08-31", "spring": "09-01/11-30", "summer": "12-01/02-28", "autumn": "03-01/05-31"}[key]
    first, last = _span(year, text)
    return {
        "key": key, "name": d.name, "scene": d.scene, "first_day": first.isoformat(), "last_day": last.isoformat(), "off": d.off, "before": d.before, "after": d.after, "note": d.note,
        "source": SOURCES[source][0], "source_url": SOURCES[source][1], "certain": source in ("fixed", "india", "hongkong") and not d.note.startswith(MOON), "season": key in SEASONS, "yearly": bool(d.fixed),
    }


def around(begin: date, end: date, zone: str = "") -> List[Dict[str, Any]]:
    """Everything known between two days, by date."""
    found = [day for d in DAYS for year in range(begin.year - 1, end.year + 1) if (day := on(d.key, year, zone))]
    return sorted((d for d in found if d["last_day"] >= begin.isoformat() and d["first_day"] <= end.isoformat()), key=lambda d: (d["first_day"], d["name"]))


def known_until() -> date:
    """After this day there are no checked dates for festivals that move."""
    return date(max(YEARS), 12, 31)


def shown_around(day: Dict[str, Any]) -> Tuple[str, str]:
    """From when to when its animation runs, if nobody says something else."""
    return ((date.fromisoformat(day["first_day"]) - timedelta(days=day["before"])).isoformat(), (date.fromisoformat(day["last_day"]) + timedelta(days=day["after"])).isoformat())

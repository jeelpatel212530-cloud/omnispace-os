"""
Animations for festivals, seasons and an institution's own days: which one runs, from when to when, where, and with which words.

The drawings are in frontend/festive/, one file for each, and are drawn by each person's own device; the server only says what is on. Nothing runs before the
admin of an institution has chosen it. A run has days of its own, or it follows an entry of the year calendar (backend/year.py): then it moves
with the entry and goes with it. The platform owner chooses for the sign-in page in the same way, under the id PLATFORM.

What an institution makes itself is a list of choices, colours, words and small pictures. There is no place in it for a program: every choice is
one of the lists below, a colour is six digits, and a picture is only taken if it is a PNG, JPEG or WebP of the size it claims.
"""

from __future__ import annotations

import base64
import re
import struct
import uuid
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Mapping, Optional, Tuple

from backend import festive_days
from backend.core import OmniSpaceStore, TenantIsolationError, campus_timezone, campus_timezone_name, iso_now, utc_now
from backend.institution_parts import PICTURES
from backend.layout import PLATFORM
from backend.pictures import _size

# Which drawing fits a day with such a name. Their names for people are in frontend/festive_draw.js. A test compares the two.
SCENES: Dict[str, str] = {
    "diwali": r"diwali|deepavali|dipavali|festival of lights", "holi": r"\bholi\b|dhuleti|dol ?yatra", "kites": r"uttarayan|sankranti|kite", "dance": r"navra(?:t|tr)i|garba|durga|dussehra|dasara|vijaya ?dashami",
    "drums": r"ganesh|vinayak", "feathers": r"janmashtami|krishna", "boats": r"onam", "moon": r"\be?id\b|ramadan|ramzan|bakrid|zuha|milad", "christmas": r"christmas|x-?mas|nativity", "eggs": r"easter",
    "harvest": r"pongal|vaisakhi|baisakhi|bihu|vishu|lohri|harvest|thanksgiving", "river": r"guru ?nanak|gur ?purab|dev deepavali|loy krathong|chhath", "lotus": r"buddha|vesak|mahavir|paryushan", "candles": r"hanukk?ah|chanukah",
    "lanterns": r"lunar new year|chinese new year|spring festival|\btet\b|seollal", "fullmoon": r"mid-?autumn|chuseok|moon festival", "sprouts": r"nowruz|navroz|persian new year", "newyear": r"new year",
    "national": r"republic day|independence|national day|constitution day|liberation|statehood", "winter": r"winter", "spring": r"spring", "summer": r"summer", "monsoon": r"monsoon|rain", "autumn": r"autumn|\bfall\b",
    "stage": r"annual (?:function|day|event|gathering)|farewell|talent|drama|theatre|gala|show\b|prize|award", "sports": r"sport|athletic|marathon|tournament|cricket|football|games|\bmatch\b", "tech": r"tech|hackathon|robot|coding|science (?:fair|day)|innovation|engineer",
    "music": r"cultural|music|concert|dance|choir|festival\b", "caps": r"convocation|graduation|commencement|degree", "house": r"found(?:ing|ation|er)|jubilee|anniversary|alumni|reunion|inauguration",
    "welcome": r"welcome|orientation|fresh|induction|open day|admission", "talks": r"conference|seminar|symposium|workshop|exhibition|book|lecture|summit|expo|meeting",
}
SHAPES = ("dot", "snowflake", "petal", "leaf", "drop", "star", "heart", "confetti", "balloon", "kite", "lantern", "lamp", "marigold", "flower", "lotus", "note", "cap", "ball", "bulb", "egg", "feather", "plane", "book", "trophy")
EDGES = ("none", "marigolds", "bunting", "lights", "lamps", "hills", "houses")
MOVES = ("fall", "rise", "float", "cross", "hang")
AMOUNTS, SIZES = ("few", "some", "many"), ("small", "middle", "large")
SHOWN_IN = ("strip", "behind", "doors")
BY_EVENING = {"dance": "navratri", "candles": "hanukkah"}  # drawings with something of its own for each evening, and the entry of festive_days that says when the first one is

PICTURE_BYTES, PICTURE_SIDE, PICTURES_EACH = 40_000, 512, 4
MOST_RUNS, MOST_OWN, LONGEST = 80, 20, 190  # days
AHEAD = 8  # days that a screen hears of in advance, because a tablet at a door is never opened anew


# ---- checking what somebody sends ----------------------------------------------------------------------------------------------------
def _words(text: Any, most: int) -> str:
    return " ".join(re.sub(r"[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]", " ", str(text or "")).split())[:most]


def _colours(colours: Any, most: int) -> List[str]:
    found = [str(c).strip().lower() for c in colours or []][:most]
    if not all(re.fullmatch(r"#[0-9a-f]{6}", c) for c in found):
        raise ValueError("Write a colour like #ff9f1c.")
    return found


def _one_of(value: Any, choices: Tuple[str, ...], what: str) -> str:
    if value not in choices:
        raise ValueError(f"Choose {what} from the list.")
    return str(value)


def _nights(text: Any) -> str:
    """Navratri follows the moon: in some years one norta lasts two days, or two fall on one day."""
    if text and not re.fullmatch(r"long-[1-9]|short-[1-8]", str(text)):
        raise ValueError("Choose from the list how the nortas fall on the days.")
    return str(text or "")


def _day(text: Any) -> date:
    try:
        return date.fromisoformat(str(text))
    except ValueError:
        raise ValueError(f"'{_words(text, 30)}' is not a date. Write it like 2027-01-14.") from None


def checked_picture(data: Any) -> str:
    """A small PNG, JPEG or WebP. No SVG, because that can hold a program, and no picture that claims to be enormous."""
    found = re.fullmatch(r"data:(image/(?:png|jpeg|webp));base64,([A-Za-z0-9+/]+={0,2})", str(data or ""))
    if not found:
        raise ValueError("A picture must be a PNG, JPEG or WebP.")
    try:
        content = base64.b64decode(found[2], validate=True)
        if len(content) > PICTURE_BYTES:
            raise ValueError(f"A picture can have {PICTURE_BYTES // 1000} KB at most.")
        if not content.startswith(PICTURES[found[1]]) or found[1] == "image/webp" and content[8:12] != b"WEBP":
            raise ValueError("This file is not the picture it says it is.")
        width, height = _size(content, found[1][6:])
    except (struct.error, IndexError, base64.binascii.Error) as exc:  # type: ignore[attr-defined]
        raise ValueError("This picture could not be read.") from exc
    if not 1 <= width <= PICTURE_SIDE or not 1 <= height <= PICTURE_SIDE:
        raise ValueError(f"A picture can be {PICTURE_SIDE} by {PICTURE_SIDE} points at most.")
    return str(data)


def fitting(name: str) -> str:
    """The drawing that fits a day with this name, '' if none does."""
    return next((key for key, words in SCENES.items() if re.search(words, name, re.IGNORECASE)), "")


class Festive:
    def __init__(self, store: OmniSpaceStore) -> None:
        self.store = store

    # ---- reading -------------------------------------------------------------------------------------------------------------------
    def _org(self, tenant_id: str) -> Dict[str, Any]:
        return {} if tenant_id == PLATFORM else self.store._assert_tenant(tenant_id)

    def _runs(self, tenant_id: str) -> List[Dict[str, Any]]:
        return list(self.store.festive.get(tenant_id, {}).get("runs", []))

    def _keep(self, tenant_id: str, runs: List[Dict[str, Any]]) -> None:
        self.store.festive[tenant_id] = {"runs": sorted(runs, key=lambda r: (r["first_day"], r["run_id"]))}

    def _own(self, tenant_id: str) -> Dict[str, Dict[str, Any]]:
        return {k: r for k, r in self.store.festive_own.items() if r["tenant_id"] == tenant_id}

    def entries(self, tenant_id: str) -> Dict[str, Dict[str, Any]]:
        """What a run can follow: holidays, vacations, extra working days and events of the year calendar."""
        org = self._org(tenant_id)
        events = self.store.year_events.get(tenant_id, {}).get("events", [])
        return {e["day_id"]: e for e in (*org.get("days_off", []), *org.get("work_days", []), *events)}

    def today(self, tenant_id: str) -> date:
        return utc_now().astimezone(campus_timezone(self._org(tenant_id))).date()

    def days_of(self, run: Mapping[str, Any], entries: Mapping[str, Dict[str, Any]], near: date) -> Optional[Tuple[date, date]]:
        """From when to when it runs: this time or the next, for one that comes every year. None if its entry is gone."""
        if run["entry"]:
            entry = entries.get(run["entry"])
            if entry is None:
                return None
            return date.fromisoformat(entry["first_day"]) - timedelta(days=run["before"]), date.fromisoformat(entry["last_day"]) + timedelta(days=run["after"])
        first, last = date.fromisoformat(run["first_day"]), date.fromisoformat(run["last_day"])
        if run["yearly"]:
            long = last - first
            for year in range(max(first.year, near.year - 1), max(first.year, near.year) + 2):
                begin = first.replace(year=year, day=28) if (first.month, first.day) == (2, 29) and not _leap(year) else first.replace(year=year)
                if begin + long >= near:
                    return begin, begin + long
        return first, last

    def shown(self, tenant_id: str, doors: bool = False) -> Dict[str, Any]:
        """For the screens: what runs now or begins within the next days, the one that is shown first. A run of a few days counts more than one of a season."""
        today, entries, found = self.today(tenant_id), self.entries(tenant_id), []
        for run in self._runs(tenant_id):
            days = self.days_of(run, entries, today) if run["on"] else None
            if days is None or days[1] < today or days[0] > today + timedelta(days=AHEAD) or not (run["doors"] if doors else run["strip"] or run["behind"]):
                continue
            entry = entries.get(run["entry"], {})
            item = {k: run[k] for k in ("run_id", "scene", "own", "words", "colours", "strip", "behind")}
            item.update(first_day=days[0].isoformat(), last_day=days[1].isoformat(), words=run["words"] or str(entry.get("name", "")), opening=run.get("opening", True))
            if run["scene"] in BY_EVENING:
                item.update(nights=run.get("nights", ""), nights_from=self._first_evening(tenant_id, BY_EVENING[run["scene"]], entry or item))
            if run["entry"]:
                item["event"] = {k: entry.get(k, "") for k in ("first_day", "last_day", "start", "end", "place")}
            if run["own"]:
                item["own_version"] = self.store.festive_own[run["own"]]["changed_at"]
            found.append((days[1] - days[0], item["first_day"], item))
        found.sort(key=lambda f: f[:2])
        return {"zone": campus_timezone_name(self._org(tenant_id)), "runs": [item for _, _, item in found]}

    def _first_evening(self, tenant_id: str, key: str, shown: Mapping[str, Any]) -> str:
        """The day of the first norta, or of the first light. What the institution has in its own calendar counts, if it is about as long as the feast; then the list with checked dates."""
        first, last = date.fromisoformat(shown["first_day"]), date.fromisoformat(shown["last_day"])
        if 7 <= (last - first).days <= 10:
            return first.isoformat()
        for year in range(first.year - 1, last.year + 1):
            known = festive_days.on(key, year, campus_timezone_name(self._org(tenant_id)))
            if known and known["first_day"] <= last.isoformat() and first.isoformat() <= known["last_day"]:
                return str(known["first_day"])
        return ""

    def own(self, tenant_id: str, own_id: str) -> Dict[str, Any]:
        record = self.store.festive_own.get(own_id)
        if record is None or record["tenant_id"] != tenant_id:
            raise TenantIsolationError("This animation is not there any more.")
        return {k: v for k, v in record.items() if k != "tenant_id"}

    def everything(self, tenant_id: str) -> Dict[str, Any]:
        """For whoever decides: all runs with their days, the own animations, and what the coming year suggests."""
        today, entries, zone = self.today(tenant_id), self.entries(tenant_id), campus_timezone_name(self._org(tenant_id))
        runs = []
        for run in self._runs(tenant_id):
            days = self.days_of(run, entries, today)
            if days:
                runs.append({**run, "first_day": days[0].isoformat(), "last_day": days[1].isoformat(), "name": entries.get(run["entry"], {}).get("name", ""), "over": days[1] < today, "now": days[0] <= today <= days[1]})
        ideas = [{**d, "from": begin, "until": end} for d in festive_days.around(today, today + timedelta(days=365), zone) if d["scene"] for begin, end in [festive_days.shown_around(d)]]
        return {"today": today.isoformat(), "zone": zone, "runs": runs, "own": [self.own(tenant_id, k) for k in self._own(tenant_id)], "ideas": ideas, "read_on": festive_days.READ_ON,
                "entries": [{**{k: e.get(k, "") for k in ("day_id", "name", "first_day", "last_day")}, "scene": fitting(e["name"])} for e in sorted(entries.values(), key=lambda e: e["first_day"]) if e["last_day"] >= today.isoformat()]}

    # ---- changing. Who may is decided in backend/routers/festive.py -----------------------------------------------------------------------------
    def save(self, tenant_id: str, asked: Mapping[str, Any], run_id: str = "") -> Dict[str, Any]:
        """A new run, or `run_id` changed."""
        runs = self._runs(tenant_id)
        if run_id and all(r["run_id"] != run_id for r in runs):
            raise TenantIsolationError("This animation is not on the list any more.")
        if not run_id and len(runs) >= MOST_RUNS:
            raise ValueError(f"There can be {MOST_RUNS} animations on the list at most. Take older ones off.")
        run: Dict[str, Any] = {
            "run_id": run_id or f"run-{uuid.uuid4().hex[:8]}", "scene": "", "own": "", "entry": "", "before": 0, "after": 0, "yearly": False,
            "words": _words(asked.get("words"), 80), "colours": _colours(asked.get("colours"), 6), "on": bool(asked.get("on", True)), "opening": bool(asked.get("opening", True)), "nights": _nights(asked.get("nights")), **{k: bool(asked.get(k)) for k in SHOWN_IN}}
        if not any(run[k] for k in SHOWN_IN):
            raise ValueError("Choose at least one place where it is shown.")
        if asked.get("own"):
            run["own"] = self.own(tenant_id, str(asked["own"]))["own_id"]
        else:
            run["scene"] = _one_of(asked.get("scene"), tuple(SCENES), "an animation")
        if asked.get("entry"):
            entry = self.entries(tenant_id).get(str(asked["entry"]))
            if entry is None:
                raise TenantIsolationError("This day is not in the calendar any more.")
            before, after = int(asked.get("before") or 0), int(asked.get("after") or 0)
            if not (0 <= before <= 30 and 0 <= after <= 30):
                raise ValueError("It can begin 30 days earlier and end 30 days later at most.")
            run.update(entry=entry["day_id"], before=before, after=after, first_day=entry["first_day"], last_day=entry["last_day"])
            runs = [r for r in runs if r["entry"] != entry["day_id"] or r["run_id"] == run_id]  # an entry has one animation
        else:
            first, last = _day(asked.get("first_day")), _day(asked.get("last_day") or asked.get("first_day"))
            if last < first:
                raise ValueError("The last day is before the first day.")
            if last - first >= timedelta(days=LONGEST):
                raise ValueError(f"One animation can run for {LONGEST} days at most.")
            run.update(first_day=first.isoformat(), last_day=last.isoformat(), yearly=bool(asked.get("yearly")))
            if not run["yearly"] and last < self.today(tenant_id):
                raise ValueError("These days are over already.")
        self._keep(tenant_id, [*(r for r in runs if r["run_id"] != run["run_id"]), run])
        return run

    def switch(self, tenant_id: str, run_id: str, on: bool) -> None:
        runs = self._runs(tenant_id)
        if all(r["run_id"] != run_id for r in runs):
            raise TenantIsolationError("This animation is not on the list any more.")
        self._keep(tenant_id, [{**r, "on": on} if r["run_id"] == run_id else r for r in runs])

    def remove(self, tenant_id: str, run_id: str) -> None:
        self._keep(tenant_id, [r for r in self._runs(tenant_id) if r["run_id"] != run_id])

    def forget_entry(self, tenant_id: str, day_id: str) -> None:
        """An entry of the calendar was taken off: its animation goes too."""
        if any(r["entry"] == day_id for r in self._runs(tenant_id)):
            self._keep(tenant_id, [r for r in self._runs(tenant_id) if r["entry"] != day_id])

    def save_own(self, tenant_id: str, asked: Mapping[str, Any], own_id: str = "") -> Dict[str, Any]:
        """An animation of the institution's own: only choices from the lists, colours, words and small pictures."""
        old = self.own(tenant_id, own_id) if own_id else {}
        if not own_id and len(self._own(tenant_id)) >= MOST_OWN:
            raise ValueError(f"There can be {MOST_OWN} animations of your own at most.")
        name = _words(asked.get("name"), 60)
        if not name:
            raise ValueError("Give it a name.")
        kept = [p["data"] for p in old.get("pictures", [])]
        pictures = [kept[p] if isinstance(p, int) and 0 <= p < len(kept) else checked_picture(p) for p in list(asked.get("pictures") or [])[:PICTURES_EACH + 1]]
        if len(pictures) > PICTURES_EACH:
            raise ValueError(f"There can be {PICTURES_EACH} pictures at most.")
        shapes = [_one_of(s, SHAPES, "a drawing") for s in list(asked.get("shapes") or [])[:6]]
        edge = _one_of(asked.get("edge") or "none", EDGES, "what is at the edge")
        if not pictures and not shapes and edge == "none":
            raise ValueError("Choose at least one drawing or picture, or something for the edge.")
        record = {
            "own_id": own_id or f"own-{uuid.uuid4().hex[:8]}", "tenant_id": tenant_id, "name": name, "sky": _colours(asked.get("sky"), 2) or ["#14203c", "#24406b"], "colours": _colours(asked.get("colours"), 6),
            "shapes": shapes, "pictures": [{"data": p} for p in pictures], "edge": edge, "move": _one_of(asked.get("move") or "fall", MOVES, "how it moves"),
            "amount": _one_of(asked.get("amount") or "some", AMOUNTS, "how many"), "size": _one_of(asked.get("size") or "middle", SIZES, "how large"), "changed_at": iso_now()}
        self.store.festive_own[record["own_id"]] = record
        return self.own(tenant_id, record["own_id"])

    def remove_own(self, tenant_id: str, own_id: str) -> int:
        """Gives how many runs went with it."""
        self.own(tenant_id, own_id)
        runs = self._runs(tenant_id)
        left = [r for r in runs if r["own"] != own_id]
        self._keep(tenant_id, left)
        del self.store.festive_own[own_id]
        return len(runs) - len(left)


def _leap(year: int) -> bool:
    return (datetime(year, 3, 1) - timedelta(days=1)).day == 29

"""Animations for festivals, seasons and own events: who chooses them, when they run, and that nothing an institution adds can be a program."""

import base64
import json
import re
import shutil
import struct
import subprocess
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

from backend import deps, festive, festive_days
from backend.core import utc_now
from tests.campus_case import COLLEGE, CampusCase
from tests.test_csv_timetable import IST

SHOW, SITE = f"/api/v1/animations/{COLLEGE}", "/api/v1/site-animations"
PAGES = Path(__file__).resolve().parent.parent / "frontend"
NODE = shutil.which("node")


def png(width: int = 64, height: int = 64, more: bytes = b"") -> str:
    return "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sII", 13, b"IHDR", width, height) + b"\x08\x06\0\0\0" + more).decode()


class FestiveCase(CampusCase):
    def setUp(self) -> None:
        super().setUp()
        for name in ("festive", "festive_own", "year_events"):
            self.addCleanup(getattr(self.store, name).clear)
        self.today = utc_now().astimezone(IST).date()

    def ask(self, method: str, path: str, body: dict | None = None, who: dict | None = None, status: int = 200) -> dict:
        res = self.call(method, path, self.admin if who is None else who, body)
        self.assertEqual(res.status_code, status, res.text)
        return res.json()

    def run_it(self, first: int = 0, last: int = 0, base: str = SHOW, status: int = 200, who: dict | None = None, **more) -> dict:
        body = {"scene": "diwali", "strip": True, "first_day": str(self.today + timedelta(days=first)), "last_day": str(self.today + timedelta(days=last)), **more}
        return self.ask("POST", f"{base}/runs", body, who, status)

    def on_screen(self, who: dict | None = None) -> list:
        return self.ask("GET", SHOW, who=who or self.student)["runs"]


class TestWhatRuns(FestiveCase):
    def test_nothing_before_the_admin_chooses(self) -> None:
        self.assertEqual(self.on_screen(), [])
        self.assertTrue(self.ask("GET", f"{SHOW}/all")["ideas"])  # only ideas

    def test_today_and_the_days_ahead(self) -> None:
        self.run_it(-1, 1, words="Happy Diwali", colours=["#FF9F1C"])
        self.run_it(3, 5, scene="holi")
        self.run_it(20, 22, scene="eggs")
        runs = self.on_screen()
        self.assertEqual([(r["scene"], r["words"], r["colours"]) for r in runs], [("diwali", "Happy Diwali", ["#ff9f1c"]), ("holi", "", [])])
        self.assertNotIn("run_id", {k for r in runs for k in r} - {"run_id"})

    def test_a_feast_counts_more_than_a_season(self) -> None:
        self.run_it(-30, 60, scene="winter")
        self.run_it(0, 0, scene="christmas")
        self.assertEqual([r["scene"] for r in self.on_screen()], ["christmas", "winter"])

    def test_off_and_on_again_changed_and_removed(self) -> None:
        run = self.run_it(words="Happy Diwali")["run_id"]
        self.ask("PATCH", f"{SHOW}/runs/{run}", {"on": False})
        self.assertEqual(self.on_screen(), [])
        self.ask("PATCH", f"{SHOW}/runs/{run}", {"on": True})
        self.ask("PUT", f"{SHOW}/runs/{run}", {"scene": "holi", "strip": True, "first_day": str(self.today)})
        self.assertEqual([r["scene"] for r in self.on_screen()], ["holi"])
        self.ask("DELETE", f"{SHOW}/runs/{run}")
        self.assertEqual(self.on_screen(), [])

    def test_every_year_again(self) -> None:
        engine = deps.festive
        run = {"entry": "", "first_day": "2026-12-30", "last_day": "2027-01-02", "yearly": True}
        for near, begins in (("2026-12-31", "2026-12-30"), ("2027-01-02", "2026-12-30"), ("2027-01-03", "2027-12-30"), ("2030-01-01", "2029-12-30"), ("2020-01-01", "2026-12-30")):
            days = engine.days_of(run, {}, date.fromisoformat(near))
            self.assertEqual(str(days[0]) if days else "", begins, near)
        leap = {"entry": "", "first_day": "2028-02-29", "last_day": "2028-02-29", "yearly": True}
        self.assertEqual(engine.days_of(leap, {}, date(2029, 1, 1)), (date(2029, 2, 28), date(2029, 2, 28)))

    def test_each_institution_has_its_own_clock(self) -> None:
        self.run_it()
        self.store.organizations[COLLEGE]["timezone"] = "Pacific/Kiritimati"  # up to a day ahead of India
        there = deps.festive.today(COLLEGE)
        self.assertEqual(self.ask("GET", SHOW)["zone"], "Pacific/Kiritimati")
        self.assertGreaterEqual(there, self.today)

    def test_a_season_in_the_south(self) -> None:
        self.store.organizations[COLLEGE]["timezone"] = "Australia/Sydney"
        ideas = {i["key"]: i["first_day"][5:] for i in self.ask("GET", f"{SHOW}/all")["ideas"]}
        self.assertEqual(ideas["winter"], "06-01")

    def test_only_at_the_doors(self) -> None:
        self.run_it(doors=True, strip=False)
        self.assertEqual(self.on_screen(), [])
        self.assertEqual(len(deps.festive.shown(COLLEGE, doors=True)["runs"]), 1)

    def test_what_is_refused(self) -> None:
        far = str(self.today + timedelta(days=400))
        for body, words in (({"scene": "<script>"}, "from the list"), ({"scene": ""}, "from the list"), ({"strip": False}, "place"), ({"colours": ["red"]}, "#ff9f1c"), ({"colours": ["#12345g"]}, "#ff9f1c"),
                            ({"last_day": far}, "days at most"), ({"first_day": "x"}, "not a date"), ({"first_day": "2020-01-01", "last_day": "2020-01-02"}, "over")):
            with self.subTest(body):
                self.assertIn(words, self.run_it(status=400, **body)["detail"])
        self.run_it(entry="off-unknown", status=404)
        self.run_it(own="own-unknown", status=404)


class TestItFollowsTheCalendar(FestiveCase):
    def entry(self, days: int, **more) -> str:
        body = {"kind": "event", "name": "Annual function", "first_day": str(self.today + timedelta(days=days)), "start": "17:30", "place": "Main auditorium", **more}
        return self.ask("POST", f"/api/v1/year/{COLLEGE}/entries", body)["entry"]["day_id"]

    def follow(self, day: str, status: int = 200, **more) -> dict:
        return self.ask("POST", f"{SHOW}/runs", {"scene": "stage", "strip": True, "entry": day, "before": 7, **more}, status=status)

    def test_with_name_date_and_place(self) -> None:
        self.follow(self.entry(5))
        [run] = self.on_screen()
        self.assertEqual((run["words"], run["event"]["start"], run["event"]["place"]), ("Annual function", "17:30", "Main auditorium"))
        self.assertEqual((run["first_day"], run["last_day"], run["event"]["first_day"]), tuple(str(self.today + timedelta(days=n)) for n in (-2, 5, 5)))

    def test_it_moves_with_the_entry_and_goes_with_it(self) -> None:
        day = self.entry(5)
        self.follow(day)
        self.ask("PUT", f"/api/v1/year/{COLLEGE}/entries/{day}", {"name": "Annual day", "first_day": str(self.today + timedelta(days=30))})
        self.assertEqual(self.on_screen(), [])
        self.ask("PUT", f"/api/v1/year/{COLLEGE}/entries/{day}", {"name": "Annual day", "first_day": str(self.today + timedelta(days=2))})
        self.assertEqual([r["words"] for r in self.on_screen()], ["Annual day"])
        self.ask("DELETE", f"/api/v1/year/{COLLEGE}/entries/{day}")
        self.assertEqual((self.on_screen(), self.ask("GET", f"{SHOW}/all")["runs"]), ([], []))

    def test_a_holiday_can_have_one_too(self) -> None:
        day = self.entry(1, kind="holiday", name="Uttarayan", start="", place="")
        self.follow(day, scene="kites", before=1)
        self.follow(day, scene="diwali", before=1)  # an entry has one animation, the last choice counts
        self.assertEqual([r["scene"] for r in self.on_screen()], ["diwali"])
        self.call("DELETE", f"/api/v1/scheduler/days-off/{day}", self.admin, tenant_id=COLLEGE)  # also from the timetable
        self.assertEqual(self.on_screen(), [])

    def test_not_an_entry_of_somebody_else(self) -> None:
        self.store.year_events["apex-coaching"] = {"events": [{"day_id": "evt-other", "name": "Theirs", "first_day": str(self.today), "last_day": str(self.today), "start": "", "end": "", "place": ""}]}
        self.follow("evt-other", status=404)

    def test_names_that_fit(self) -> None:
        for name, scene in (("Diwali break", "diwali"), ("Deepavali", "diwali"), ("Annual Function 2027", "stage"), ("Sports Day", "sports"), ("Tech fest", "tech"), ("Convocation", "caps"), ("Founding day", "house"), ("Navratri", "dance"), ("Lunar New Year", "lanterns"),
                            ("New Year", "newyear"), ("Eid al-Fitr", "moon"), ("Id-ul-Fitr", "moon"), ("Holiday", ""), ("Staff meeting room", "talks"), ("Republic Day", "national"), ("Cultural fest", "music"), ("Orientation week", "welcome"), ("Mid semester exams", "")):
            self.assertEqual(festive.fitting(name), scene, name)
        for d in festive_days.DAYS:
            self.assertTrue(not d.scene or festive.fitting(d.name) == d.scene or d.key == "dussehra", (d.key, festive.fitting(d.name)))


class TestTheNineNights(FestiveCase):
    """Every norta has its goddess, so the page has to know which day was the first one."""

    def shown(self, today: str, **run) -> dict:
        with patch.object(deps.festive, "today", return_value=date.fromisoformat(today)):
            self.ask("POST", f"{SHOW}/runs", {"scene": "dance", "strip": True, **run})
            [found] = self.on_screen()
        return found

    def test_an_entry_as_long_as_navratri_says_it(self) -> None:
        day = self.ask("POST", f"/api/v1/year/{COLLEGE}/entries", {"kind": "event", "name": "Navratri", "first_day": "2027-10-01", "last_day": "2027-10-09"})["entry"]["day_id"]
        run = self.shown("2027-10-03", entry=day, before=2, nights="long-3")
        self.assertEqual((run["nights_from"], run["nights"], run["opening"]), ("2027-10-01", "long-3", True))  # their own calendar counts more than the list

    def test_a_single_evening_takes_the_list_with_checked_dates(self) -> None:
        self.assertEqual(self.shown("2027-10-04", first_day="2027-10-04", last_day="2027-10-04", opening=False), {**self.on_screen_at("2027-10-04"), "nights_from": "2027-09-30", "opening": False})

    def test_nobody_knows(self) -> None:
        self.assertEqual(self.shown("2027-06-01", first_day="2027-06-01")["nights_from"], "")
        self.assertIn("nortas", self.run_it(scene="dance", nights="long-10", status=400)["detail"])
        self.assertNotIn("nights_from", self.run_it())

    def on_screen_at(self, today: str) -> dict:
        with patch.object(deps.festive, "today", return_value=date.fromisoformat(today)):
            return dict(self.on_screen()[0])


class TestOwnAnimations(FestiveCase):
    def make(self, status: int = 200, who: dict | None = None, **more) -> dict:
        return self.ask("POST", f"{SHOW}/own", {"name": "Kestrel week", "shapes": ["star"], "colours": ["#ff9f1c"], "sky": ["#101a3f"], "pictures": [png()], "edge": "lights", "move": "rise", **more}, who, status)

    def test_from_pictures_colours_and_words(self) -> None:
        own = self.make()
        self.run_it(own=own["own_id"], scene="", words="Our own week")
        [run] = self.on_screen()
        self.assertEqual((run["own"], run["words"], run["scene"], run["own_version"]), (own["own_id"], "Our own week", "", own["changed_at"]))
        got = self.call("GET", f"{SHOW}/own/{own['own_id']}", self.student)
        self.assertEqual(got.json()["pictures"], [{"data": png()}])
        self.assertIn("private", got.headers["cache-control"])
        changed = self.ask("PUT", f"{SHOW}/own/{own['own_id']}", {"name": "Kestrel week", "pictures": [0, png(32, 32)], "move": "hang"})
        self.assertEqual([p["data"] for p in changed["pictures"]], [png(), png(32, 32)])  # 0: the first one stays
        self.assertEqual(self.ask("DELETE", f"{SHOW}/own/{own['own_id']}"), {"runs": 1})
        self.assertEqual(self.on_screen(), [])

    def test_nothing_in_it_can_be_a_program(self) -> None:
        svg = "data:image/svg+xml;base64," + base64.b64encode(b"<svg xmlns='http://www.w3.org/2000/svg' onload='alert(1)'/>").decode()
        for more in ({"pictures": [svg]}, {"pictures": ["https://example.org/a.png"]}, {"pictures": ["javascript:alert(1)"]}, {"pictures": ["data:text/html;base64,PHNjcmlwdD4="]}, {"pictures": [png().replace("png", "jpeg")]},
                     {"pictures": ["data:image/png;base64," + base64.b64encode(b"<script>alert(1)</script>").decode()]}, {"pictures": [png(40_000, 40_000)]}, {"pictures": [png(more=b"x" * 41_000)]}, {"pictures": [7]},
                     {"shapes": ["constructor"]}, {"edge": "__proto__"}, {"move": "eval"}, {"sky": ["url(x)"]}, {"colours": ["#ffffff;x"]}, {"name": " "}, {"pictures": [], "shapes": [], "edge": "none"}):
            with self.subTest(str(more)[:60]):
                self.make(400, **more)
        own = self.make(name="<img src=x onerror=alert(1)>\u202e\x07 week")  # kept as it is written: the page shows it as text
        self.assertEqual(own["name"], "<img src=x onerror=alert(1)> week")
        self.assertEqual(self.call("POST", f"{SHOW}/own", self.admin, {"name": "x", "shapes": ["star"], "code": "alert(1)"}).json().get("code"), None)

    def test_it_never_shows_in_another_institution(self) -> None:
        own = self.make()["own_id"]
        self.run_it(own=own, scene="")
        stranger = self.login("CENTRAL_ADMIN", "apex-coaching")
        theirs = "/api/v1/animations/apex-coaching"
        self.assertEqual(self.ask("GET", theirs, who=stranger)["runs"], [])
        self.ask("GET", f"{theirs}/own/{own}", who=stranger, status=404)
        self.ask("GET", f"{SHOW}/own/{own}", who=stranger, status=403)
        self.ask("GET", SHOW, who=stranger, status=403)
        self.ask("PUT", f"{theirs}/own/{own}", {"name": "Mine", "shapes": ["star"]}, stranger, 404)
        self.ask("POST", f"{theirs}/runs", {"own": own, "strip": True, "first_day": str(self.today)}, stranger, 404)
        self.ask("DELETE", f"{theirs}/own/{own}", who=stranger, status=404)
        self.assertEqual(self.ask("GET", f"{theirs}/all", who=stranger)["own"], [])

    def test_limits(self) -> None:
        with patch.object(festive, "MOST_OWN", 1), patch.object(festive, "MOST_RUNS", 1):
            self.make()
            self.assertIn("at most", self.make(400)["detail"])
            self.run_it()
            self.assertIn("at most", self.run_it(status=400)["detail"])


class TestWhoMay(FestiveCase):
    def test_only_who_looks_after_the_look_of_the_institution(self) -> None:
        run = self.run_it()["run_id"]
        for who in (self.manager, self.teacher, self.student):
            self.run_it(who=who, status=403)
            for method, path, body in (("GET", "/all", None), ("PATCH", f"/runs/{run}", {"on": False}), ("DELETE", f"/runs/{run}", None), ("POST", "/own", {"name": "x", "shapes": ["star"]})):
                self.ask(method, SHOW + path, body, who, 403)
            self.assertEqual(len(self.on_screen(who)), 1)

    def test_the_sign_in_page_belongs_to_the_platform_owner(self) -> None:
        owner = self.login("MASTER_OWNER", "horizon-univ")
        for who in (self.admin, self.student, self.login("MASTER_ADMIN", "horizon-univ")):
            self.run_it(base=SITE, who=who, status=403)
            self.ask("GET", f"{SITE}/all", who=who, status=403)
        self.assertEqual(self.ask("GET", "/api/auth/me", who={})["site"]["runs"], [])
        own = self.ask("POST", f"{SITE}/own", {"name": "Ours", "shapes": ["star"]}, owner)["own_id"]
        self.run_it(base=SITE, who=owner, scene="", own=own, words="Happy New Year")
        site = self.ask("GET", "/api/auth/me", who={})["site"]
        self.assertEqual(([r["words"] for r in site["runs"]], list(site["own"])), (["Happy New Year"], [own]))
        self.assertEqual(self.on_screen(), [])  # an institution decides for itself
        self.assertNotIn("site", self.ask("GET", "/api/auth/me"))
        self.ask("GET", f"{SHOW}/own/{own}", status=404)

    def test_the_tablet_at_a_door(self) -> None:
        self.run_it(doors=True)
        res = self.call("GET", f"/api/v1/kiosk/{COLLEGE}/A101/animations", self.student)
        self.assertEqual((res.status_code, len(res.json()["runs"])), (200, 1))
        self.assertEqual(self.call("GET", f"/api/v1/kiosk/{COLLEGE}/A101/animations", {}).status_code, 401)


# ---- the drawings -----------------------------------------------------------------------------------------------------------------------
FAKE = r"""
const fs = require("fs"), vm = require("vm");
globalThis.document = undefined;
const path = require("path"), folder = path.join(path.dirname(process.argv[1]), "festive"), shared = ["engine.js", "kit.js", "more.js", "figures.js", "run.js"];
const drawings = fs.readdirSync(folder).filter((f) => f.endsWith(".js") && !shared.includes(f));
for (const f of [...shared, ...drawings]) vm.runInThisContext(fs.readFileSync(path.join(folder, f), "utf8"), f);
vm.runInThisContext(fs.readFileSync(process.argv[1], "utf8"));
const D = globalThis.festiveDraw;
const wrong = new Set(); let calls = 0;
function context(name) {                         // notes every call with a number that is none
  const plain = { canvas: null, globalAlpha: 1 };
  return new Proxy(plain, { get(o, key) {
    if (key in o) return o[key];
    if (key === "measureText") return (text) => ({ width: String(text).length * 6 });
    if (key === "createImageData" || key === "getImageData") return (...a) => { const [w, h] = a.slice(-2); return { width: w, height: h, data: new Uint8ClampedArray(w * h * 4) }; };
    if (/Gradient$/.test(String(key))) return (...a) => { check(name, key, a); return { addColorStop(at, tone) { if (!(at >= 0 && at <= 1) || !/^(#[0-9a-f]{3}|#[0-9a-f]{6}|rgba?\(\d+, ?\d+, ?\d+(, ?[\d.e-]+)?\))$/i.test(tone)) wrong.add(`${name}: ${at} ${tone}`); } }; };
    return (...a) => { calls += 1; check(name, key, a); };
  }, set(o, key, v) { if (typeof v === "number" && !Number.isFinite(v) || typeof v === "string" && /NaN|undefined/.test(v)) wrong.add(`${name}: ${String(key)} = ${v}`); o[key] = v; return true; } });
}
function check(name, key, a) { if (a.flat(3).some((v) => typeof v === "number" && !Number.isFinite(v))) wrong.add(`${name}: ${String(key)}(${a})`); if (key === "ellipse" && (a[2] < 0 || a[3] < 0) || key === "arc" && a[2] < 0) wrong.add(`${name}: ${key} ${a}`); }
let current = "";
const canvas = (w, h) => ({ width: Math.max(1, Math.ceil(w)), height: Math.max(1, Math.ceil(h)), getContext() { return (this.c ||= context(current)); } });
D.withCanvas(canvas);
const most = {};
const once = (view) => { view.paint(43.1); for (const t of [0, 0.04, 7.3, 43, 1000.5, 86400]) { calls = 0; view.paint(t); most[current] = Math.max(most[current] || 0, calls); } };
for (const scene of Object.keys(D.scenes)) {
  current = scene;
  for (const [w, h] of [[360, 132], [1688, 150], [1024, 120]]) for (const after of [false, true]) once(D.prepare(canvas(w, h), { scene, words: "Independence Day 2027", more: "Today.", after, night: 5 }, w, h, 1));
  for (const [w, h] of [[390, 844], [1280, 800]]) once(D.behindPage(canvas(w, h), { scene, quiet: true }, w, h, 1)); // dim behind the page
  for (const [w, h] of [[390, 844], [1280, 800]]) { const view = R.opening(canvas(w, h), { scene, words: "Happy day", more: "Today.", night: 9 }, w, h, 1); for (const t of [0, 0.5, 3]) view.paint(t); view.touch?.(3.1, w / 2, h / 2); for (const t of [3.2, 4, 7]) view.paint(t); }
}
const told = Object.entries(D.scenes).filter(([key, s]) => JSON.stringify([s.label, s.kind, s.colours]) !== JSON.stringify([R.S[key]?.label, R.S[key]?.kind, R.S[key]?.colours])).map(([key]) => key);
for (const move of Object.keys(D.moves)) for (const edge of Object.keys(D.edges)) for (const shape of Object.keys(D.shapes)) {
  current = `own ${move} ${edge} ${shape}`;
  const own = { name: "x", sky: ["#ffffff"], colours: [], shapes: [shape], pictures: [], edge, move, amount: "many", size: "large" };
  D.prepare(canvas(600, 100), { own }, 600, 100, 1).paint(12);
  if (shape === "star") D.prepare(canvas(390, 800), { own, page: true, words: "x" }, 390, 800, 1).paint(12);
}
const skies = ["#ffffff", "#ffee00", "#14203c", "#7fd3ff"].map((k) => D.light(D.night(k)));
const evenings = [["2027-09-29", ""], ["2027-09-30", ""], ["2027-10-04", ""], ["2027-10-08", ""], ["2027-10-09", ""], ["2027-10-04", "long-4"], ["2027-10-04", "short-2"]].map(([day, nights]) => D.evening({ scene: "dance", nights_from: "2027-09-30", nights }, day)).map((e) => [e.night, e.line]);
console.log(JSON.stringify({ told, evenings, files: drawings.map((f) => f.slice(0, -3)), names: R.K.DEVI.map((d) => d.name).join() === D.goddesses.join(), wrong: [...wrong].slice(0, 20), most, scenes: Object.keys(D.scenes), kinds: [...new Set(Object.values(D.scenes).map((s) => s.kind))], shapes: Object.keys(D.shapes), edges: Object.keys(D.edges), moves: Object.keys(D.moves), amounts: D.amounts, skies }));
"""


@pytest.mark.skipif(not NODE, reason="needs Node")
def test_every_drawing_works_and_both_sides_know_the_same_ones() -> None:
    said = json.loads(subprocess.check_output([NODE, "-e", FAKE, str(PAGES / "festive_draw.js")], text=True, timeout=120))
    assert not said["wrong"], said["wrong"]
    assert not said["told"], said["told"]  # the list in festive_draw.js and the drawing itself say the same
    assert set(said["files"]) == set(said["scenes"]) and said["names"]
    names = ["Shailaputri", "Shailaputri", "Skandamata", "Siddhidatri", "Siddhidatri", "Kushmanda", "Katyayani"]
    assert [night for night, _ in said["evenings"]] == [1, 1, 5, 9, 9, 4, 6]
    assert [line.split("Maa ")[-1] for _, line in said["evenings"]] == ["", *names[1:4], "", *names[5:]]
    assert set(said["scenes"]) == set(festive.SCENES) >= {d.scene for d in festive_days.DAYS} - {""}
    assert said["kinds"] == ["festival", "season", "event"]
    assert (set(said["shapes"]), set(said["edges"]), set(said["moves"]), set(said["amounts"])) == tuple(map(set, (festive.SHAPES, festive.EDGES, festive.MOVES, festive.AMOUNTS)))
    assert max(said["skies"]) <= 0.14  # white words stay readable on any sky somebody chooses
    assert max(said["most"].values()) < 25_000, said["most"]  # calls for one picture on a wide screen, once everything that is only copied has been drawn


def test_the_drawings_are_loaded_only_when_something_is_shown() -> None:
    for page in ("index.html", "kiosk.html"):
        text = (PAGES / page).read_text(encoding="utf-8")
        assert re.search(r'<script type="text/plain" id="festiveScript" data-src="/static/festive_draw\.js\?v=\w+"', text), page
        assert '<script src="/static/festive_draw.js' not in text
    assert "festive_draw" not in re.sub(r"//[^\n]*", "", (PAGES / "sw.js").read_text(encoding="utf-8"))


def test_nothing_comes_from_another_place() -> None:
    for name in ("festive_draw.js", "festive.js", "festive_edit.js", "year.js", *(f"festive/{p.name}" for p in (PAGES / "festive").glob("*.js"))):
        text = (PAGES / name).read_text(encoding="utf-8")
        assert not re.search(r"https?://(?!www\.w3\.org/2000/svg)|importScripts|\beval\(|new Function|insertAdjacentHTML", text), name


@pytest.mark.skipif(not NODE, reason="needs Node")
def test_the_calendar_page_offers_what_the_server_offers() -> None:
    source = (PAGES / "year.js").read_text(encoding="utf-8")
    fits = re.search(r"const FITS = (\{.*?\});\n", source)
    assert fits
    assert json.loads(subprocess.check_output([NODE, "-e", f"console.log(JSON.stringify({fits[1]}))"], text=True, timeout=30)) == festive.SCENES

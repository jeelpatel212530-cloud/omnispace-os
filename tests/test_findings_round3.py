"""What Codex and Gemini found in plans from drawings on 29 December 2026, third round. Each test failed before its correction."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock
from unittest.mock import patch

from backend import file_reading, plan_files, wall_model
from backend.assistant_model import _other_language, numbers_in
from backend.knowledge import Knowledge, Passage
from backend.plan_files import read_plan
from backend.plan_reading import how_large
from tests import drawings
from tests.campus_case import COLLEGE
from tests.test_knowledge import LIBRARY, ModelCase
from tests.test_plan_reading import DrawingCase, as_file

ROOMS = [(8 * (k % 4), 0 if k < 4 else 9, 8, 6.5) for k in range(8)]  # x, y, width, depth in metres; between them a corridor of 2.5 m
SIZE = (32, 15.5)


def walls(doors: bool = True) -> list:
    """Lines of a floor with eight rooms, in metres, y downwards."""
    out = []
    for y in (0, 6.5, 9, 15.5):
        for k in range(4):
            if doors and y in (6.5, 9):
                out += [(8 * k, y, 8 * k + 3, y), (8 * k + 4, y, 8 * k + 8, y)]
            else:
                out.append((8 * k, y, 8 * k + 8, y))
    for k in range(5):
        out += [(8 * k, 0, 8 * k, 6.5), (8 * k, 9, 8 * k, 15.5)]
    return out + [(0, 6.5, 0, 9), (32, 6.5, 32, 9)]


def pdf(pages: int = 1, turned: int = 0, floors: int = 1, more: int = 45, moved: int = 0) -> bytes:
    """`floors`: beside each other on each page. `more`: short lines, as a detailed drawing has them. `moved`: the page does not begin at 0, 0."""
    point, wide = 72 / 0.0254 / 100, int(60 + floors * (32 * 72 / 0.0254 / 100 + 80))
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", "", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for n in range(pages):
        lines, words = ["3 w"], ["BT /F1 12 Tf %d %d Td (SCALE 1:100) Tj ET" % (60 + moved, 40 + moved)]
        for f in range(floors):
            left = 60 + f * (32 * point + 80) + moved
            for x1, y1, x2, y2 in walls():
                lines.append(f"{left + x1 * point:.1f} {80 + moved + (15.5 - y1) * point:.1f} m {left + x2 * point:.1f} {80 + moved + (15.5 - y2) * point:.1f} l S")
            for k, (x, y, w, d) in enumerate(ROOMS):
                words.append(f"BT /F1 12 Tf {left + (x + w / 2) * point - 14:.1f} {80 + moved + (15.5 - y - d / 2) * point - 4:.1f} Td (R{100 * (n * floors + f) + k + 101}) Tj ET")
        lines += [f"{60 + moved + k * 14} {30 + moved} m {60 + moved + k * 14} {34 + moved} l S" for k in range(more)]
        content = "\n".join(lines + words) if more else " ".join(x.replace(" S", "") for x in lines) + " S\n" + "\n".join(words)
        objects.append(f"<< /Type /Page /Parent 2 0 R /Rotate {turned} /MediaBox [{moved} {moved} {wide + moved} {560 + moved}] /Contents {5 + 2 * n} 0 R /Resources << /Font << /F1 3 0 R >> >> >>")
        objects.append(f"<< /Length {len(content)} >>\nstream\n{content}\nendstream")
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(f'{4 + 2 * n} 0 R' for n in range(pages))}] /Count {pages} >>"
    out, places = b"%PDF-1.4\n", []
    for n, one in enumerate(objects, 1):
        places.append(len(out))
        out += f"{n} 0 obj\n{one}\nendobj\n".encode()
    start = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{p:010d} 00000 n \n".encode() for p in places)
    return out + f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF".encode()


def dxf(unit: int | None, per_metre: float) -> bytes:
    import io

    import ezdxf
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = unit or 0
    for x1, y1, x2, y2 in walls():
        for o in (0, 0.2):  # two lines for each wall
            across = (0, o) if y1 == y2 else (o, 0)
            doc.modelspace().add_line(((x1 + across[0]) * per_metre, -(y1 + across[1]) * per_metre), ((x2 + across[0]) * per_metre, -(y2 + across[1]) * per_metre))
    out = io.StringIO()
    doc.write(out)
    return out.getvalue().encode()


class TestFiles(DrawingCase):
    def test_a_turned_page_keeps_its_words_in_their_rooms(self) -> None:
        for turned in (0, 90, 180, 270):
            for moved in (0, 200):
                with self.subTest(turned=turned, moved=moved):
                    plan = self.read("turned.pdf", pdf(turned=turned, moved=moved))
                    parts = {p["code"]: p for p in plan["layout"]["parts"] if p["code"]}
                    self.assertEqual(len(parts), 8)
                    wide, deep = SIZE
                    for k, (x, y, w, d) in enumerate(ROOMS):
                        a, b = x + w / 2, y + d / 2
                        a, b = {0: (a, b), 90: (deep - b, a), 180: (wide - a, deep - b), 270: (b, wide - a)}[turned]
                        p = parts[f"R{101 + k}"]
                        self.assertTrue(p["x"] < a < p["x"] + p["w"] and p["y"] < b < p["y"] + p["d"], (p, a, b))
                    self.assertAlmostEqual(plan["size"]["w"], wide if turned % 180 == 0 else deep, delta=0.6)

    def test_nine_floors_are_too_many_however_they_are_arranged(self) -> None:
        self.assertEqual(self.read("eight.pdf", pdf(pages=8, more=0))["floors"], 8)
        for name, data in (("pages.pdf", pdf(pages=9, more=0)), ("both.pdf", pdf(pages=5, floors=2, more=0))):
            with self.subTest(name):
                self.refused(self.send(name, data), 400, "8 floors", "send")
        import cv2
        page = drawings.draw(drawings.plan("One floor with 4 classrooms for 60 students, 1 library, 3 offices"))
        self.refused(self.send("scan.tiff", bytes(cv2.imencodemulti(".tiff", [page] * 9)[1])), 400, "8 floors")

    def test_a_drawing_without_a_unit_says_that_its_size_is_a_guess(self) -> None:
        for unit, per_metre, sure in ((6, 1.0, True), (4, 1000.0, True), (2, 1 / 0.3048, True), (None, 1.0, False), (None, 1000.0, False), (None, 1 / 0.3048, False), (None, 1 / 0.0254, False)):
            with self.subTest(unit=unit, per_metre=per_metre):
                plan = self.read("house.dxf", dxf(unit, per_metre))
                self.assertAlmostEqual(plan["size"]["w"], 32, delta=1.0)
                said = next(n for n in plan["notes"] if n["text"].startswith("How large"))
                self.assertEqual((said["kind"], "drawing program" in said["text"]), ("assumed", True) if sure else ("conflict", False), said)
                self.assertEqual(plan["size_guessed"], not sure)
        plan = self.read("house.dxf", dxf(None, 1 / 0.3048), length=32)
        self.assertFalse(plan["size_guessed"])

    def test_it_says_when_the_older_reader_had_to_do_the_work(self) -> None:
        """Without onnxruntime, its file or enough memory the rules read alone. Nobody was told, and the drawing only seemed to be a bad one."""
        older = [n["text"] for n in self.read("plan.pdf", pdf(more=0))["notes"] if "older reader" in n["text"]]
        self.assertEqual(len(older), 0 if wall_model.can_see() else 1, older)
        for what, missing in ((patch.object(wall_model, "FILE", Path("/nowhere/walls.onnx")), "file"), (patch.object(wall_model, "has_room_for_nets", lambda: False), "memory"), (patch.dict(sys.modules, onnxruntime=None), "onnxruntime")):
            with self.subTest(missing), what:
                wall_model._net.cache_clear()
                self.addCleanup(wall_model._net.cache_clear)
                with patch("backend.building_plans.read_plan", lambda name, data: plan_files._pdf(data)):  # in this process, where something can be taken away
                    notes = self.read(f"{missing}.pdf", pdf(more=0))["notes"]
                older = [n["text"] for n in notes if "older reader" in n["text"]]
                self.assertEqual(len(older), 1, notes)
                self.assertIn(missing, older[0])

    def test_a_simple_pdf_keeps_its_words(self) -> None:
        for more in (0, 5, 45):
            with self.subTest(more=more):
                plan = self.read("simple.pdf", pdf(more=more))
                self.assertEqual({p["code"] for p in plan["layout"]["parts"] if p["code"]}, {f"R{101 + k}" for k in range(8)})
                self.assertAlmostEqual(plan["size"]["w"], 32, delta=0.6)

    def test_what_a_style_hides_in_an_svg_is_no_wall(self) -> None:
        def svg(style: str, extra: str) -> bytes:
            lines = "".join(f'<line x1="{x1 * 20}" y1="{y1 * 20}" x2="{x2 * 20}" y2="{y2 * 20}" stroke="black"/>' for x1, y1, x2, y2 in walls())
            return f'<svg xmlns="http://www.w3.org/2000/svg"><style>{style}</style>{lines}{extra}</svg>'.encode()

        wall = 'x1="80" y1="0" x2="80" y2="130"'  # through the middle of the first room
        for style, extra, hidden in (
            ("", f"<line {wall}/>", False), (".old{display:none}", f'<line class="new old" {wall}/>', True), (".old { visibility : hidden }", f'<g class="old"><line {wall}/></g>', True),
            ("#gone, .x{display:none !important}", f'<g id="gone"><line {wall}/></g>', True), ("", f'<line style="display: none" {wall}/>', True), ("", f'<line visibility="hidden" {wall}/>', True),
            ("g.old line{display:none}", f'<g class="old"><line {wall}/></g>', True), ("g.old line{display:none}", f'<g><line {wall}/></g>', False), ("line.old{opacity:0}", f'<line class="old" {wall}/>', True),
            (".old{display:none} .old{display:inline}", f'<line class="old" {wall}/>', False), ("@media print{.old{display:none}}", f'<line class="old" {wall}/>', False),
            (".old{visibility:hidden}", f'<g class="old"><line visibility="visible" {wall}/></g>', False), ("/* .old{} */ .old{stroke:red;display:none}", f'<line class="old" {wall}/>', True),
        ):
            with self.subTest(style=style, extra=extra):
                self.assertEqual(len(read_plan("a.svg", svg(style, extra))[0]["rooms"]), 9 if hidden else 10)

    def test_every_guessed_number_of_seats_is_marked(self) -> None:
        plan = self.read("plan.png", as_file(drawings.draw(drawings.plan("One floor with 4 classrooms for 60 students, 1 library, 3 offices"))))
        offices = [p for p in plan["layout"]["parts"] if p["kind"] == "office"]
        self.assertTrue(offices)
        for p in offices:
            self.assertIn("seats", p["unsure"])

    def test_doors_with_leaf_and_arc(self) -> None:
        """Codex: with leaves and arcs 43 of 100 rooms were found, without them 90."""
        from tests.pen import Pen, paper
        for thick, line in ((16, 2), (10, 4), (24, 5)):
            sheet = paper(32 * 40 + 160, round(15.5 * 40) + 160)
            pen = Pen(sheet)
            for x1, y1, x2, y2 in walls():
                pen.rectangle((80 + 40 * x1 - thick / 2, 80 + 40 * y1 - thick / 2, 80 + 40 * x2 + thick / 2, 80 + 40 * y2 + thick / 2), fill=0)
            for k in range(8):
                x, y, up = 80 + 40 * (8 * (k % 4) + 3), 80 + 40 * (6.5 if k < 4 else 9), k < 4
                pen.rectangle((x + thick / 2 + 1, y - thick / 2, x + 40 - thick / 2 - 1, y + thick / 2), fill=255)
                hinge = x if k % 2 else x + 40
                pen.line((hinge, y, hinge, y - 40 if up else y + 40), width=line)
                start = {(True, 1): 270, (True, 0): 180, (False, 1): 0, (False, 0): 90}[(up, k % 2)]
                pen.arc((hinge - 40, y - 40, hinge + 40, y + 40), start, start + 90, width=line)
            with self.subTest(thick=thick, line=line):
                rooms = [{"x": x, "y": y, "w": w, "d": d} for x, y, w, d in ROOMS] + [{"x": 0, "y": 6.5, "w": 32, "d": 2.5}]
                boxes = [dict(zip("xywd", max(r, key=lambda b: b[2] * b[3]), strict=True)) for r in read_plan("a.png", as_file(sheet))[0]["rooms"]]
                self.assertGreaterEqual(drawings.compared(rooms, boxes)["right"], 9, len(boxes))


    def test_a_sketch_by_hand_without_doors(self) -> None:
        """Gemini: the corridor was missing, and the building became more than twice as long. Small gaps of a shaky line were taken for doors."""
        import random

        from tests.pen import Pen, blurred, paper
        for open_end in (False, True):
            luck, sheet = random.Random(4), paper(1460, 870)
            pen = Pen(sheet)
            for x1, y1, x2, y2 in [w for w in walls(doors=False) if not (open_end and w == (0, 6.5, 0, 9))]:
                shaky = [(80 + 40 * (x1 + (x2 - x1) * t / 24) + luck.gauss(0, 1.6), 80 + 40 * (y1 + (y2 - y1) * t / 24) + luck.gauss(0, 1.6)) for t in range(25)]
                pen.line([v for p in shaky for v in p], fill=40, width=4)
            with self.subTest(open_end=open_end):
                plan = self.read("sketch.jpg", as_file(blurred(sheet, 1.0), "jpg"))
                self.assertEqual(sorted(p["kind"] == "corridor" for p in plan["layout"]["parts"]), [False] * 8 + [True])
                self.assertTrue(20 < plan["size"]["w"] < 45, plan["size"])


class TestAfterwards(DrawingCase):
    def test_a_guessed_size_is_confirmed_before_it_counts(self) -> None:
        drawing = drawings.draw(drawings.plan("One floor with 4 classrooms for 60 students, 1 library, 3 offices"))
        self.assertFalse(self.read("photo.png", as_file(drawing))["size_guessed"])  # its length is written above it
        drawing[:46] = 255
        plan = self.read("photo.png", as_file(drawing))
        self.assertTrue(plan["size_guessed"])
        address = f"{self.BASE}/{plan['plan_id']}"
        self.refused(self.call("POST", f"{address}/publish", self.admin, {"version": plan["version"], "compared": True}), 409, "size", "length")
        plan = self.call("POST", f"{address}/change", self.admin, {"version": plan["version"], "does": [{"do": "scale", "w": plan["size"]["w"]}]}).json()
        self.assertFalse(plan["size_guessed"])
        self.assertEqual(self.call("POST", f"{address}/publish", self.admin, {"version": plan["version"], "compared": True}).status_code, 200)

    def test_a_room_without_a_door_gets_no_invented_door(self) -> None:
        plan = self.call("POST", self.BASE, self.admin, {"text": "One floor with 4 classrooms and 2 offices called Far House"}).json()
        layout = plan["layout"]
        last = next(p for p in layout["parts"] if p["kind"] == "office")
        address = f"{self.BASE}/{plan['plan_id']}"
        res = self.call("POST", f"{address}/publish", self.admin, {"version": plan["version"]})
        self.assertEqual(res.status_code, 200, res.text)
        building = res.json()["building_id"]
        kept = self.store.building_models[building]
        next(p for p in kept["layout"]["parts"] if p["id"] == last["id"])["doors"] = []
        space = kept["spaces"][last["id"]]
        way = self.call("GET", "/api/v1/way", self.student, tenant_id=COLLEGE, to=space)
        self.assertEqual(way.status_code, 200, way.text)
        said = " ".join(way.json()["parts"][0]["steps"])
        self.assertIn("no door", said)
        self.assertNotRegex(said, r"on the (left|right)|\d(st|nd|rd|th) door|\b(first|second|third|fourth) door")


class TestTheModelOnAGraphicsCard(ModelCase):
    """What the test on a Tesla T4 showed."""
    BASE = f"/api/v1/building-plans/{COLLEGE}"

    def test_a_building_that_a_model_drew_can_be_published(self) -> None:
        rooms = [{"kind": "study_room", "count": 3, "on": [1], "seats": 8, "w": 4, "d": 4}, {"kind": "office", "count": 1, "on": [1], "seats": 25, "w": 6, "d": 5}]
        self.answers = [json.dumps({"floors": 2, "rooms": rooms})]
        text = "Two-floor block with 6 classrooms on each floor. Downstairs three places to rehearse dancing and a quiet place of 6 by 5 metres for twenty-five to pray"
        plan = self.call("POST", self.BASE, self.admin, {"text": text}).json()
        self.assertEqual([p["text"] for p in plan["problems"] if p["wrong"]], [])
        of = {k: [p for p in plan["layout"]["parts"] if p["kind"] == k] for k in ("study_room", "office")}
        self.assertEqual(len(of["study_room"]), 3)
        self.assertEqual({p["seats"] for p in of["study_room"]}, {8})
        self.assertNotIn((4.0, 4.0), {(p["w"], p["d"]) for p in of["study_room"]})  # nobody had said 4 by 4 metres
        self.assertEqual({(p["w"], p["d"]) for p in of["office"]}, {(6.0, 5.0)})
        self.assertTrue(any("6 by 5 m" in n["text"] and "25" in n["text"] for n in plan["notes"] if n["kind"] == "conflict"), plan["notes"])
        done = self.call("POST", f"{self.BASE}/{plan['plan_id']}/publish", self.admin, {"version": plan["version"]})
        self.assertEqual(done.status_code, 200, done.text)

    def test_which_answers_are_in_another_language(self) -> None:
        for question, answer, other in (
            ("¿Cuánto cuesta usar el salón principal para un evento privado?", "The cost to use the main hall for a private event is 4,500 rupees for each evening.", True),
            ("¿Cuánto cuesta usar el salón principal para un evento privado?", "El costo es 4500 rupias.", False), ("Was kostet der große Saal am Abend?", "Der Saal kostet 4500 Rupien.", False),
            ("What does the main hall cost?", "The hall costs 4,500 rupees and it is free.", False), ("मुख्य हॉल में संगीत कब तक?", "Until 22:30.", True), ("मुख्य हॉल में संगीत कब तक?", "22:30", False),
                ("Main hall price?", "The price is 4,500 rupees for the evening.", False)):
            with self.subTest(question=question, answer=answer):
                self.assertEqual(_other_language(question, answer), other)

    def test_an_answer_in_another_script_is_asked_for_again(self) -> None:
        self.add(LIBRARY)
        search, hindi = [("search_documents", {"query": "late book"})], "देर से लौटाई गई किताब पर 5 रुपये प्रतिदिन लगते हैं।"
        self.answers = ["What is the fine for a late book, and why?", search, "A late book costs 5 rupees a day.", hindi]
        self.assertEqual(self.ask("किताब देर से लौटाने पर कितना जुर्माना लगता है और क्यों?")["response"], hindi)
        self.answers = ["What is the fine for a late book, and why?", search, "A late book costs 5 rupees a day.", "A late book costs 5 rupees.", hindi]
        self.assertEqual(self.ask("किताब देर से लौटाने पर कितना जुर्माना लगता है और क्यों?")["response"], hindi)

    def test_documents_come_first_when_the_language_is_wrong_too(self) -> None:
        """Seen on an own server: it looked at the timetable, answered in English, was told only about the language, and never saw the document."""
        self.add(LIBRARY)
        question, hindi = "किताब late book देर से लौटाने पर कितना जुर्माना लगता है?", "देर से लौटाई गई किताब पर 5 रुपये प्रतिदिन लगते हैं।"
        self.answers = ["What is the fine for a late book, and why?", [("ask_campus", {"question": "What is on today?"})], "Nothing is scheduled today.", "A late book costs 5 rupees a day.", hindi]
        with patch.object(Knowledge, "search", lambda *_a, **_k: [Passage("d", "Library.txt", "", "A late book costs 5 rupees a day.", 0.5, 0.3)]):
            self.assertEqual(self.ask(question)["response"], hindi)
        self.assertIn("5 rupees", json.dumps(self.asked[-2]["messages"]))  # it saw the document,
        self.assertIn("Hindi", self.asked[-1]["messages"][0]["content"])  # and then the finished answer is translated

    def test_the_first_answer_stays_when_the_second_is_worse(self) -> None:
        self.add(LIBRARY)
        good = "A late book costs 5 rupees a day."
        for worse in ("Un libro cuesta 77 rupias.", "", "I have booked it for you."):
            with self.subTest(worse):
                self.answers = ["What is the fine for a late book, and why?", [("search_documents", {"query": "late book"})], good, worse]
                said = self.ask("¿Cuánto cuesta un libro devuelto tarde y por qué?")
                self.assertEqual((said["llm_provider"], said["response"]), ("local_llm", good))
                self.assertEqual(self.answers, [])

    def test_a_point_between_thousands(self) -> None:
        for said, meant in (("4.500 rupias", {"4500"}), ("4\u202f500 roupies", {"4500"}), ("4\xa0500 roupies", {"4500"}), ("1.250.000", {"1250000"}), ("18.30 Uhr", {"18", "30"}), ("3.5 m", {"3", "5"}), ("Raum 101 500", {"101", "500"})):
            with self.subTest(said):
                self.assertEqual(numbers_in(said), meant)

    def test_a_choice_between_free_rooms_is_made(self) -> None:
        look = [("find_free_rooms", {"day": "tomorrow", "start": "15:00", "end": "16:00", "people": "20"})]
        self.answers = [look, "I do not know which room to take for your chess club.", "Take A101: it is free, and all of you fit in."]
        said = self.ask("I have 20 people for our chess club, which of our rooms would you take and why?")
        self.assertIn("A101", said["response"])
        self.assertEqual(self.answers, [])


class TestTheOtherProgram(unittest.TestCase):
    def test_a_server_that_forbids_nice_reads_files_too(self) -> None:
        code = "import os\ndef no(n): raise PermissionError(1, 'no')\nos.nice = no\nfrom backend.file_reading import limit_this_program\nlimit_this_program(5, 3_000_000_000)\nprint('fine')"
        self.assertEqual(subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60).stdout.strip(), "fine")

    def test_a_program_that_broke_does_not_say_that_the_file_is_slow(self) -> None:
        with mock.patch.dict(os.environ, {}), self.assertLogs("omnispace", "ERROR") as log, self.assertRaisesRegex(ValueError, "could not be read here"):
            file_reading.read_apart("nothing that exists", b"", "backend.plan_files", 20, 2_000_000_000)
        self.assertIn("KeyError", " ".join(log.output))


class TestSizes(unittest.TestCase):
    def test_the_doors_say_which_unit_it_was(self) -> None:
        sheet = {"rooms": [[(200.0 * k, 0.0, 190.0, 160.0)] for k in range(6)], "door": 24.0, "metre": 25.0 * 0.3048, "metre_from": "no unit"}  # in feet
        metre, source = how_large(sheet, {})
        self.assertEqual(source, "unit")
        self.assertAlmostEqual(metre, 25.0, delta=0.1)
        self.assertEqual(how_large(sheet, {}, 60)[1], "length")

    def test_cupboards_do_not_make_a_guessed_building_larger(self) -> None:
        """A real dormitory, read as 8 rooms and 12 pieces of its walls, became 117 metres long."""
        rooms = [[(300.0 * k, 0.0, 300.0, 250.0)] for k in range(8)] + [[(100.0 * k, 260.0, 60.0, 60.0)] for k in range(12)]
        metre, source = how_large({"rooms": rooms, "door": 0.0}, {})
        self.assertEqual(source, "guess")
        self.assertTrue(40 < 2400 / metre < 80, 2400 / metre)


if __name__ == "__main__":
    unittest.main()

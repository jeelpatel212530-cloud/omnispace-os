"""Questions about rooms in other languages without a model (backend/rooms_abroad.py), and about their sizes (backend/room_sizes.py)."""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

from backend.other_languages import a_booking, hours_of, language_of
from backend.room_sizes import about_sizes
from backend.room_words import room_in_words
from backend.rooms_abroad import room_question
from tests import assistant_exam_rooms as exam

CODES, HOUSES = [code for code, _, _ in exam.ROOMS], list(exam.HOUSES.values())
ROOMS = [{"space_id": code, "code": code, "capacity": seats} for code, _, seats in exam.ROOMS]

MORE = """
Wie groß ist B40?
Kann man in B11 gerade rein oder ist da Unterricht?
Ist in T02 im Moment jemand?
Wo finde ich T19?
Wir sind 35, reicht B11?
Haben 60 Leute in T19 Platz?
Welcher ist unser kleinster Raum?
Gibt es morgen um 15 Uhr einen freien Raum für 30 Personen?
Was ist in B40 jetzt los?
Zeig mir die Räume in Tower Hall
Wie viele Sitzplätze hat T02?
Steht B3 gerade leer?
Quelle est la capacité de B40 ?
T02 est occupée en ce moment ?
Dans quel bâtiment est B3 ?
Quelle est la salle avec le plus de places ?
Est-ce que 60 étudiants tiennent dans T19 ?
Y a-t-il cours en B40 maintenant ?
Quelles salles sont libres demain de 9h à 11h ?
Montre-moi les salles de Bridge House
Je cherche une salle pour 30 personnes demain à 14h
Combien de places y a-t-il en B11 ?
On est 35, est-ce que B11 suffit ?
¿Cuál es la capacidad de B40?
¿Hay clase en B40 ahora?
¿Dónde queda T19?
¿Qué aula es la más grande?
¿Entran 60 alumnos en T19?
¿Está vacía B3 en este momento?
¿Qué salas están libres mañana de 9 a 11?
Busco un aula para 30 personas mañana a las 14
¿Cuántos asientos hay en B11?
¿Qué aulas tiene Tower Hall?
B40 कितना बड़ा है?
T02 में अभी कोई है क्या?
T19 कहाँ है?
सबसे ज़्यादा सीटें किस कमरे में हैं?
क्या T19 में 60 छात्र बैठ पाएंगे?
B3 अभी फ्री है?
कल 9 से 11 बजे कौन से कमरे खाली हैं?
Tower Hall में कौन-कौन से कमरे हैं?
30 लोगों के लिए कल दोपहर 2 से 4 बजे कमरा चाहिए
B40 kitna bada hai
T02 mein abhi koi hai kya
T19 kidhar hai
sabse zyada seats kis room mein hain
60 students T19 mein aa jayenge kya
B3 free hai kya abhi
Tower Hall mein kaun kaun se rooms hain
abhi kaunse rooms khali hain
B11 mein 35 log baith payenge?
B40 કેટલો મોટો છે?
T02 માં અત્યારે કોઈ છે?
T19 ક્યાં છે?
સૌથી વધુ સીટો કયા રૂમમાં છે?
T19 માં 60 વિદ્યાર્થી બેસી શકશે?
B3 અત્યારે ફ્રી છે?
કાલે 9 થી 11 કયા રૂમ ખાલી છે?
B40 किती मोठी आहे?
T19 कुठे आहे?
सर्वात जास्त जागा कोणत्या खोलीत आहेत?
T19 मध्ये 60 विद्यार्थी मावतील का?
B3 आता मोकळी आहे का?
उद्या 9 ते 11 कोणत्या खोल्या रिकाम्या आहेत?
B40 எவ்வளவு பெரியது?
T19 எங்கே உள்ளது?
அதிக இருக்கைகள் உள்ள அறை எது?
T19 இல் 60 பேர் அமர முடியுமா?
B3 இப்போது காலியா?
நாளை 9 முதல் 11 வரை எந்த அறைகள் காலி?
B40 কত বড়?
T19 কোথায়?
সবচেয়ে বেশি আসন কোন ঘরে?
T19 এ 60 জন ছাত্র বসতে পারবে?
B3 এখন ফাঁকা?
আগামীকাল 9 থেকে 11 কোন ঘর খালি?
"""


HOMES = {name: [r for r, (_, house, _) in zip(ROOMS, exam.ROOMS, strict=True) if house == short] for short, name in exam.HOUSES.items()}


def sizes(text: str, *named: str, inside: str = "") -> str:
    return about_sizes(text, ROOMS, [r for r in ROOMS if r["code"] in named], HOMES, [inside] if inside else [], lambda found: ", ".join(f"{r['code']} ({r['capacity']} seats)" for r in found))


class TestRoomsAbroad(unittest.TestCase):
    def test_every_question_of_the_exam_is_understood(self) -> None:
        for case in exam.CASES:
            english = room_question(case.ask, CODES, HOUSES)
            self.assertEqual(bool(english), case.kind == "Rooms, other languages", case.ask)

    def test_what_is_asked(self) -> None:
        for question, english in (
            ("Passen 50 Leute in D24?", "Do 50 people fit into D24?"), ("¿Cuántas personas caben en D12?", "How many people fit into D12?"), ("Où se trouve D70 ?", "Where is D70?"), ("F06 किस इमारत में है?", "Where is F06?"),
            ("kal 2 se 4 baje 80 logon ke liye kaunsa room khali hai", "Which rooms are free tomorrow from 14:00 to 16:00 for 80 people?"), ("Ist D24 morgen um 10 Uhr frei?", "Is D24 free tomorrow at 10:00?"),
            ("Welche Räume haben mehr als 80 Plätze?", "Which rooms have at least 81 seats?"), ("Quelle salle peut accueillir 150 personnes ?", "Which rooms have at least 150 seats?"), ("D24 இப்போது காலியாக உள்ளதா?", "Is D24 free now?"),
            ("Was ist der größte Raum im Paper Hall?", "Which is the largest room in Paper Hall?"),
        ):
            self.assertEqual(room_question(question, CODES, HOUSES), english, question)

    def test_more_ways_to_ask(self) -> None:
        """Written after the first version; it understood 58 of these 76 at first sight."""
        for question in MORE.strip().split("\n"):
            self.assertTrue(room_question(question, ["B3", "B11", "B40", "T02", "T19"], ["Bridge House", "Tower Hall"]), question)

    def test_what_is_not_about_this_stays_with_the_model(self) -> None:
        for other in ("Is D24 free now?", "Warum ist D24 geschlossen?", "Der Beamer in D24 ist kaputt", "kal dopahar 2 se 3:30 D24 book karna hai", "Wo bekomme ich den Schlüssel für D24?", "Was kostet die Miete von D24?", "உடைந்த நாற்காலி D24 இல் உள்ளது",
                      "¿Cuándo abre D24?", "Ist D99 frei?", "कल D24 सुबह 9 से 10 बजे तक बुक कर दीजिए", "Wie viele Bücher darf ich ausleihen?", "D24 est-elle libre ? Et où est la cantine ?", "Ist D24 morgen frei?"):
            self.assertEqual(room_question(other, CODES, HOUSES), "", other)

    def test_hours(self) -> None:
        self.assertEqual(hours_of("morgen von 14 bis 16 Uhr 80 Leute"), ("tomorrow from 14:00 to 16:00", False))
        self.assertEqual(hours_of("demain à 10h30"), ("tomorrow at 10:30", False))
        self.assertEqual(hours_of("morgen 99"), ("", True))
        self.assertEqual(hours_of("frei"), ("", False))
        self.assertEqual(a_booking("Bitte D24 morgen von 9 bis 11 Uhr für 20 Leute buchen"), "Book D24 tomorrow from 09:00 to 11:00 for 20 people")

    def test_answers(self) -> None:
        both = "D24 is booked now: Bookbinding until 12:02. Nobody has checked in yet. D24 is a classroom for 45 people, with a projector, in Ink House, Floor 1."
        for question in ("Was läuft gerade in D24?", "Quel cours a lieu en ce moment en D24 ?", "¿Qué clase hay ahora en D24?", "D24 में अभी कौन सी क्लास चल रही है?", "D24 மில் இப்போது என்ன வகுப்பு நடக்கிறது?"):
            said = room_in_words(both, question)
            self.assertTrue("Bookbinding" in said and "12:02" in said and "45" in said, question)
            self.assertEqual(language_of(said), language_of(question))
        self.assertEqual(room_in_words("3 rooms in Ink House: D12 (18 seats), D24 (45 seats), D70 (320 seats).", "Welche Räume gibt es im Ink House?"), "In Ink House gibt es diese Räume: D12 (18 Plätze), D24 (45 Plätze), D70 (320 Plätze).")
        self.assertEqual(room_in_words("There is no room with at least 400 seats.", "Quelle salle peut accueillir 400 personnes ?"), "Il n'y a pas de salle d'au moins 400 places.")
        self.assertEqual(room_in_words("F19 is free now until Sat 2 Jan, 10:00, then Typography.", "Ist F19 jetzt frei?"), "F19 ist jetzt frei, bis 2.1. um 10:00 Uhr.")


class TestSizes(unittest.TestCase):
    def test_more_and_fewer(self) -> None:
        self.assertEqual(sizes("how many rooms have more than 45 seats?"), "2 rooms with more than 45 seats: F19 (90 seats), D70 (320 seats).")
        self.assertEqual(sizes("which rooms have fewer than 40 seats?"), "2 rooms with fewer than 40 seats: D12 (18 seats), F06 (32 seats).")
        self.assertEqual(sizes("which rooms hold at least 400 people?"), "There is no room with at least 400 seats.")
        self.assertEqual(sizes("do we have a room for 400 people?"), "No, there is no room for 400 people. The largest one is D70 (320 seats).")
        self.assertEqual(sizes("do we have a room for 40 people?"), "")

    def test_beside_another_room(self) -> None:
        self.assertEqual(sizes("is there a smaller room than f06?", "F06"), "Smaller than F06 (32 seats): D12 (18 seats).")
        self.assertEqual(sizes("which room is bigger than d70?", "D70"), "No room is larger than D70 (320 seats).")
        self.assertEqual(sizes("i have 50 students and d12 is too small. what else is there?", "D12"), "Larger than D12 (18 seats): F19 (90 seats), D70 (320 seats).")
        self.assertEqual(sizes("is d12 smaller than f06?", "D12", "F06"), "")

    def test_two_rooms_and_whole_buildings(self) -> None:
        self.assertEqual(sizes("how many seats do d12 and f06 have together?", "D12", "F06"), "Together 50 seats (D12: 18 seats, F06: 32 seats).")
        self.assertEqual(sizes("what is the difference in seats between d12 and f06?", "D12", "F06"), "F06 has 14 seats more than D12 (D12: 18 seats, F06: 32 seats).")
        self.assertEqual(sizes("how many people fit into the whole college?"), "All 5 rooms together have 505 seats.")
        self.assertEqual(sizes("which building has the most seats?"), "Ink House has the most seats, 383. Paper Hall: 122.")
        self.assertEqual(sizes("which rooms can take 80 people?"), "2 rooms with at least 80 seats: F19 (90 seats), D70 (320 seats).")

    def test_buildings(self) -> None:
        self.assertEqual(sizes("how many buildings do we have?"), "There are 2 buildings: Ink House, Paper Hall.")
        self.assertEqual(sizes("how many buildings are open at night?"), "")


class TestWithoutAModel(unittest.TestCase):
    def test_both_exams_about_rooms(self) -> None:
        """All of them are right at an ordinary time of day; a few may depend on the hour at which this runs."""
        for name, many in (("rooms", 95), ("rooms_two", 50)):
            done = subprocess.run([sys.executable, "-m", "tests.without_a_model", f"tests/assistant_exam_{name}.py"], cwd=Path(__file__).parents[1], capture_output=True, text=True, timeout=200)
            right, of_all = (int(n) for n in done.stdout.strip().split("\n")[-1].split(" of "))
            self.assertEqual(of_all, many)
            self.assertGreaterEqual(right, many - 4, done.stdout)


if __name__ == "__main__":
    unittest.main()

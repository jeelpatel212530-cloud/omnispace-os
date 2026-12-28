"""
Which questions may go to an AI service outside (backend/ai_models.py).

A name cannot be recognised safely: anybody may be called anything. So it is the other way round. A question may leave the
server only if every word in it is known to be harmless: a word of the list below, a room or a building of the institution,
or a short number. A name, an illness, a roll number, a spelling mistake or another language is not on the list, and the
question stays here. Whoever adds a word asks first: could it say something about a person? So there is no 'he' or 'she' here,
no 'student' (but 'students'), and nothing about health, marks, money or behaviour.
"""

from __future__ import annotations

import re
from typing import Iterable, Set

_WORDS = frozenset("""
a an the and or but if so than then that this these those there here it its as at by for from in into of off on onto out over to up with without within about above after
again against along also among around before behind below beside besides between down during each either else enough even ever every except inside instead just less least like many
more most much near nearest next no nor not now once one only other others otherwise outside per same several since some still such through throughout together too toward towards under
until upon very via while yes yet both all any another few first second third last two three four five six seven eight nine ten twelve fifteen twenty thirty forty fifty sixty hundred
i we you me us my our your ours yours mine s t m d ll re ve don doesn didn isn aren wasn weren can cannot couldn shouldn wouldn won
am is are was were be been being do does did done doing have has had having can could may might must shall should will would let lets
what when where which who why how whether whatever whenever wherever
hi hello hey thanks thank please help ok okay good morning afternoon evening night noon midnight welcome
ask answer explain tell say show give get find look see list name describe mean means know think suggest recommend advise advice idea ideas tip tips example examples compare comparison
choose choice choices option options decide best better good great nice ideal suitable suit suits right wrong bad worse worst fit fits useful useless important possible impossible easy easier hard simple
make made making need needs needed want wants use uses used using useful plan plans planned planning prepare prepares prepared preparing organise organize organised organized organising organizing arrange
arranged arranging set setup setting settings start starts started begin begins end ends finish finished continue keep keeps kept put move moves moved moving change changes changed changing improve improves
improved improving improvement improvements increase reduce reduces reduced reducing save saves saved saving savings waste wasted wasting share shared sharing divide split combine join add added remove open opens
opened opening close closes closed closing hold holds host hosting run runs running work works working happen happens happening come comes go goes going take takes taking bring brings turn turned switch switched
become becomes try tries avoid avoids allow allows allowed check checks checked count counts book books booked booking bookings reserve reserved reservation cancel release released
ready everything something anything nothing everybody everyone anybody anyone somebody nobody people person persons guest guests visitor visitors group groups team teams class classes students teachers
staff parents audience crowd participants attendees members speakers
room rooms hall halls classroom classrooms lab labs laboratory laboratories auditorium auditoriums library libraries canteen canteens cafeteria office offices space spaces building buildings block blocks
floor floors wing wings campus campuses corridor corridors entrance entrances exit exits stairs staircase lift lifts door doors window windows wall walls seat seats seating chair chairs table tables desk desks bench
benches board boards whiteboard blackboard projector projectors screen screens microphone microphones speaker sound audio video camera computer computers wifi internet network power plug sockets light lights
lighting lamp lamps fan fans air conditioning conditioner ac heating cooling ventilation temperature warm cold hot cool quiet loud noise noisy bright dark clean cleaning safe safety accessible accessibility
size sizes large larger largest big bigger biggest small smaller smallest wide long longer longest short shorter shortest high higher highest low lower lowest full empty free available availability vacant
occupied busy crowded capacity occupancy layout arrangement location place places area areas zone zones ground upper distance far close closer way route directions
time times timetable timetables schedule schedules scheduled scheduling calendar slot slots period periods day days daily week weeks weekly weekend weekends weekday weekdays month months monthly year years
yearly term semester hour hours hourly minute minutes today tomorrow yesterday tonight early earlier earliest late later latest soon always usually often sometimes never rarely
monday tuesday wednesday thursday friday saturday sunday january february march april may june july august september october november december am pm
event events open house workshop workshops seminar seminars lecture lectures lesson lessons meeting meetings conference conferences exam exams examination examinations test tests tutorial tutorials course courses
rehearsal rehearsals concert concerts music dance theatre theater drama film films movie sport sports fair fairs exhibition exhibitions festival festivals ceremony celebration party reception presentation
presentations talk talks debate debates competition competitions club clubs training interview interviews orientation graduation function functions activity activities practice study studying teaching
physics chemistry biology mathematics maths science sciences engineering history geography english economics commerce law
energy electricity water kwh kilowatt carbon emission emissions sustainable sustainability green solar consumption cost costs efficient efficiency efficiently effective effectively comfortable comfort
repair repairs maintenance service services equipment furniture facility facilities problem problems issue issues reason reasons result results difference differences advantage advantages disadvantage
disadvantages benefit benefits rule rules number numbers total average percent percentage half quarter double summary overview status report reports data information detail details fact facts trend trends
usage utilisation utilization demand supply situation current currently present presently normal usual regular regularly general generally overall main special different similar equal kind kinds type types sort
purpose reasonable realistic question questions part parts side sides point points step steps order case cases line way ways thing things lot lots bit
evaluate evaluation analyse analyze analysis forecast predict prediction optimise optimize optimisation optimization right sizing underused unused idle overbooked briefing bms standby eco
""".split())
_TOKEN = re.compile(r"[^\W_]+")
_NUMBER = re.compile(r"(?:\d{1,3}|20\d\d)(?:am|pm|st|nd|rd|th|h|hrs?|mins?|m|kwh?)?")
MOST_DIGITS = 8  # in a row, as in a date. More could be a telephone number, written in pieces


def _joined(name: str) -> str:
    return "".join(_TOKEN.findall(name.lower()))


def may_go_outside(text: str, places: Iterable[str]) -> bool:
    """`places`: the codes of the rooms and the names of the buildings, which the service is told in any case."""
    known: Set[str] = {_joined(p) for p in places} - {""}
    longest = max(map(len, known), default=0)
    found = _TOKEN.findall(text.lower())
    at = digits = 0
    while at < len(found):
        together, after = "", 0
        for to in range(at, len(found)):  # 'LH-204', 'lh 204' and 'Science Block' are one place
            together += found[to]
            if len(together) > longest:
                break
            if together in known:
                after = to + 1
        if after:
            at, digits = after, 0
            continue
        word = found[at]
        if _NUMBER.fullmatch(word):
            digits += sum(c.isdigit() for c in word)
            if digits > MOST_DIGITS:
                return False
        elif word in _WORDS or len(word) == 1 and word.isascii():
            digits = 0
        else:
            return False
        at += 1
    return True

# Exams

Under **Exams** the admin and the facility manager plan an exam period. OmniSpace finds the times, the rooms and who looks after them.

## The way of a plan

1. **Say what there is**: the exams (written, or a list from Excel or CSV: course, name, groups, students, minutes, department), the days, the starting times. *More* at an exam holds the department and students who need a room of their own.
2. **Work it out.** The plan shows times, rooms, invigilators, what is worth knowing, and a few figures.
3. **Try something else**, if you like. *Look for another plan* makes a second plan in which at least half of the exams are at another time. *Copy it to try something* gives you the same exams to change. *Figures, and another plan beside it* compares two plans and lists the exams that moved.
4. **Publish.** The facility manager asks for approval; the admin publishes, or sends it back with a remark. The right *Approve plans* lets somebody else do it (see [extra_roles.md](extra_roles.md)). Just before publishing everything is checked once more against the timetable, holidays, rooms, teachers and lists.
5. **Take it back**, if need be. What has not begun yet leaves the timetable.

*Print* prints what is on the screen, for one group or department if you have chosen one.

## What always holds

Nobody writes two exams at once: no group, and where there are lists of students, no single student who is in several groups. Every student has a seat. No room and no invigilator has two things at once. No exam on a holiday, on a day that is not allowed, or in a closed room. Whoever needs a step-free room gets one that is marked as step-free. An invigilator is not asked on a day off.

If that is not possible there is no plan, and the message says what stands in the way. If only invigilators are missing, the plan comes with a note.

## What is weighed

Days without an exam between two of a group, few rooms, one building for one exam, few empty seats, the same number of rooms for every invigilator, and one building a day for each of them. The number of exams a day holds for each group. A student in several groups can have more on one day; the plan says how many students that are.

## Students

This part needs attendance to be switched on, because the lists of students belong to it. Without the lists everything else works with numbers.

- **Students who need more time** (admin only): roll number, minutes more, step-free. They write at the same time as their group, in a room of their own that is booked for longer. The plan holds only how many they are, and other people do not see that room in it. If the groups have lists and an exam says how many need that room, a plan is published only when as many names are entered.
- **Who sits where** (admin, and whoever looks after a room, for that room only): neighbours come from different groups if an exam has several. The seats are worked out from the lists. When the plan is published they are written down, encrypted, so nobody's seat changes when somebody joins later. *Print* gives one page for each room, with a place to sign.
- **My exams**: a student sees their own time, room and seat, found by the email address in the list.

In many institutions every section counts from 1. So two students count as one person only if the roll number and the name (or, without a name, the address) are the same. Without either, a number of up to three characters counts for one group only.

*Forget everything about them* and *Delete all attendance data* also delete seats and needs.

## Limits

400 exams, 60 days and 6 starting times a day in one plan, 40 plans in all. The search takes about half a minute at most; if it ends early, the plan says that a better spread may exist. It does not know which questions are hard, and it does not check whether two exams of one student in different plans are too close, only that they are not at once.

The search is constraint programming with Google OR-Tools, in `backend/exams.py`; seats and needs are in `backend/exam_seats.py`. No AI model is involved, and nothing leaves the server.

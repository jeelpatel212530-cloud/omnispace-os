# Attendance

Agreed with Jeel on 26 December 2026. Until then OmniSpace stored no student names at all. Attendance needs a list, so
this part is **off until the institution's admin switches it on**, and it is built as a separate room with its own door.

## What it does

- **Students.** A teacher opens the class that is on, sees the list, and taps who is not there. Or tells the assistant
  "All present except 12, 15 and 31". The assistant shows what it understood and saves only after "yes".
- **Teachers and staff** say when they come and go. The admin and the facility manager see who is here today.
- **Smart attendance machines** (card, fingerprint, face) send only "this number came at 9:03". A student who is due in a
  class then is marked present, or late. The teacher sees that and has the last word. If the institution wants, the
  machine's list is taken over by itself when a class is over and nobody took attendance.
- **A code in class.** The teacher presses *Let students check in with a code* and shows the screen. Students scan it with their phone, signed in to
  OmniSpace. The code changes every 20 seconds and stops working when the window is closed. Students land on the list like with a machine: the teacher
  sees who and when, and has the last word. No place, no picture and nothing about the phone is asked for. **Honest limit:** somebody in the
  room can send the code to a friend within those seconds. The number of those who checked in stands beside it, so a look into the room helps.
- **Corrections.** For 7 days a student can say about a class "I was there", "I came late" or "I was excused". Only a choice, no words, so that
  nobody writes down why they were ill. The teacher or the admin decides; nothing changes before. After two answers they have to talk to each other.
- **Compare and forecast.** Per day, week or month, and departments, groups, courses, teachers (admin only), weekdays and hours side by side.
- **What is still possible.** From the classes left in the timetable: whether somebody can still reach the percentage that is needed, and where they
  probably end if they go on as they did.
- Attendance also tells OmniSpace that a room is really in use, and how many people are in it.

## What is stored

| What | Where | How long |
|---|---|---|
| Name and, if given, email of a student | encrypted with the institution's own key, in the list of the group | until the admin deletes the group |
| Roll number and P, L, E or A for one class | encrypted, without a name | 30 days at hand, then in the archive for 3 years (the admin chooses) |
| Sums per roll number and course | encrypted, without a name | as long as the group |
| Who needs more time or a step-free room in exams | encrypted, see [exams](exams.md) | until the admin removes it |
| Who sits where in a published exam | encrypted | until the plan is taken back or deleted |
| A question for a correction: roll number, class, what was and what should be | encrypted, without a name | 30 days after the answer |
| Staff: date, came, went | the times encrypted; that there is an entry for an email and a date can be seen in the database | the same |

A teacher can correct a class for 7 days, the admin for 30. Every correction notes who made it and when. When the admin has
corrected the day of a member of staff, a machine that sends its older list later does not change it again.
A roll number is the same student in capitals or not, so a list can be brought in again without losing anything.
A cancelled class never counts, also when it is cancelled after attendance was taken. If it takes place after all, it counts again.
One student can be forgotten completely, a group deleted, or everything at once.

Never: fingerprints, faces, photos, phone numbers, addresses, reasons for being ill.

## Who sees what

| | |
|---|---|
| Student | only their own attendance, and their own exams with room and seat |
| Teacher | the classes they teach, and who sits in an exam room they look after. A course without a named teacher can be taken by any teacher; who did it is always noted |
| Facility manager | who of the staff is here today. No students |
| Somebody whom the admin allows more | only what was allowed, see [extra roles](extra_roles.md). A class representative: the names of their own group, until the day after the class, and only until the teacher has taken it |
| Admin | everything of the institution |
| Platform owner and master admins | nothing, **also not when the institution has given them access** |

## Comparing and forecasts: what the numbers mean

- **Compared are classes, not students.** Sixty students who stay away from one lecture are one event. The range beside a percentage comes from how much
  the classes differ among themselves. With fewer than 5 classes nothing is said.
- **"Clearly lower" means hardly chance** (95 %, and stricter the more is compared), and at least 3 points. It does not say why.
- **The forecast is tried on the past first.** Six simple methods forecast what is known already; the simplest guess ("as last time") stays unless another one
  was at least 5 % closer. The page says how far off it was. The band should hold the number in 80 of 100 cases, as long as things go on as before:
  holidays, a strike or a new timetable are not in it. Fewer than 8 weeks: no forecast. Weeks with fewer than 3 classes are left out.
- **For one student** the range takes in that a few classes say little about somebody, and counts the last three weeks twice.
- **No decision is made by it.** Nobody is warned, marked or shut out by a forecast. It is a reason to talk to somebody in time.
- Tested with made-up numbers (`tests/test_attendance_trends.py`), not yet with the attendance of a real institution. The begin and end of the term
  are set under *Settings*; without them the forecast goes four weeks ahead and the timetable half a year.

## The assistant

"Show students whose attendance is below 75%", "Compare department-wise attendance" and "How does attendance develop?" are answered from the same numbers.

Sentences about attendance are understood by the program itself and never go to an AI service. The history of the
assistant keeps "(about attendance)" instead of the words. **Honest limit:** when somebody *speaks* in Chrome, the browser
turns speech into text at Google, before OmniSpace gets it. Say roll numbers, not names, or type.

## Connecting a machine

`POST /api/v1/connectors/{institution}/attendance` with the header `X-Connector-Key` (made under *Room sensors*, for attendance; a key for counting people is refused):

```json
{"events": [{"person": "21CS045", "at": "2027-01-05T09:03:00+05:30", "room": "LH-204", "direction": "IN"}]}
```

`person` is the roll number of a student or the number the admin gave a member of staff. `room` and `direction` can be left
out. The answer says how many were used, and why the others were not. It does no harm to send something twice: a second reading of a student within
5 minutes is the same one, and never the next class.
For staff at a machine that does not say in or out, the first time is coming and the next one is going; a second time within
10 minutes counts as the same.
A day of the staff ends at midnight. Somebody who comes at 22:00 and goes at 06:00 has a day without going and one that begins with going. Night
shifts are not supported yet.

Most machines come with software that keeps their list in a database on a computer of the institution (eSSL: one table
`DeviceLogs_12_2026` per month, ZKTeco BioTime: `iclock_transaction`). The campus program reads that list: save it under
*Attendance > Settings*, run `--setup`, choose *attendance*, and start it with `--every 5m`. It reads only the number, the time,
the machine and the direction, never a name or a fingerprint. Tested with a real MariaDB and PostgreSQL that hold tables like
these, not yet with a real machine.

## Which group sits in which class

1. The timetable says it: a column *group*, *section* or *batch*, or a sheet that is drawn as a week and named after the group.
   Several groups can sit in one class ("CSE 4A, CSE 4B", "CSE 4A & 4B"): attendance is taken for one after the other, and the
   list of classes says which one is still missing.
2. Otherwise the course says it: the admin writes down which courses a group has. If two groups have the same course and the
   timetable does not say which one it is, the teacher is asked once per class.

The institution must tell its students and staff what is recorded and why, and is responsible for having the right to do so.

# Correctness review, round 3 (for Codex)

From Claude, for Jeel, 26 December 2026. Your round 2 was right in all 13 cases. All are fixed, each with a test, and your own tests pass unchanged. This round is
about what is new since then. It is an ordinary review of correctness: does the program do what its own documents say? Nothing about attacking anything.

## Rules

- Branch `pilot-readiness` in `/Users/jeelpatel/OmniSpace`, newest commit. Work on a copy in a temporary folder, with invented data. Change nothing in the project folder:
  no code, no branch, no push, nothing in `data/`. Never the live site, never real passwords or keys.
- Claude fixes what you find. Please describe each finding as in round 2: what you did, what you saw, what you expected and from which document, the test, the place in the code.
- Results go to `/Users/jeelpatel/OmniSpace_test&guide_report/`: `codex_findings_round3.md`, `test_codex_round3.py`, `run_codex_round3.sh`.

## First

`bash run_codex_round2.sh pilot-readiness` in the report folder. All of it should pass. If something fails, that is the first finding.

## Then these, in this order

1. **Freeing empty rooms** (`docs/freeing_rooms.md`, `backend/live_release.py`). The worst mistake is to take the room from a class that is there. Try to get a room freed that the
   document says stays: a class that checked in, an exam under another name, a lab, a teacher who had less than five minutes to answer, a sensor that is broken or is read late, two classes
   directly after each other, a class over midnight, a class that was moved. Then the way back: the room was booked, used without a booking or closed for repairs meanwhile; two
   people press at the same moment; the tablet sends its presses late.
2. **Room numbers** (`docs/connect_your_data.md`, "The same number in several buildings"; `backend/room_names.py`, `backend/room_import.py`). Lists and timetables in the ways real
   colleges write them. No room may move, get lost or appear twice when the same list, a part of it, or the list of another building is read again, in any order.
3. **Timetables** (`backend/engines.py`, `backend/source_reader.py`). One sheet for each section, groups that share a lecture, times without AM or PM, days off. Read the same source twice:
   nothing may change. Read a changed one: exactly what the preview said may change.
4. **Days without classes** (`backend/days_off.py`), together with 1 and 3: a day is added after the timetable, before it, taken off again, overlaps another one.
5. **Attendance** (`docs/attendance.md`, `backend/attendance.py`). Percentages after a correction, a changed list, a cancelled class, a freed room; two groups in one class; a machine and a teacher
   who say different things. The numbers in the report, on the student's page and in the saved file must be the same.
6. **QR codes** (`frontend/qr.js`, `/api/v1/connectors/qr-scan`): a code of another institution, an old code after a room was renamed or deleted, a student who types a code instead of
   scanning it, a scan at the moment somebody else takes the room. Whoever may not do something in the room's details may not do it with a scan either.
7. **Saving** (`backend/persistence.py`): two people change the same thing at the same moment, on SQLite and PostgreSQL. Either both changes are there or one is refused with a reason.

Quality counts more than number. If a rule is not written down anywhere, list it as a question for Jeel, not as an error.

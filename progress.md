# Progress

What is done, what is being done, and how to carry on. Updated after every step.
Future work is in [future_work.md](future_work.md).

**Last update:** 29 December 2026. Everything is on `main` now, and nothing is deployed; see the top of [docs/handover.md](docs/handover.md)

## Who does what

| Who | Job |
|---|---|
| Claude | Writes the code, in this folder, in small commits on the branch `main` |
| Gemini | Live Chrome testing, small error fixes, the PDF report with screenshots, and all documentation |
| Codex | Independent test of the code |
| Jeel | Decisions, approvals, sign-ins, secrets |

## Rules everyone follows

- The live site stays suspended until the "Before launch" list in future_work.md is done.
- The platform owner and master admins see nothing of an institution until its admin allows it.
- Commit each finished step once its tests pass. Push only with Jeel's yes. Auto-Deploy is off in Render since 29 December, and a deploy needs its own yes.
- One person writes in `backend/` and `frontend/` at a time. Gemini fixes small errors only after "Build ready for testing".
- Never put passwords, keys or tokens in the code, in these files or in a chat.

## Done and saved in this folder

1. **Review and first fixes** (login needed everywhere, roles checked on the server, script injection, kiosk links, database errors shown instead of hidden).
2. **Render:** site suspended; `CONNECTOR_API_KEY` and `MASTER_OWNER_EMAIL` added; `JWT_SECRET` was there.
3. **Docker:** all 8 image fingerprints were made up, so no deploy could work. Real ones are in, the dead MinIO container is gone, and CI now builds the image. *Not yet proven by a real build.*
4. **Institution privacy:** one permission (ask, allow or refuse, take back) checked for every request in `backend/deps.py` (`platform_gate`) and `backend/platform_access.py`. Tests: `tests/test_institution_privacy.py`.
5. **One list of people** (`backend/people.py`): removing someone or changing their role works at their next request; the last admin cannot be removed. Tests: `tests/test_people.py`.
6. **Test institution:** `./.venv/bin/python scripts/test_campus.py`, then http://localhost:8010/test-login
7. **Gemini's fixes** of 17:55 reviewed and merged: right-sizing without invented advice, one institution's analysis no longer wipes another's, safer assistant questions, demo names removed from screens, first phone layout fixes. Still to improve: sideways overflow is hidden rather than fixed, the wet-lab button reports "blocked" for any error, reporting a fault still releases the room.
8. **Tests:** whole suite passing on SQLite and on PostgreSQL. Test tools are now in `requirements-dev.txt` (`pip install -r requirements-dev.txt` fixes the `httpx2` error).

9. **Rooms, timetable, booking, calendar and CSV import, repairs, buildings, visitors:** rooms follow the timetable and the clock; booking with chosen times and no clashes; weekly classes and Indian time in calendar files; CSV that is checked first and then imported; anyone can report a fault and every repair has a due time; edit and delete buildings and rooms; nothing invented. Tests: `test_rooms_and_time`, `test_booking`, `test_calendar_import`, `test_csv_timetable`, `test_repairs`, `test_buildings_and_rooms`, `test_generated_plans`, `test_visitors_and_tablet`.
10. **Storage:** one database row per record, each institution separated by the database itself, several workers, a change is saved completely or not at all, encrypted backups with a tested restore, keys outside the database. Tests: `test_saving`, `test_storage_postgres`, `test_encryption_and_backup`. Settings and upgrade steps: README.
11. **Speed at campus size** (1,500 rooms, 20,000 classes, 180,000 sensor readings): a check-in took 1,225 ms, now about 9 ms on the server. Sensor readings are added up per room and hour and kept 400 days, no longer in memory.

Four AI testers used the test institution (owner, staff and students, an attacker, a usability reviewer). Codex then tested access and accounts: 15 findings, in `codex_findings_round1.md` in the report folder.

12. **Storage limits:** archive for old records, messages with retries, shared request limits, late-repair message, a real file to move to an own server. Tests: `test_archive`, `test_messages`, `test_request_limits`, `test_encryption_and_backup`.
13. **Codex's 15 findings** about access and accounts. Tests: `test_access_round1`.
14. **Assistant, voice, energy, emergency overview, notifications:** one set of code for typing and speaking; answers from the institution's own data; books, cancels, finds rooms, reports faults; asks when it is not sure which room; a question never changes anything. Energy shows only what was measured or written down. Code: `backend/assistant.py`, `backend/assistant_reading.py`. Tests: `test_assistant`, `test_assistant_reading`, `test_energy_and_emergency`, `test_notification_settings`, `test_voice_script`.
15. **Screens rebuilt:** the right institution first, each role sees only what it can use (one table in `frontend/roles.js`), plain words, keyboard, phone. New: booking with free rooms, timetable by day, a student's fault report, repairs with due time, edit buildings, older records, sensor keys, people and permissions. Tests in a real browser: `tests/e2e/test_daily_jobs.py` (25 jobs).
16. **No invented people:** every installation began with two made-up master admins and demo people at real-looking addresses, so the owner of such an address could have signed in as them. They are gone, also from data saved earlier.
17. **Every button pressed as every person** (nine views, about 790 buttons, `tests/e2e/test_every_button.py`): none is refused, nothing crashes, nothing is too wide. Error messages that had technical words are plain sentences now (`tests/test_plain_words.py`).
18. **Facility managers can book rooms** (Jeel, 26 December); they never move somebody else's class.
19. **Security check of outgoing requests and sizes** (26 December):
    - An address somebody types in (calendar, webhook, mail, voice, AI or storage server) could lead this server into its own internal network, by a redirect or by a name that changes. All of them now go through `backend/outbound.py`, which checks the address before, at every redirect and where the connection really arrived. On an institution's own server (`DEPLOY_MODE` onprem or byoc) its internal addresses are allowed. Tests: `test_outbound`.
    - Every text has a size limit and a request can hold 15 MB (`backend/routers/body.py`). One long text could keep the server busy for 26 seconds. Tests: `test_size_limits`.
    - The browser now runs only the app's own script files, so text that gets into a page can never run as a script.
    - One institution's broken AI server no longer switches off the shared one for everybody.

20. **Bring your own cloud and connect your data** (Jeel, 26 December; design: `docs/connect_your_data.md`). An institution's admin connects what it already has, under *Import a timetable > From your own system*:
    - Excel, CSV, a link to a Google Sheet or a file, or a database (PostgreSQL, MySQL/MariaDB, SQL Server), also inside the campus with a small program that needs no open port. OmniSpace finds the right table, shows what it understood, and reads it again by itself. It only ever reads. If suddenly much is missing, it asks first.
    - Backups into the institution's own cloud every day, encrypted with a key only it has.
    - Its own server or cloud account: `deploy/own-cloud/README.md`.
    - Tests: `test_source_reader`, `test_source_databases` (real PostgreSQL and MariaDB), `test_sources`, `test_own_cloud_backups`, `test_own_cloud_server`. *Not proven yet: a real SQL Server, a real start on a rented machine.*
21. **Live test part 2 by Gemini** (26 December): 89 checks, 79 passed, 0 failed, 10 not possible in its setup (phone width, real microphone, real Google sign-in, real sensor). Phone width is covered by the browser tests. Report and user guide are in the report folder.

22. **Security test by Gemini** (26 December): seven findings, none severe, all fixed. Tests: `test_security_findings_gemini`. One changes how people work: only the admin or the facility manager approves a visitor pass now, a teacher can no longer approve their own visitor.
23. **Attendance of students and staff** (Jeel, 26 December; agreement: `docs/attendance.md`). Off until the institution's admin switches it on.
    - A teacher taps who is absent, or tells the assistant "All present except 12, 15 and 31". It shows what it understood and saves only after "yes". Lists of students come from Excel or CSV, one file for all sections.
    - Teachers and staff say when they come and go; the admin and the facility manager see who is here.
    - Attendance machines (card, finger, face): only a number and a time, sent directly or by the campus program, which reads the database of the machine's software every few minutes. The teacher has the last word.
    - Names are encrypted, the platform team can never open this part, and nothing about it goes to an AI service or is kept in the assistant's history.
    - Code: `backend/attendance.py`, `attendance_reading.py`, `attendance_assistant.py`, `routers/attendance.py`, `frontend/attendance.js`. Tests: `test_attendance`, `test_attendance_reading`, `test_source_databases`, and `attendance_from_the_list_to_the_report` in the browser. *Not proven yet: a real machine.*

24. **Codex round 2** (26 December): all 13 findings were real on the newest commit too. All are fixed, each with a test that failed first; Codex's own tests pass unchanged. Tests: `test_findings_codex_round2`, `test_a_room_in_use`, and two browser tests. New for people:
    - A "yes" to a much smaller timetable applies exactly what was shown, and works for the campus program and for an empty timetable.
    - A class that had to leave its room for an exam stays where it was moved to, until the timetable itself says something else. A new time that runs into somebody's booking is told to the admin.
    - A list of rooms also changes building, floor and kind of room. A lab or server room does not lose its protection by an import.
    - A room that a colleague is using without a booking (Jeel's decision of 26 December, see `docs/handover.md`): refused, other rooms offered, and the colleague is told. The test institution has a second teacher for this.
    - Found on the way: a column like "Caretaker name" was taken for the name of a room. Fixed.

25. **Claude's own second reading** (26 December, evening), before a real college uses it. Each fix has a test that failed first:
    - **One list for each section.** Importing the list of 4B cancelled classes of 4A that have the same subject, and took a shared lecture away from
      4A. Now a file is only about the sections named in it, a shared lecture is one class with both groups, all sheets of a file are read at once, and
      the preview names what would be cancelled.
    - **2:00 typed in Excel** became two in the night, because Excel keeps it as 02:00. "5:30 to 7:00" was lost. Both are right now, also for period times.
    - **The ground floor** is a floor of its own; "First floor", "II", "GF" are understood. Ground and first floor were the same before.
    - **A-101 is A101**, if there is only one room it can be, and the preview says it.
    - **Attendance:** new list with other capitals no longer wipes the percentages; groups that sit together are taken one after the other; a cancelled
      class never counts; a machine no longer undoes what the admin corrected; a finger put down twice is not leaving; C and C++ are two courses; a list
      without a group asks for it before saving.
    - **The assistant** understood "except 2 all present" and "2 aur 3 chhodkar sab present" as "everybody is present". Now the right way round.
    - **Docker:** all steps of the Dockerfile work without Docker (Python 3.12, its package list, its files, a user without rights, production settings).
    - **CI** on GitHub would have failed at the first push (a missing permission of its test database).

26. **Days without classes** (Jeel, 26 December): holidays and vacations, entered once by the admin or the facility manager under *Timetable*. Weekly
    classes make a pause and come back when the day is taken off the list; bookings, exams and classes with their own date stay. The assistant knows them
    ("is 14 January a holiday?"). Code: `backend/days_off.py`. Tests: `test_days_off`, and `a_holiday_makes_a_pause` in the browser.

27. **Every building has a room 101** (Claude's reading, 26 December, night). In one list the second 101 was left out; with one list for each building, importing Block D
    **moved** the rooms of Block C. Now they are C-101 and D-101, by themselves, and everything that is known about the old 101 stays with it. Timetables,
    calendars, building plans, sensors, machines and the assistant understand "101" with its building in any usual way, and ask or name it when nobody
    says the building. When it could also mean that a room moved, the preview says so and lets the admin choose.
    - Lists of rooms without a column for the building: one sheet for each building or floor is read at once, or the admin says the building once.
    - "Find a room for 40 students" no longer answers about room 40. "DBMS+Lab" and "DBMS + Lab" are one group again.
    - Found by Gemini in the live test: A101 in Academic Block A counted as another 101, so the first list was renamed at once. Fixed: its letter is on the door.
    - Code: `backend/room_names.py`, `backend/room_import.py`. Tests: `test_same_room_numbers`, and `every_building_has_the_same_numbers` in the browser.

28. **Security logs for more than a year** (26 December, found while checking the data notice against the code): who of the platform team looked, who allowed it, and
    who changed whose rights was cut by number (500, 150 and 100 lines). Now nothing younger than 400 days goes. Tests: `test_saving`.

29. **Freeing empty rooms safely** (Jeel, 26 December: live release from day one). A full class loses its room no more because the teacher forgot to check in:
    a room is freed only when a sensor in it saw nobody, or when this class always checks in and today did not. Never during an exam. The teacher is asked
    after 10 minutes, the room is freed after 15 at the earliest, and "We are here" gives it back. One choice for all buildings.
    Not proven with real sensors. How it works: [docs/freeing_rooms.md](docs/freeing_rooms.md). Code: `backend/live_release.py`. Tests: `test_live_release`,
    and `empty_rooms_are_freed_and_given_back` in the browser. Written by the other Claude session, checked and taken over here.

30. **Extra roles count** (Jeel, 27 December: "fix it ASAP"). Before, an admin could allow and forbid things under *People and permissions*, and nothing asked them.
    Now there are fifteen things, each with a sentence that says what it is and who can do it anyway. What is forbidden is refused by the server and gone from
    the pages; what is allowed works, at once, also through the assistant and the QR codes. The admin can always do everything. Example: a class
    representative is a student who books rooms and takes attendance for their own group. How it works: [docs/extra_roles.md](docs/extra_roles.md).
    Code: `backend/extra_rights.py`. Tests: `test_extra_rights`, and in the browser `extra_rights_count_at_once` and
    `no_right_opens_a_page_that_is_refused` (each right alone, every page). Not possible: an extra role for one building or one department alone.

31. **The specification "Campus Operating System"** (Jeel, 28 December: check it before the deploy, build what is missing). Nearly everything was there. New: computers of the institution do the
    heavy work (`backend/campus_computers.py`, `backend/solving.py`, [docs/campus_computers.md](docs/campus_computers.md)); everybody sees a building flat and in 3D and finds the way inside and to it
    (`backend/way_inside.py`, `frontend/way.js`); questions about rooms in Hindi and Gujarati and "And tomorrow?" (`backend/other_languages.py`); attendance by semester; 3D model as glTF; department of a
    building; closing a whole building; changes sent from other websites are refused. Tests: `test_campus_computers`, `test_way_inside`, `test_other_languages` and additions in six others.
    Section by section: [docs/FEATURE_MATRIX.md](docs/FEATURE_MATRIX.md). Measured: [docs/TEST_REPORT.md](docs/TEST_REPORT.md).

32. **Three additions** (Jeel, 29 December, before the test of the graphics card and the deploy).
    *Own roles*: whoever may do it makes roles for the people in their charge, with no right that they have not got themselves; whoever adds somebody is in charge of them (`backend/in_charge.py`, [docs/extra_roles.md](docs/extra_roles.md)).
    *Other places*: playground, parking, sports complex, hostel, cafe, swimming pool, canteen and fourteen more, with opening times, courts that are booked, and the assistant (`backend/amenities.py`, [docs/places.md](docs/places.md)).
    *Buildings from drawings*: DXF, PDF, SVG, scans and photos; walls by geometry, names by a language model that sees pictures, on the institution's own computer or, with a tick for each drawing, a service outside
    (`backend/plan_files.py`, `plan_sight.py`, `plan_reading.py`, [docs/plans_from_drawings.md](docs/plans_from_drawings.md)).
    Tests: `test_in_charge`, `test_rights_attacks`, `test_amenities`, `test_plan_reading`, and four jobs in the browser. Codex and Gemini test them in a second round.

33. **A detailed 3D view of buildings** (Jeel, 29 December), on the branch `claude/detailed-3d-view` until Jeel has seen it. From outside, one floor open with furniture, and *Stand inside* to walk through the rooms, with the way as a line on
    the floor. Three.js is in `frontend/vendor/` and loaded only when somebody opens 3D; the simple view stays. Code: `frontend/building_shapes.js`, `building_furniture.js`, `building_light.js`, `building_fine.js`, `building_pictures.js`, `building_3d.js`. After the first pictures Jeel chose more detail first: light, fine furniture, walls, surroundings. Tests: `test_building_3d`, `tests/e2e/test_detailed_3d.py`.

Gemini's fixes from live test part 1 (25 December, 51 of 64 checks passed, 13 had no screen yet) are merged. Its unfinished rooms draft is kept on the branch `gemini-rooms-draft`.

Compared with `main`, no feature is lost. Two old addresses were replaced on purpose: emergency grants and "service provider" access are now ask, allow or refuse, take back.

The plan of 26 December, the test briefs and the reviews are in the folder with the guides and reports, beside this one on Jeel's Mac.

## Next, in this order

| Part | Who | State |
|---|---|---|
| Live test part 3 in Chrome. The text is in the folder with the guides and reports | Gemini | Done on 27 December: QR codes 10 of 10, a break 2 of 3 (F-09 needs an hour; the tests do it). Guide, pilot plan and report are compared with the program and right. Section 5h: 6 of 6 on 27 December, and the guide, the pilot plan and the report say what round 3 changed. Nothing left here |
| Fix what part 3 finds | Claude, directly in this folder | All fixed. Since 26 December, late: QR codes have their own section again (`7e9e45c`; Jeel missed them after the screens were rebuilt); a break does not cost a class its room (`2cd815e`); wet labs and server rooms are never freed (`19394d0`); typing a room number frees no colleague's room, and a closed room cannot be occupied (`d5ffb14`); the codes and the Wi-Fi program name the encrypted address behind Render or Caddy (`ba88f1b`) |
| Correctness review, round 3 | Codex; Claude fixes | Codex found 18 things on 27 December, all real. Fixed, each with a test in `tests/test_findings_codex_round3.py` (`d6f035a`, `f4a1761`, `844e13a`, `594934f`). Codex's own 49 checks and the 16 of round 2 all pass on the fixed version, on SQLite and PostgreSQL. About saving Codex found nothing lost |
| Made-up days | Claude | New on 27 December: `tests/test_random_days.py` plays days of a small college at random (bookings, exams, scans, tablets without a connection, sensors, repairs, holidays, attendance) and checks after every step that the rules hold. More than 500 days played, two errors found that no list of cases had: a class lost its room after a check-in in the last 15 minutes before the next class, and a late press on a tablet checked in a class that had not begun. Both fixed. `RANDOM_DAYS=200` plays more. `tests/test_random_timetables.py` does the same with timetables that are read one after the other, and works out a second time what must be in the calendar: more than 1,000 played, three small errors with two connected lists found and fixed, one of them only on PostgreSQL (the same list read again looked like corrections) |
| First real Docker build, without a deploy | Jeel ran `scripts/docker_check.sh` in VS Code | Done on 27 December, `c7f2fc4`: everything good. The image (340 MB, also for Render's kind of processor), the shared service, the own server and the own cloud start with PostgreSQL and HTTPS; backup, restore and a restart work |
| Extra roles count | Claude; Gemini tests them (section 5i of part 3) | Done on 27 December, item 30. Live test: 9 of 9 passed; the phone size, which Gemini cannot open, is in `nothing_is_too_wide_on_a_phone`. From its pictures: lists to choose from looked small in Safari, and "Forbid 0 permissions?" is a proper sentence now |
| First deploy with the site still closed | Claude, with Jeel's OK | Prepared and rehearsed on 28 December: [docs/first_deploy_render.md](docs/first_deploy_render.md). Jeel enters the settings, then says yes |

## How to carry on in a new session

1. Read this file, then future_work.md and docs/handover.md.
2. `./.venv/bin/pip install -r requirements-dev.txt`, then `scripts/check_all.sh` after each change and `scripts/check_all.sh full` before each commit (the browser tests need `playwright`; they start their own server and test institution).
3. [docs/handover.md](docs/handover.md) holds what the last session learned about working with this folder, with Gemini and with Codex.
4. Continue with the first unfinished row above.

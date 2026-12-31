# Tests and measurements

28 and 29 December 2026, branch `claude/campus-pilot-dec28`. Only what was really run stands here, with its result. "Measured" means on the day and the computer named; "estimated" is said where it is one.

## Tests

| What | Where | Result |
|---|---|---|
| All tests on SQLite | Cloud computer, Linux, Python 3.12 | 1,389 tests at night, after the findings of Gemini and Codex: 1,367 passed, 22 left out because they need another database |
| The same on PostgreSQL 16 and MariaDB 10.11, with an ordinary role | The same | 1,373 passed in the evening, none left out |
| Made-up days of a small college | The same | 40 days played, every rule kept |
| Style, types, security patterns, pages and their versions (`scripts/check_all.sh`) | The same | Passed |
| Known weaknesses of packages (`pip-audit`) | The same, afternoon | None |
| Backup, put back, compared | The same, afternoon | Identical |
| Data of `main` with this version | The same, afternoon | Nothing lost, 10 of 10 checks from outside ([first_deploy_render.md](first_deploy_render.md)) |
| Real server, the real program for the campus, over HTTP | The same, evening | Connected after 0.6 s; rooms, a description of a building and a question worked out by the program; none failed. The language model was a stand-in |
| Everything on GitHub, version `33b0bcb`: Docker image, all tests on SQLite and PostgreSQL, putting a backup back, browser | GitHub, run 52342138241 | Passed. Browser: 6 of 6 scenarios, 49 of 49 daily jobs, every button as each of 9 kinds of people without an error of the server |
| After the findings of Gemini and Codex, version `875f7ce`: Docker image, all tests on SQLite and PostgreSQL, putting a backup back | GitHub, run 52363578213 | Passed |
| Browser, version `eace226` | GitHub, run 52371505704 | Passed: 6 of 6 scenarios, 49 of 49 daily jobs, every button as each of 9 kinds of people without an error of the server |
| **Own server, installed from the guide**, version `ff9676d`, and again `875f7ce` after the findings of Gemini and Codex: a fresh computer with 4 processors, 16 GB and no graphics card; the internet is taken away after the installation | GitHub, runs 52355467532 and 52363587727 | Passed: signing in with the code, a building, a teacher, a booking, 150 classes in 0.6 s, a document. After every program was killed at once, and after the database was deleted and the backup put back, everything was there. No error in any log |
| The language model there, `qwen3:4b-instruct` | The same runs | 5 of 5 questions right both times, all by the model, 38 s and 61 s in the middle. The Spanish and the Hindi question were understood and answered in English |

The run before found one real mistake: on a phone the words "Without steps" beside a tick box stood outside the screen. Corrected.

A run of the own server before (52351142223) was not good: the model answered 3 of 5 questions right. It calculated a fine ("5 days at 2 rupees are 10") and the check on numbers threw that away, and it said "I do not know"
although the document was there. Now it may multiply when both numbers stand in the answer, is told once when a number is wrong, and is shown a document that it did not look for. Two tests failed only between 23:00 and midnight, because
their class went over midnight; the tests are corrected.

On 29 December all tests on SQLite ran with the clock set to other moments, from December 2026 to December 2027, at different hours. Three tests would have failed later: one on the first of a month before 5:30 in the morning,
one from the end of January on, because it had a fixed date, and one whenever the clock showed 35 minutes, because the model may use the numbers of the time it is told. All are corrected. In the app one place took the day in London for the day at the institution: a timetable with a date for each class lost the classes
of the evening west of London. Corrected; it changed nothing in India.

### 30 December, branches in other places (`claude/branches-worldwide`)

| What | Where | Result |
|---|---|---|
| All tests on SQLite | Cloud computer, Linux, Python 3.13 | 1,566 passed, 23 left out because they need another database |
| The same on PostgreSQL 16 with an ordinary role | The same | 1,584 passed, 5 left out (MariaDB) |
| The same on PostgreSQL 16 and MariaDB 11.8, with and without encrypted connections (30 December, afternoon) | GitHub, for every push to `main` | none left out; the run fails if one is |
| Every page of two branches, with everything in memory and with nothing | The same | The same answers |
| Browser | GitHub, runs 52694064993 and 52696629108 | 6 of 6 scenarios, 54 of 54 daily jobs, every button as each of 11 kinds of people without an error of the server |

Not tested: Render and Neon themselves, a real phone, an organisation with real branches.

### 29 December, places, own roles and plans from drawings

| What | Where | Result |
|---|---|---|
| All tests on SQLite, version `3dc7b09` | Cloud computer | 3,208 tests: 3,185 passed, 23 left out because they need another database |
| The tests for PostgreSQL 16, among them two servers with four workers each that change rights at the same moment | The same | Passed |
| Trying to get more rights than one has: about 1,300 requests, 480 random steps | The same | All refused. On the way two gaps were found and closed ([extra_roles.md](extra_roles.md)) |
| Reading plans | Cloud computer and GitHub | [plans_from_drawings.md](plans_from_drawings.md), with what does not work |
| Browser, version `02f8d51` | GitHub, run 52474519705 | Passed. The run before, on `3dc7b09`, found that the tablet at a door stayed empty; corrected, with a test for every page |
| Known weaknesses of packages (`pip-audit`) | GitHub, run 52471710188 | **Failed** for Pillow 13.0.0 (CVE-2026-137940), without a corrected version. The check stayed on, without an exception. Pillow was replaced by OpenCV the same day, see the next lines |
| The same 132 drawings read with Pillow and with OpenCV | Cloud computer | Rooms at the right place: 1,753 of 1,936 before, 1,807 after (1,786 with the new library alone, the rest from two rules that the comparison showed to be too strict). Rooms that are not there: 194 before, 170 after |
| `pip-audit` on `requirements.lock` without Pillow | Cloud computer | No known vulnerabilities found |
| Everything with OpenCV, version `3130d8a` | GitHub, runs 52495402950 (all tests, `pip-audit`, Docker image), 52495411745 (browser) and 52495428832 (plans) | Passed. Browser: 6 of 6 scenarios, 52 of 52 daily jobs, every button as each of 9 kinds of people, no error of the server |
| An own server without internet, version `f5576af`: installed from the guide, a first day, a restart, a lost disk and its backup | GitHub, run 52498721757 | Passed. It also reads a picture of a floor plan now, 6 of 6 rooms in 3 seconds |
| 81 pictures of every kind (PNG, JPG, WebP, TIFF, BMP, GIF; colours, grey, transparent, 16 bits, several pages, turned phones), opened with both | Cloud computer | 78 the same. Two with 16 bits are better now: Pillow made them white. One is refused now with a clear message: a grey TIFF with transparency, which hardly any program writes |

### 29 December, evening: third round of Codex and Gemini, and a graphics card

| What | Where | Result |
|---|---|---|
| Jeel's run of the notebook on a Tesla T4 with 16 GB, version `c874992` | Google Colab | 47 pieces of work, none failed; both language models completely on the card. `qwen3:4b-instruct` 44 of 47 right, 1.6 s in the middle; `qwen3:14b` 44 of 47, 3.6 s. 200 classes planned in 12.7 s. **One thing failed:** a building drawn by the model was refused at publishing. Corrected |
| Reading plans again after the corrections, the same 132 drawings | Cloud computer | 1,800 of 1,936 rooms at the right place, 169 that are not there (before 1,807 and 170) |
| Four real drawings from Wikimedia Commons, walls alone, version `7976042` | GitHub, run 52523067298 | Dormitory 7 of 12, school 2 of 10, house 2 of 13, sketch 3 of 7 (before 0). The dormitory came out 117 m long, because small pieces of walls counted like rooms. Corrected |
| All tests on SQLite after the corrections | Cloud computer | 3,383 tests: 3,360 passed, 23 left out because they need another database |
| Browser, version `7976042` | GitHub, run 52523057689 | Passed: 6 of 6 scenarios, 52 of 52 daily jobs, every button as each of 9 kinds of people, no error of the server |
| Own server without internet, with a real language model | GitHub, run 52523062882, version `7976042` | **Failed:** 3 of 5 questions right. The Hindi one was answered from the timetable instead of the document, and a good Spanish answer was lost. Both came from a correction of the same evening |
| The same after the correction, version `9d2e323` | GitHub, run 52525031234 | Passed: 5 of 5 right, each in the language of the question, 49.5 s in the middle without a graphics card |
| 80 drawings of a second program, with doors that swing, windows, gaps and colours | The same | 781 of 786 rooms, 4 that are not there. Before the correction about 7 of 10 where doors swing |
| Each finding of the third round, as a test (`tests/test_findings_round3.py`) | The same | Passed |

A test was written before the code for everything that is new. One test of the afternoon was wrong itself (it looked past the wall between institutions) and was corrected, not switched off.

### 30 December, the year calendar and the animations (from the branch `claude/festive-animations`)

| What | Where | Result |
|---|---|---|
| All tests, on SQLite and on PostgreSQL 16 | Cloud computer | Passed |
| Flashing: all 32 drawings of the new look and two own ones, 9 seconds each with a touch, as a strip and over the whole page. Counted is every spot that changes its brightness by a tenth more than three times a second and back, also when only something moves past it, in the worst third of the picture (WCAG 2.3.1 allows a quarter of it to flash at the same moment) | The same | First count: five drawings trembled for a second after a touch, because their speed changed while they ran (dragon, concert, eggs, harvest, peacock). Corrected, and `b.run()` in `festive/run.js` keeps new ones from it. Now 27 % for the kites that sweep over the page, 21 % for the boats, under 20 % for all others; no part of a picture flashes as a whole more than three times a second |
| Words over it: muted text over the drawings behind the page | The same | At least 4.5 to 1, except for single points where two snowflakes meet |
| Browser: from the form to everybody, every page of a student and an admin on a laptop and on phones (390 and 360 wide), exams, attendance, emergency notice, standing still, hidden, off, less motion, own picture, sign-in page, door tablet | GitHub, run 52691719373 | 10 of 10. The run before stopped at three mistakes in the checks themselves |
| Everything else, version `56a3846` | GitHub, run 52692733432 | All tests on both databases, the Docker image, the 3D view: passed. The browser found two mistakes: the days of the calendar were too small for a finger, and a platform owner who may change things was refused in the calendar. Both corrected, and both have a check |
| The browser once more, version `b7d36ed` | GitHub, run 52697636910 | Passed: 6 of 6 scenarios, 52 of 52 daily jobs, every button as each of 9 people, the 3D view, the animations 10 of 10 |
| The new look in the app, joined with the branches of `main`, version `626ca02` | GitHub, run 52721264648 | 13 of 13: also the opening over the whole page once a day, that it stays away from whoever works or asked for less motion, the goddess of the fifth norta, an own animation with its opening. The run before stopped at a mistake of mine: the panel of a room beside the map was taken for an open window, so no opening came on a laptop |
| Speed of a strip on the screen of a phone, without a graphics chip | The same run | One picture 1.0 thousandths of a second in the middle of all drawings, 2.8 at most. Processor made 6 times slower: 4.1 and 9.5; the page itself goes on drawing at least 26 times a second, and every drawing makes itself simpler |
| The opening over the whole page, processor made 4 times slower, no graphics chip: worse than phones in use | The same run | All 32 draw without an error, most with 10 to 30 pictures a second. Three to six of them, for example Navratri and Ganesh Chaturthi, end as a still picture that changes softly at a touch. Which ones depends on the computer of the test |
| What is loaded because of one animation | The same run | 156 KB, about 70 to 90 KB where the server packs it; of the 32 drawings only the one of the day |

A real phone has not been measured yet.

### Which kinds

| Kind | Where |
|---|---|
| Rules of planning | `test_allocation`, `test_random_timetables`, `test_exams`, `test_exam_seats`, `test_random_days` |
| Geometry | `test_building_plans`, `test_generated_plans`, `test_way_inside` |
| Addresses, rights, institutions | `test_access_control`, `test_institution_privacy`, `test_extra_rights`, `test_hardening_gate` |
| Database, saving, restart | `test_storage_postgres`, `test_saving`, `test_encryption_and_backup`, `test_large_files` |
| Attacks | `test_outbound`, `test_size_limits`, `test_request_limits`, `test_security_findings_gemini`, `test_findings_codex_round2` and `3` |
| Model: wrong tool, invented number, orders in a document, no answer, broken answer | `test_ai_models`, `test_cloud_choice`, `test_supervisor`, `test_knowledge`, `test_campus_computers` |
| Browser | `tests/e2e` |

## Measurements

### Planning, compared with a careful person who has a list

`python -m tests.planning_benchmark`, made-up classes, four processors. "By hand" gives one class after the other a free room and never goes back.

| Classes | Way | Without a room | Empty seats in an hour of class, on average | Time | Rules broken |
|---|---|---|---|---|---|
| 220 in 27 rooms | First room that fits | 0 | 20.4 | at once |  |
| 220 in 27 rooms | Smallest room that fits | 0 | 8.9 | at once |  |
| 220 in 27 rooms | Largest class first | 0 | 8.9 | at once |  |
| 220 in 27 rooms | **OmniSpace** | 0 | 8.8 | 12.3 s | 0 |
| | *OmniSpace says:* | proven: no more classes fit | | | |
| 400 in 27 rooms | First room that fits | 14 | 20.1 | at once |  |
| 400 in 27 rooms | Smallest room that fits | 14 | 12.6 | at once |  |
| 400 in 27 rooms | Largest class first | 15 | 11.6 | at once |  |
| 400 in 27 rooms | **OmniSpace** | 2 | 12.1 | 15.5 s | 0 |
| | *OmniSpace says:* | proven: no more classes fit | | | |
| 600 in 50 rooms | First room that fits | 17 | 16.9 | at once |  |
| 600 in 50 rooms | Smallest room that fits | 12 | 9.6 | at once |  |
| 600 in 50 rooms | Largest class first | 13 | 9.1 | at once |  |
| 600 in 50 rooms | **OmniSpace** | 8 | 9.6 | 15.6 s | 0 |
| | *OmniSpace says:* | perhaps more would fit with more time | | | |

| Exams | Time | Planned | Rules broken |
|---|---|---|---|
| 40 exams, 10 groups, 12 days | 0.6 s | 40 of 40 | 0 |
| 150 exams, 30 groups, 19 days | 8.6 s | 150 of 150 | 0 |

**What it says:** with many free rooms a list does as well. When rooms are scarce, 14 classes stay without a room by hand and 2 with OmniSpace, in the same 27 rooms. The empty seats are then about the same,
because more classes sit somewhere. A person would need hours for such a list; that is an estimate.

### Answers of the server

`python -m tests.benchmarks`. Linux-6.18.44-fc-v5796-x86_64-with-glibc2.39, Python 3.12.3, one worker, SQLite. Asked from the same computer, so without a network.

**27 rooms**

| What | Asked | Middle | 95 of 100 within | Refused or failed |
| --- | --- | --- | --- | --- |
| Everything a page needs (`/state`) | 60 | 13 ms | 17 ms | 0 |
| Free rooms | 60 | 7 ms | 9 ms | 0 |
| A question to the assistant, without a model | 60 | 14 ms | 18 ms | 0 |
| Tasks and approvals | 60 | 7 ms | 8 ms | 0 |
| Look ahead | 60 | 47 ms | 69 ms | 0 |
| Booking a room (saved) | 60 | 10 ms | 13 ms | 0 |

**427 rooms**

| What | Asked | Middle | 95 of 100 within | Refused or failed |
| --- | --- | --- | --- | --- |
| Everything a page needs (`/state`) | 30 | 27 ms | 37 ms | 0 |
| Free rooms | 30 | 20 ms | 29 ms | 0 |
| A question to the assistant, without a model | 30 | 32 ms | 56 ms | 0 |
| Tasks and approvals | 30 | 8 ms | 9 ms | 0 |
| Look ahead | 30 | 46 ms | 75 ms | 0 |
| Booking a room (saved) | 30 | 23 ms | 33 ms | 0 |

**Many people at once, 427 rooms**

Nine of ten requests read, one books a room. Nobody waits between two requests, so one line here stands for many more real people.

| At once | Requests a second | Middle | 95 of 100 within | Server errors |
| --- | --- | --- | --- | --- |
| 1 | 36 | 25 ms | 49 ms | 0 |
| 10 | 28 | 192 ms | 1174 ms | 0 |
| 40 | 23 | 775 ms | 4046 ms | 0 |

After all of this the server used 141 MB of memory and had computed for 00:00:37 (minutes:seconds). The database was 2.2 MB.

**What it says:** one process answers 23 to 36 requests a second. If a person asks for something every 20 seconds, that is enough for about 500 people at the same time; **this is estimated**. Render's free
plan has a much weaker processor than this computer, so expect clearly less there. It was not measured.

### Buildings

Middle and 95 of 100 within, on the same computer:

| | 4 floors, 58 parts | 20 floors, 522 parts |
|---|---|---|
| Drawing it from the finished description | 0.8 ms | 4.2 ms |
| Checking every rule | 0.3 ms | 2.8 ms |
| The way to a room | 1.3 ms | 13.7 ms |
| 3D file (glTF) | 2.2 ms, 94 kB | 21 ms, 847 kB |

The phone or computer of the person draws the 3D picture. **No real phone was measured.** What was measured is the worst case: a browser without any graphics chip (GitHub's computer with four processors, a window as large as a phone, 29 December,
`tests/e2e/test_detailed_3d.py`), where the processor has to do all the drawing. The view chose its fastest setting there by itself.

| Detailed view | Triangles | Getting ready | One picture while it is turned (several runs) |
|---|---|---|---|
| 3 floors, from outside | 17,000 | 0.1 to 0.2 s | 31 to 68 ms |
| 3 floors, one floor open with furniture | 46,000 | 0.1 s | 43 to 96 ms |
| 3 floors, standing in a room | 49,000 | below 0.1 s | 55 to 126 ms |
| 6 floors with 120 rooms, from outside | 73,000 | 0.2 to 0.5 s | 63 to 137 ms |
| 6 floors, one floor open with furniture | 101,000 | 0.1 s | 58 to 126 ms |
| 6 floors, standing in a corridor | 107,000 | below 0.1 s | 91 to 210 ms |

GitHub gives a faster or a slower computer by chance, so the same version takes twice as long on one day as on another. 50 ms are 20 pictures in a second, 150 ms are 7. Even without a graphics chip it can be used, but not smoothly. A phone has such a chip, so it should be clearly faster; that is expected, not measured. The first time, 137 kB are loaded besides (compressed; 552 kB
where nothing compresses). The thirteen files of the view itself are about 124 kB more, compressed (74 kB before walking, own content and the editor came on 30 December).

**Walking and own content, 30 December.** The speed is the same as in the table: what an institution adds draws one more surface each, and nothing is calculated for things on another floor. The program without a browser (`tests/building_play_check.cjs`) walks to
152 rooms in 15 buildings, up stairs and by lift, never through a wall. A real browser walked with the keys and with a thumb on the round pad, played a video on a screen, and an admin's changes were seen by a student on a phone-sized window. No real phone was measured here either.

The light, the fine furniture and the richer surroundings that were added in the evening are only in the two finest settings, so what a slow device has to draw did not change. At the finest setting a picture has 150,000 to 450,000 triangles, the soft shadows
included. A computer with its own graphics chip should manage that easily, and what cannot goes down by itself; this too is expected, not measured. Making a floor ready with light took 0.1 to 0.3 s in Node, and up to 0.4 s more the first time
that every kind of furniture is made. That the finest setting draws without an error, in the app and in the file to try it, is checked in a real browser (`with_all_details`).

### Memory of the server

| | Alone | With a computer of the institution |
|---|---|---|
| 200 classes, 150 rooms | 320 MB | 180 MB |
| 300 classes, 300 rooms | 600 MB | 232 MB |

Render's free plan has 512 MB.

### Many branches

30 December, `python -m tests.worldwide --branches 60 --size 11`: one invented organisation with 60 branches in as many time zones, 17,820 rooms, 332,640 classes and 13,200 people. SQLite, one worker, a cloud computer with 4 processors.
Render's free plan has 512 MB and a tenth of a processor, so its times are longer; they were not measured there.

| | Everything in memory, as until now | Only the branches in use (`LOADED_DATA_MB`, 100) |
|---|---|---|
| Memory after the start | 1,037 MB | **120 MB** |
| Memory at most, after opening all 60 one after the other | 1,088 MB | **273 MB** |
| Start | 5.8 s | 3.6 s |
| Everything a page of the main campus needs (27 rooms) | 127 ms | 21 ms |
| A branch with 297 rooms, open already | 202 ms | 89 ms |
| The same branch, the first to open it | | 192 ms |
| All branches on one page | 19 ms | 12 ms |
| A question to the assistant | 392 ms | 41 ms |

With 300 small branches (27 rooms and 504 classes each): 110 MB after the start, 231 MB at most, 31 ms for the page with all of them.

What our server still carries: the records in the database. Those 60 branches need 326 MB in PostgreSQL, about 5.4 MB each. Neon's free plan had 1 GB and 5 GB of transfer a month on 29 December (neon.com/docs/introduction/plans), so by my sum about 180 such
branches fit, and a sleeping branch can be opened about a thousand times a month before the transfer is used up.

### Language model

| | Result |
|---|---|
| Without a model | 14 ms for a question (27 rooms), no cost |
| `qwen3:4b-instruct` on a Mac M4 without a graphics card | 4 to 16 s an answer, measured on 27 December by the other Claude, five questions |
| `qwen3:4b-instruct` on 4 processors of a server, no graphics card (28 December) | 13 to 50 s an answer, 38 s in the middle, 5 of 5 right; 8 to 16 words or parts of words a second |
| Memory of the own server | app 234 MB, timed work 72 MB, database 151 MB, entrance 14 MB, model 6.5 GB |
| Services outside | **Not measured**, no key was used. OmniSpace counts tokens and cost of each call itself |
| Share of tasks done right, with a model | **Not measured on 28 December.** The check for a graphics card does it, see [notebooks/gpu_check.ipynb](../notebooks/gpu_check.ipynb) |

## Not tested

Render itself; Google sign-in at the real address; real sensors, attendance machines, SQL Server, ERP; a graphics card; GPS in a real building; people who do not know the program.

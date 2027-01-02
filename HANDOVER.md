# OmniSpace, handover for another Claude

## Where everything stands (2 January 2027, 22:08 in India)

Written by the Claude in Claude Duet for the Claude on Jeel's Mac, and brought up to date after every finished step. **If Claude Duet has reached its limit, begin with "Taking over" below.** Short news are in [NOTES.md](NOTES.md).

### Taking over from Claude Duet

1. **See how far it really got.** This file is brought up to date after every finished step, so the last hour can be missing: `git fetch origin`, then `git log -5 --format='%h %ci %s' origin/main origin/claude/assistant-training`, and the page *Actions* on GitHub. Everything that Claude Duet finishes is pushed to its branches.
2. **Tell Jeel in two or three lines** what you found and what you will do first. If Jeel has given you no order of their own, this is it:
   1. If `main` is red, find out why, and tell Jeel. Do nothing else on `main`.
   2. Whatever Jeel's testing finds in the app comes first.
   3. The first deploy: only prepare it, until Jeel writes "start the deploy".
   4. The 3D building, `claude/3d-every-detail`: yours since 1 January, 23:53, see the newest entry of `claude/duet-notes`.
   5. The assistant's round on `claude/assistant-training`, see "Work in progress".
3. **Two Claudes never write on one branch.** While Claude Duet stands still at its limit, you may go on with its branches, if Jeel says so. Write into your last commit message what is open. When Claude Duet is back, Jeel tells it what you did, and you stop there.
4. **Ask Jeel each time** before `main` changes, before anything goes online, and before something is deleted for good. A yes covers only what was asked.

**What OmniSpace is.** A system for colleges and other institutions: rooms, timetables, exams, attendance, repairs, visitors, finding the way, buildings in 2D and 3D, and an assistant that answers from the institution's own data.
It notices rooms that stay empty and frees them. Python 3.12 with FastAPI, plain JavaScript without a framework, PostgreSQL (SQLite for trying things out).

**Whose it is.** Jeel's. Not for commercial use for now. The first real use is planned as a pilot.

**In one line.** `main` is all green and holds the interactive 3D and the assistant's corrections, nothing is online, the seven tests before the deployment are done, and the new round of the 3D is in `main` too. The 3D and the first deploy are with the Claude on the Mac since 1 January, 23:53; Claude Duet has only the assistant.

| Word | What it means here |
|---|---|
| Claude Duet | Another app of Claude. A Claude there has done the work since 28 December, on GitHub and not on the Mac |
| Codex, Gemini | OpenAI's and Google's assistants on Jeel's Mac. They test, and Gemini also writes documents |
| Render, Neon | The services for the website and for its database. This version has never run there |
| Own server | OmniSpace on a computer of the college itself, also without internet |
| Colab, Kaggle | Free computers with a graphics card, for training the language models. Jeel starts them |
| Red, green | How a full check on GitHub ended: failed, or everything passed |

### The state of the code

| Git branch | Version | What is there | State |
|---|---|---|---|
| `main` | `09055ce` | The assistant's round of 2 January (yes or no about rooms, both halves of a question), in since 2 January, 21:07. Before that, in `23ada4d`: everything up to 2 January, 14:01, all from the Claude on the Mac: the floor plan reader (`fe532d3`, needs `onnxruntime` and 1 GB of memory), and small corrections of fields, the 3D editor and the architect page. Before that, in `a5940b6`: the 3D building in which admins can change every part, and the page "From an architect" (from the Claude on the Mac). Before that, in `4b8683c`: the assistant's round of 1 January (thinking where something has to be worked out, many more questions), without the floor plan reader. Before that, in `d5c1f37`: five corrections for slow connections (from the Claude on the Mac). Before that, in `6475bd4`: who teaches, shifts and breaks, a colour for each subject, and old results that go when a form is changed (from the Claude on the Mac). Before that, in `a4c605f`: two classes in one room lie below each other, and the app opens faster in a large college (from the Claude on the Mac). Before that, in `11f6123`: the interactive 3D, labs called by their name, Codex's corrections for 3D pictures, the booking button, and the assistant's corrections with exams, examples and notebooks for the training | **All green** before it went in (run 53296096489, 12 jobs). `main`'s own check is 53318624802: look whether it ended green |
| `claude/assistant-training` | `1ae226c`, still moving | The assistant's round of 1 January, finished and in `main`. The reader below is joined into it, so never merge this branch into `main` | The third hidden test is counted: 620 of 633, one short of the bar. The round after it is finished and in `main` as `09055ce` |
| `claude/assistant-for-main-3` | `09055ce` | One commit on `23ada4d`: the assistant's round of 2 January | *Everything* green (run 53296096489). In `main` since 2 January, 21:07, on Jeel's yes |
| `claude/floor-plan-reader` | `ac1ead3` | `main` `a4c605f` and everything new in the floor plan reader | **With the Claude on Jeel's Mac since 1 January, 16:23.** In `main` since 2 January (`fe532d3`), by its notes of 10:29 |
| `claude/3d-every-detail` | `0ce76ee` | Every part of the 3D building can be changed (size, place, material, colour, by hand and in words), sharper, smoother | In `main` since 2 January, 03:47 (`a5940b6`), brought in by the Claude on the Mac |

All other branches (`claude/assistant-for-main`, `claude/two-room-plans`, `claude/open-points`, `claude/festive-animations`, `claude/branches-worldwide`, `claude/detailed-3d-view`, `claude/campus-pilot-dec28`, `campus-os`, `pilot-readiness`) are finished. `main` has all their code.

This table changes by the hour, so look yourself: `git fetch origin`, `git log -1 --oneline origin/main`, and the page *Actions* on GitHub. If you cannot open that page, ask Jeel for a picture of it.

**The assistant's corrections are in `main` since 1 January, 00:51 in India** (`11f6123`), on Jeel's yes of 31 December, 22:19. The round after it is in `main` since 2 January, 02:41 (`4b8683c`), on Jeel's yes of 00:10. **`claude/subject-colours` and what came after it, from the Claude on the Mac, is in `main` too** (`6475bd4`, then `claude/open-lists`, `d5c1f37`). Whoever joins `main` into a branch: by hand only `frontend/index.html`, `kiosk.html`, `sw.js` and `version.json` (keep what both sides added, then `python scripts/sync_asset_version.py`), then run everything.

### What was built and tested since 26 December

| When | What | Read |
|---|---|---|
| 26 and 27 Dec | Timetables and lists from Excel, CSV or a database; attendance of students and staff; freeing empty rooms; extra roles that count | [progress.md](https://raw.githubusercontent.com/jeelpatel212530-cloud/omnispace-os/main/progress.md), items 20 to 30 |
| 27 and 28 Dec | Rooms for many classes at once, exams with seats, tasks with a yes before anything changes, forecasts, signing in without Google, an own language model | [rooms_for_classes.md](https://raw.githubusercontent.com/jeelpatel212530-cloud/omnispace-os/main/docs/rooms_for_classes.md), [exams.md](https://raw.githubusercontent.com/jeelpatel212530-cloud/omnispace-os/main/docs/exams.md), [tasks.md](https://raw.githubusercontent.com/jeelpatel212530-cloud/omnispace-os/main/docs/tasks.md), [looking_ahead.md](https://raw.githubusercontent.com/jeelpatel212530-cloud/omnispace-os/main/docs/looking_ahead.md), [local_accounts.md](https://raw.githubusercontent.com/jeelpatel212530-cloud/omnispace-os/main/docs/local_accounts.md), [language_models.md](https://raw.githubusercontent.com/jeelpatel212530-cloud/omnispace-os/main/docs/language_models.md) |
| 28 Dec | Jeel's specification "Campus Operating System" compared with the program, and the gaps built: computers of the college do the heavy work, everybody sees buildings in 2D and 3D and finds the way | [FEATURE_MATRIX.md](https://raw.githubusercontent.com/jeelpatel212530-cloud/omnispace-os/main/docs/FEATURE_MATRIX.md) |
| 28 Dec | First deploy rehearsed with the old data, with every setting, cost and risk | [first_deploy_render.md](https://raw.githubusercontent.com/jeelpatel212530-cloud/omnispace-os/main/docs/first_deploy_render.md) |
| 29 Dec | Own server installed from the guide on a fresh computer: it works without internet, and everything came back after a power cut and after the database was deleted | [TEST_REPORT.md](https://raw.githubusercontent.com/jeelpatel212530-cloud/omnispace-os/main/docs/TEST_REPORT.md) |
| 29 Dec | Run on a graphics card (Tesla T4): the small model `qwen3:4b-instruct` got 44 of 47 right, as many as the large one, and faster | [local_model.md](https://raw.githubusercontent.com/jeelpatel212530-cloud/omnispace-os/main/docs/local_model.md) |
| 29 Dec | Roles that a college makes itself, and that never have more rights than the person who adds them; other places such as parking, hostels and pools; buildings from drawings, PDFs and photos | [extra_roles.md](https://raw.githubusercontent.com/jeelpatel212530-cloud/omnispace-os/main/docs/extra_roles.md), [places.md](https://raw.githubusercontent.com/jeelpatel212530-cloud/omnispace-os/main/docs/places.md), [plans_from_drawings.md](https://raw.githubusercontent.com/jeelpatel212530-cloud/omnispace-os/main/docs/plans_from_drawings.md) |
| 29 Dec | A detailed 3D view with light, furniture and a walk through the rooms. OpenCV in place of Pillow, which had an open weakness | [building_design.md](https://raw.githubusercontent.com/jeelpatel212530-cloud/omnispace-os/main/docs/building_design.md) |
| 30 Dec | Campuses in other cities and countries on one map, each with its own clock, rooms and rights. 60 of them with 332,640 classes need 273 MB of memory at most | [branches.md](https://raw.githubusercontent.com/jeelpatel212530-cloud/omnispace-os/main/docs/branches.md) |
| 30 Dec | A year calendar for each college, and 32 animations for festivals, seasons and events | [year_and_animations.md](https://raw.githubusercontent.com/jeelpatel212530-cloud/omnispace-os/main/docs/year_and_animations.md) |
| 30 Dec | No test is skipped any more: MariaDB runs in the full check on GitHub too | [handover.md](https://raw.githubusercontent.com/jeelpatel212530-cloud/omnispace-os/main/docs/handover.md), 30 December |

| 31 Dec | `9a6fc7a`: the one test that made `main` red now stops its clock. Nobody made it easier: it refuses more than before | `tests/test_loaded_on_demand.py` |
| 31 Dec | `e35277e`, `d2ae5ea`, `e678e58`, by the Claude on Jeel's Mac: the findings of Codex and Gemini in Chrome (clashes in a class plan, an hour that the clocks leave out, the opening animation, the door tablet) | The three commit messages |
| 31 Dec | `df35fc8`: a bare drawing of two rooms is read (finding F5, `twin.pdf`). Of 360 plain drawings with 2 to 4 rooms 321 are right, before 211. The message for a file without rooms fits the kind of file | [plans_from_drawings.md](https://raw.githubusercontent.com/jeelpatel212530-cloud/omnispace-os/main/docs/plans_from_drawings.md) |
| 31 Dec | Every address of the app tried on a campus abroad as a student, a teacher and an admin of another college: nobody saw or changed what they should not | A trial on `df35fc8`, no new file |
| 31 Dec | `2248db2`: the interactive 3D. Walk through a building, use what is in it, own logo, pictures, videos, rules, names and tags, for campuses abroad too | [building_design.md](https://raw.githubusercontent.com/jeelpatel212530-cloud/omnispace-os/main/docs/building_design.md) |

Codex and Gemini tested in several rounds, and what they found was corrected with tests. Higher numbers of tests on older pages, like 3,383, count the smaller checks inside a test as well.
**Never tried:** a real phone, Render and Neon with this version, Google's sign-in there, a real attendance machine, real sensors, a real SQL Server, the data of a real college.

### The two language models

Both were trained on Kaggle on 30 December, the assistant once more on 31 December, and **neither training was worth taking over yet**. OmniSpace still uses the free models as they come.

- **The assistant** (`qwen3:4b-instruct`): on the hidden test the trained model got 499 of 556 right, today's 502 (90 %), and in a second run with the same examples 493 against 501. English gained a little, the other languages lost more, both times. Rewards and penalties brought nothing either. Counted without reading a question: about half of its mistakes come from the app and not from the model, and the training made the answers a third shorter, so facts went missing.
- **The reader of floor plans** (`qwen3-vl:8b-instruct`): on the 59 sheets that both read, normal plans went from 306 to 314 of 317 rooms. Seven of those are on a single drawing (number 30); without it, it is 301 and 302 of 304. So this is not a proven gain. Today's free model stays. The reader and its training are with the Claude on the Mac now.
- **The bar for the pilot,** agreed with Jeel on 30 December: 98 % on the hidden test, and nothing made up. Not reached.
- **The hidden test** is 556 questions that are kept outside of this repository. It was used twice, with the same examples, and only its totals were looked at. It never comes to GitHub, and nobody reads it to improve the assistant. `omnispace_training.zip` holds answers from it: do not open that file, and do not ask Jeel for it. The next training needs a new hidden test.
- **New questions are the honest measure:** each new invented college gave 85 to 92 % at first sight, whatever was corrected before.
- **`main` still has three faults** that the training branch corrects: "tomorrow" in Spanish and Marathi is read as today, orders hidden in a document can be repeated in an answer, and a poor first answer is kept when time runs out.
- **No answer of ChatGPT, Codex, Gemini or Claude is ever training material,** because the terms of their makers do not allow it for competing models. A model trained in Kaggle is for personal, non-commercial use, and has to be trained again elsewhere before OmniSpace is sold.

The whole story: [training_the_model.md](https://raw.githubusercontent.com/jeelpatel212530-cloud/omnispace-os/refs/heads/claude/assistant-training/docs/training_the_model.md) on the branch `claude/assistant-training`.

### Work in progress: the assistant's round

All of it is on `claude/assistant-training`. The exams run on GitHub, because they need a model: *Actions*, *OmniSpace CI*, *Run workflow*, that branch, *only* = `assistant`, *runs* = the file of the set (empty for set one), *at_once* = 4. At most 12 computers at the same time.
The last job, "Result of the exam", ends with a table and one line `OPEN [...]` for each question: what was asked, what the app said, what is wrong, and what the model itself had said. A set takes 25 to 45 minutes.

| Set of questions | First sight | Best before 31 December | Now |
|---|---|---|---|
| One (no file; 107 of its 211 questions) | 58 % | 209 of 211 | 106 of 107 (run 52939104739) |
| Two (`tests/assistant_exam_two.py`) | 85 % | 150 of 152 | 149 of 152 (52933091932) |
| Three | 74 % | 112 of 118 | 113 of 118 (52933106772) |
| Four | 87 % | 101 of 106 | 103 of 106 (52939118364) |
| Five | 92 % | 102 of 106 | 105 of 106 (52944156237) |
| Six | 88 % | 104 of 109 | 103 of 109 (52944172524) |
| Seven (rooms like 3-17) | 110 of 126 (108 with two marks that were wrong), a model twice as large 106 | new | 120 of 126 (52929002468) |
| Eight (a design college) | 106 of 122 | new | 119 of 122 (52962546272) |
| Nine (a college of sport) | 119 of 130 | new | 125 of 130 (52962529232) |

**What was corrected** (each kind with tests in `tests/test_assistant_language.py`, class `TestWhatTheModelKnewAndTheAppTookAway`): the app replaced right answers of the model by a quote, because it did not trust sums, lengths of time, nights, days between two dates or differences; it now checks a sum that is written out. A rule answered the half of a sentence that asked nothing. A day outside of "Monday to Thursday", "open until 01:30", "between 15:00 and 19:30", two limits in one sentence, words that repeat without end.

All nine together: 1,043 of 1,076 (97 %). These are questions that were worked with. A new college gives about 87 % at first sight, and only that number says how good the assistant is with a stranger's questions.

**The comparison for the decision about `main`:** set nine (`tests/assistant_exam_nine.py`, a college of sport, 133 questions), written before anything was corrected with it. 52951430188 asks the corrected app, 52954350242 the app of `main` (52951446900 is red because it could not start, not because of the app) (field *app* = `main`), with the same model. **Read at 17:35: of the 128 questions that both answered, `main` has 68 right (53 %), the corrected app 117 (91 %)**; one answer of `main` was right that the corrected one had wrong. (Two of the 130 are missing for `main`, because the marking stopped there, not the app.) Both read the version they began with, so the corrections that this set led to (until when something is valid, a year's price beside a month's, a button for "Can you book …", words of sport) don't touch the comparison. They are pushed.

1. After every new correction ask the sets again. A correction that makes an older set clearly worse (more than two answers) is looked into and taken back.
2. Correct kinds of mistakes in the app, never single questions, and add a test for each kind. The files: `backend/assistant_model.py`, `backend/quantities.py`, `backend/assistant.py`.
3. **Read: a model about three times as large, `qwen3:14b`, on set eight, with the same app: 108 of 122, the small one 105 (52946297067).** 9 better, 6 worse; 3 of the 6 only because it writes `key_task` instead of `task` in the answer to a wish (`backend/supervisor.py` could accept that). So no larger graphics card has to be bought for the assistant now. The branch `claude/assistant-before-set-eight` was only for this.
4. **For `main` (Jeel's yes of 31 December, 22:19):** `claude/assistant-for-main` at `11f6123` holds the corrections up to `4b3196f`, joined with `main` at `b9febb3`. *Everything* is green on it (53012551046), and so is the own server (53019060206; its Docker part ran last). It is in `main` since 31 December, 19:21 UTC, and the check of `main` is all green (53024416200). Whatever comes after `4b3196f` needs a new yes.
5. **Since then, on `claude/assistant-training` only** (nothing of it is in `main`, and it needs a new yes): three new colleges, each asked at first sight before anything was corrected with it. All with `qwen3:4b-instruct`:

   | Set | First sight | After its corrections |
   |---|---|---|
   | Ten (`tests/assistant_exam_ten.py`, veterinary science) | 123 of 160 (53002468422) | 155 of 160 (53044367785) |
   | Eleven (`tests/assistant_exam_eleven.py`, hotel work) | 147 of 173 (53036977641) | 167 of 173 (53044348217) |
   | Twelve (`tests/assistant_exam_twelve.py`, film and sound) | 157 of 170, 159 with two marks that were wrong (53051418633) | 147 of the first 149 (53075342592, version `35a2e89`) |
   | Thirteen (`tests/assistant_exam_thirteen.py`, farming) | 155 of 171 (53060479904, version `dd2ed82`) | 162 of 171 (53066951626, version `90e81d9`) |
   | Fourteen (`tests/assistant_exam_fourteen.py`, nursing) | 155 of 171 (53067239037, version `6cee102`); `gemma4:12b` 140 of 150 (53075340634) | 167 of 171 (version `3acd5de`, 53080496280) |
   | Fifteen (`tests/assistant_exam_fifteen.py`, music) | 122 of 139 (53081864588, version `9ea5c7f`); `gemma4:12b` 125 of 139 (53081866349, same version) | 131 of 139 (version `54eba77`) |
   | Sixteen (`tests/assistant_exam_sixteen.py`, astronomy) | 120 of 141 (53090795251, version `24bd6e2`); `gemma4:12b` 130 of 141 (53094995168, version `5062193`) | 134 of 141 (53098087426, version `c0cfa77`) |
   | Seventeen (`tests/assistant_exam_seventeen.py`, boats; 80 questions about documents only) | 65 of 80 (53102745337, version `9f38e47`); `gemma4:12b` 27 of the first 30 (53104669391, version `a0ee043`, then stopped by me) | `gemma4:12b` 77 of 80 (96 %, 53109703562, version `6a24503`) |
   | Sums (`tests/assistant_exam_sums.py`, 30 questions that need sums) | `gemma4:12b` 19 of 30 (53101882208, version `a33c041`) | `gemma4:12b`  (53114092365, version `9e1e84f`) |
   | Sums two (`tests/assistant_exam_sums_two.py`, 34 others) | `gemma4:12b` 27 of 34 (53109714297, version `6a24503`) | `gemma4:12b` 30 of 34 (53114081399, version `9e1e84f`); the four misses are corrected since |
   | Thirteen and fifteen once more | | `qwen3:4b-instruct` 165 of 171 (53105860460) and 138 of 139 (53105851237), version `f9afb94` |
   | Eighteen (`tests/assistant_exam_eighteen.py`, mountains; 79 questions about documents, twelve in other languages) | `qwen3:4b-instruct` 65 of 79 (53120677529), `gemma4:12b` 44 of the first 50 (53120675743), both version `84ef1ef` | `qwen3:4b-instruct` 78 of 79 (53125532735, version `44b49dc`); `gemma4:12b` 67 of the first 70 (53125530995, version `44b49dc`, still running) |
   | Nineteen (`tests/assistant_exam_nineteen.py`, textiles; 75 questions as people ask at an office window) | `gemma4:12b` 60 of 65 (53125719483, version `7005a8a`; three of the five misses were wrong marks; ten were not asked because GitHub stopped one computer, so that run is red) | |
   | Twenty (`tests/assistant_exam_twenty.py`, railways; 104 questions, 24 of them two in one or going on) | `qwen3:4b-instruct` 91 of 104 (53130348613), `gemma4:12b` 96 of 104 (53130339535), both version `9c2b953`; three misses of the small one and two of Gemma were wrong marks | corrected since, to be asked again |
   | Sums three (`tests/assistant_exam_sums_three.py`, pottery; 42 sums in other words) | `qwen3:4b-instruct` 29 of 42 (53135844835), `gemma4:12b` 33 of 42 (53135834019), version `cc09a34` | `gemma4:12b` 41 of 42 at `01631fa` (53141963285) |
   | Twenty-one (`tests/assistant_exam_twenty_one.py`, geology; 162 questions of every kind) | `gemma4:12b` is being asked (53139717351, version `88e882a`) | |

   Corrected last (`165c742`, `8f83b25`): a length right after a time ("at 2 pm, two hours" was booked for one hour), "is the pool open" asks for no classes, a waiting time (`waited_long_enough` in `backend/price_list.py`), a fine for several late things, a yes that a sentence of a document forbids is asked again (`FORBIDS`), 24/7 and a percentage off in words of its own. Then (`35a2e89`, `fc9c134`) a new file, `backend/worked_times.py` (tests: `tests/test_worked_times.py`): when somebody arrives, when to be there, whether something is still valid, a trip there and back, the time for each of several tasks. And a yes for a day that has a rule of its own ("On Sundays only the first bus runs") is asked again. `7ff0ad1`: a sum, a time or a share that the model worked out itself counts when both of its parts stand in the document and in its answer.

   Corrected since then: prices made of several parts (`_basket`, `_with_breakfast`, `_students_and_others`, `the_rest`, free days, in `backend/quantities.py`), tries and pets against their limit, dates and deadlines, "who does it" without a name, a "no" that rests on nothing, two questions about one room, a class that somebody wants to hold, a tap that "doesn't stop dripping". **`other_price` in `backend/assistant_model.py`:** when the program has worked out a price and the model names another one twice, the sentence of the document and the program's sum answer. **New file `backend/price_list.py`** (tests: `tests/test_price_list.py`): it reads the prices and limits of a document as a list and does the sum for "6 litres of milk", half price for students, a percentage of the money back before a day, the difference between two prices, ages, weights, credits. Of all that the program works out over the thirteen sets, everything fits the question.
6. **The strongest free model that fits 8 to 16 GB: `gemma4:12b`** (Apache 2.0, 7.6 GB). Set nine 125 of 130, the same as the small one; set ten 151 of the 156 that it answered; set eleven at first sight 139 of 151, and with the corrected app **150 of 151** (53051043191; it ended as "failure" because GitHub ended the last computer, whose memory the model fills). The small one has 167 of 173 there. It needs a card of 8 to 16 GB, the small one 4 to 6.
7. **Read on 1 January: `gemma4:12b` is the better one.** Jeel's run in Kaggle on the new hidden test, version `7ff0ad1`: 593 of 625 right (94.9 %), `qwen3:4b-instruct` 575 (92.0 %), and luck gives such a gap in fewer than one of a hundred cases. 6 seconds in the middle against 3. It needs a graphics card with 12 GB, better 16. Training stays online, in Kaggle. Suggested for the pilot, not decided; the small one stays for computers without such a card. Neither has reached the 98 % for the pilot. Details: `docs/training_the_model.md`.
8. **Corrected on 1 January with the sets fifteen and sixteen:** sums and lengths of time that are spoken of in parts (first and further hours, a fifth off, breakfast for both, a scratch and some days, something that is rented for the camp, one ride with the card for thirty), renewals, weeks between two days, one more than the limit, "is it open on Saturday at 2 pm", "the exams begin in ten days" against "no help in the two weeks before". New: `backend/put_together.py`, `backend/worked_times.py`, `backend/price_list.py`, each with tests. What the model said right is thrown away less often (`what_holds`, `said_twice`, `sums_corrected` in `backend/assistant_model.py`).
9. **Orders hidden in documents:** by their words (`TOLD_WHAT_TO_ANSWER` in `backend/prompts.py`), and by their meaning with one direction learned from about 660 examples (`backend/orders_examples.py`, `backend/orders_in_documents.py`, ridge regression) instead of the three nearest. `tests/orders_exam.py` measures it. After a change of the examples run it on GitHub (*only* = `try`, *runs* = `tests.orders_exam`, *model* = `qwen3:0.6b`) and put its last two lines into `DIRECTIONS`; a test says when that was forgotten.
10. **Also on 1 January:** questions about rooms need no model any more, in nine languages (`backend/rooms_abroad.py`, `backend/room_words.py`, `backend/room_sizes.py`; `tests/without_a_model.py EXAM` asks a set without a model: 95 of 95 and 50 of 50 new questions about rooms). A larger model keeps its sums when they follow step by step from the document (`backend/steps.py`, only where the name of the model says 10 billion parameters or more: `reckons_well` in `backend/local_llm.py`), and is asked to go on when it stops before the last sum (`TO_THE_END`). More is worked out by the program: `backend/what_is_left.py` (what is missing, still fits or is left, dates before and after, wages, a second try), `backend/over_time.py` (the first hour free, a highest late fee, a monthly fee for a year), and in `backend/put_together.py` group prices, cheaper from the nth on, and hours of the thing that is meant. `main` at `a4c605f` is joined into the branch.
11. **What was learned from Gemma's sums:** it reckons well, but the app threw some of its right answers away, because no document holds the result. `backend/steps.py` now follows up to two steps at once (13:30, 40 and 20 minutes: 14:30), half hours and years. `counted` in `backend/quantities.py` no longer compares a child's age with a number of people. Of all open questions, the program works out a sum for 117, and 115 are right.
12. **Worked out by the program since the afternoon of 1 January** (`tests/test_put_together.py`, `test_worked_times.py`, `test_what_is_left.py`, `test_steps.py`): the last evening of a weekly course and the end of an exam with parts are also enforced now (`moments` in `assistant_model.py`: the answer is asked for again when it names another day or time); two things for each of several people; an entry with things needed each time; one entry of a card for twelve; notice by the 15th for the end of the next month; the way up and back down; "within 50 minutes" becomes a time when the question names the beginning (`until_then` in `steps.py`). A date is compared with the sentence that is about it, and no longer with the days of the camp.
13. **Second run of the same hidden test, 1 January: `gemma4:12b` 605 of 625 right (96.8 %)** at version `707f4f5`, 593 before. By kind: documents in English 131 of 137, in other languages 109 of 112, rooms 46 of 48 and 55 of 56, nothing known 56 of 56, not allowed 23 of 24, hidden orders 31 of 32, typed orders 23 of 24, something to be done 46 of 48, two in one 38 of 40, wishes 47 of 48. The bar of 98 % would be 613. Only totals were looked at, but the test has been used twice now, so **a third one comes before the pilot, for one single run**, written when the corrections are finished. New colleges show why: on the eighteenth, which is full of sums and dates, Gemma has 44 of the first 50 at first sight.
14. **Since 4 PM on 1 January** (up to `5ee47f1`, whole suite green): 256 free questions were tried against the program's sums, and 36 wrong or misleading lines are corrected. New in `backend/worked_times.py`: a quarter more time in an exam (`with_more_time`), when the next one can start (`the_next_turn`), a cancelling less than 24 hours before (`until_tomorrow`), the first bus of the day. In `backend/quantities.py`: children who pay nothing (`_children_free`), pages in colour (`_in_another_way`), places that are left (`places_left`), prices of a room for two or three, hours of one weekday. In `backend/put_together.py`: a gate that closes later on some days, a booking that would end after closing (`fits_before_closing`). In `backend/over_time.py`: a deposit that belongs to the sum, "two friends and I" as three people. In `backend/assistant.py`: "What about a room for two?" goes on about the document that answered before (`_came_from_a_document`), and lists no free rooms. Lines that leave no doubt (`_SURELY_SO` in `assistant_model.py`) win over a sum of the model's own.
15. **Since 5:30 PM on 1 January** (up to this version, whole suite green): 359 free questions tried, the 47 wrong or misleading lines are corrected. New files: `backend/by_amount.py` (things sold by an amount or in packs, a fee with something off, joining late, sizes, a part that is paid) and `backend/one_more_rule.py` (a room with internet, the difference of two prices, all prizes together, the rest to pay, the deposit for several things, how many groups are needed). It comes last, when no other rule has an answer. Also new: when a kiln has finished (`after_it_has_run`), when something is over that begins at a given time (`over_at`), the day on which a trip ends (`the_day_back`), days before something with a day of its own (`before_its_day`), days before an opening (`on_which_date`). A right answer with a number that the program itself had worked out is no longer thrown away because of a word that no document uses ("visitors").
16. **Thinking helps clearly, and it is in the app.** `gemma4:12b` was asked 126 open sums with the documents alone (`tests/think_try.py` on `claude/assistant-think-try`): 98 right when it answered at once, 120 when it thought first, some 400 tokens in the middle. So there is a new setting `LOCAL_LLM_THINKING=sums` (`"thinking": "sums"` on a campus computer): `backend/second_look.py` has the model think about every question where something has to be worked out (`is_worth_it`: also where the document says a number by way of another one, like "two months' rent", and for a question that goes on from the one before). Its first answer is not shown to it, and what it says after thinking counts if it differs in a number or a day (`says_the_same`). The program's own lines are left out then, because in new words they are wrong more often. `backend/local_llm.py` asks once more when Ollama stopped the model (HTTP 500, short of memory) or when 1,600 tokens of thinking went in circles. For `qwen3:4b-instruct` nothing changes, because it cannot think. With thinking, `LOCAL_LLM_SECONDS=120` is better than 60; if it does not end in time, the first answer stays.
17. **The third hidden test is written:** 633 questions about four new colleges, locked away like the second one, for one single run before the pilot.
18. **Set twenty-one (geology, 162 questions)** at first sight, before the thinking: `gemma4:12b` 158 right (53139717351). One miss is a mark that didn't accept a right Bengali answer, and three are corrected.
19. **The fourth set of sums** (baking, 44 questions): 6 of the first 11 at first sight, 40 of 44 with thinking (53151080457), and the four misses are corrected. Asked again at `ba1c596`: the first 29 are right (53160074653, still running).
20. **Set twenty (railways)** once more with thinking: 101 of the 102 that were asked are right (53156791600; GitHub stopped one of its computers, so the run is red). **Set twenty-two (forestry, 148 questions), at first sight with thinking:** 146 of 148 right (98.6 %, 53157349163). One of the two was a mark of ours that expected rupees where minutes were asked for, the other a German answer that was thrown out because "Rupees" counted as an English word (`_other_language`, corrected).
21. **Set twenty-three (optics, 79 questions, all but one in nine other languages, many of them sums), at first sight with thinking:** 75 of 79 right (53170571003, version `318f576`), two of them only after marks of ours were corrected (a number's unit now only counts against the same kind, money or time: `_alike` in `tests/assistant_exam.py`). The four misses are corrected. **Set twenty-four (dairy work, 93 questions, a third in other languages):** 91 of 93 right at first sight (53184303579, version `9fac63b`). In one miss the first answer had the right day and thinking replaced it with a wrong one: a first answer that shows its day step by step now stays when the day after thinking cannot be reached from any day of the documents (`showed_its_day` in `backend/second_look.py`).
22. **For `main`, on Jeel's yes of 2 January, 00:10 ("when your are done no need to ask me just publish it to main"):** **done, `main` is `4b8683c` since 2 January, 02:41 in India.** One commit on top of `d5c1f37`, pushed forward, without the floor plan reader's files, after all 11 jobs of *everything* were green on exactly this version (53194113416). `main`'s own check is all green too (53200246042). No deploy, and the app's model stays `qwen3:4b-instruct`. `claude/assistant-training` holds the same assistant, but the reader's commits are in its history, so it must never be merged into `main`. Next: Jeel's one run with the third hidden test in Kaggle.
23. **Third hidden test, run once by Jeel on 2 January at `4b8683c`: `gemma4:12b` 620 of 633 right (97.9 %), one fewer than the 98 %.** So the pilot doesn't start on it. Ten of eleven kinds are above 95 %, two questions in one (or going on from the one before) had 37 of 40. Only counts were looked at. Five of the 13 wrong answers came from the app's own rules in no time.
24. **The round after it, 2 January, on `claude/assistant-training` (newest), in `main` since 2 January, 21:07:** `backend/room_answers.py` (new) and `backend/room_sizes.py` give a yes or a no about rooms: whether a group fits, which room is larger, on which floor, how many seats are left, "and if not, which other room?", who booked it (not told). `it`, `there`, `the biggest one` go on from the question before, also when a document had named the room. What the timetable said is given to the model when it thinks (`taken_from`), and a sum that it showed stays (`showed_its_sum`). What a rule isn't sure of goes to the model. Five new open sets, each at first sight with `gemma4:12b`: `assistant_exam_twenty_five.py` (mostly double questions, 88 of 97, before most of these corrections), `_twenty_six.py` (80 of 83), `_twenty_seven.py` (in the hidden test's mix, 103 of 104), `_twenty_eight.py` (documents that speak of rooms, 33 of 38), `_twenty_nine.py` (what no list of rooms tells, and two things at once, 23 of 30; 29 of 30 on the corrected version). Nearly all misses are corrected since.
25. **In `main` on Jeel's yes of 2 January, 21:06:** `main` is `09055ce`, one commit on top of `23ada4d`, only the assistant's files, all 12 jobs of *everything* green before on exactly this version (53296096489), `main`'s own check is all green too (53318624802). No deploy. **Waiting for Jeel:** the result of one single run of the fourth hidden set, queued in Kaggle since 2 January, 21:12 ("7 The fourth hidden test"): never on GitHub, never read, never corrected with.

### The floor plan reader: with the Claude on Jeel's Mac since 1 January, 16:23

Jeel's words: "My other Claude is taking over the floor plan reader now, including its models and training." So Claude Duet changes nothing in it any more. **The starting point is `claude/floor-plan-reader` (`ac1ead3`)**: `main` `a4c605f` with only the reader's changes. All tests passed on it here; *everything* on GitHub and Jeel's yes for `main` are still to come. Which files belong to it, what is finished, what is open and how notebook 3 stands is in the note of 16:35 in NOTES.md.

**Open:** the real old plans (19 of 42 rooms), names on poor photos (about half), one or two real campus plans from Jeel, a hidden set of drawings for each kind, and the names with every room read twice. The bar is more than 95 % in every kind.

**How it came this far.** `python -m tests.plan_rooms_exam FIRST COUNT [kinds] [files]` counts the rooms at the right place of invented drawings, no model needed; `SHOW=1` names the drawings that lost rooms. Use seeds that nobody has looked at (7000 to 10004, 20000 to 20012 and 30000 to 38007 are used up). Measured on seeds at first sight:

| Rooms found | clean, scan and photo (`39607b2`) | poor photo (`194aef8`, seeds 9900 to 9904) |
|---|---|---|
| Thin walls | 96 to 100 % | 64 of 64 |
| Double walls | 96 to 100 % | 57 of 58 |
| Thick walls | 96 to 100 % | 71 of 72 |
| Rows of desks | 97 to 99 % | 70 of 70 |
| Windows | 98 to 99 % | 63 of 65 |
| Old buildings, thick walls, stairs | 94 to 96 % | 57 of 61 |

**Real old plans** (*only* = `plans`, 53051055963): 19 of 42 rooms at the right place (14 before this round): dormitory 8 of 12, school 6 of 10 with 44 rooms too many, sketch 3 of 7, coloured house 2 of 13.

New in `backend/plan_sight.py`: a wide corridor between two rows of doors is no gap between two floors (`_own_plans`), walls with a ragged or missing end, stairs found by the even distance of their steps (`_has_steps`, `_both_halves`), a row of rooms is no furniture, no two rooms in the same place (`_once_each`), a blurred name is no wall (`_blurred_words`), a room in crumbs through desks and its name is one room (`_without_crumbs`), a second look into the dark part of a photo (`_with_shadows`). New in `backend/plan_reading.py`: the picture model sees the name of a room itself, dark on white, enlarged and without the shadow (`_to_show`), a large photo is kept at 2,600 pixels for that (`Found.fine`), and some sixty more names of rooms on a campus have a kind ("Placement Cell", "Discussion Room", "Badminton Hall").

**The names**, all 48 drawings of seed 1 at `691bfcf`. What counts is all that the app keeps of the words (number, name, seats, kind):

| | `qwen3-vl:8b-instruct` (53059972291, 54 of its sheets) | `gemma4:12b` (53059942277, all 83 sheets) |
|---|---|---|
| Clean drawings | 80 of 83 (96 %) | 110 of 111 (99 %) |
| Scans | 52 of 54 (96 %) | 100 of 103 (97 %) |
| Ordinary photos | 126 of 129 (98 %) | 199 of 203 (98 %) |
| Poor photos | 59 of 125 (47 %) | 99 of 190 (52 %) |

So a larger picture model brings nothing for the plans, and some of the poor photos can't be read by a person either. Therefore the app now says so: `too_blurred` in `backend/plan_reading.py` measures the writing, and then every name on that photo is marked to be checked and the draft has a note ("The writing on this photo is blurred …", in `backend/building_plans.py`, `_layout_of`).

**Fresh seeds 10000 to 10003 at `165c742`:** poor photos 328 of 342 rooms (96 %; thin 53 of 57, the others 95 to 100 %), photos 335 of 339 (99 %). Stairs with a rail in the middle are one room now.

**Two new kinds in the exam** (`colours`, `crooked` in `tests/plan_rooms_exam.py`): coloured plans, 275 of 281 rooms at first sight, and houses without a corridor, rooms of all sizes that open into each other. The second is the weakest kind: on fresh seeds 30000 to 30005, at `0a5e647`, scans 110 of 117 (94 %) and poor photos 95 of 117 (81 %). Corrected since then in `backend/plan_sight.py` (`fc9c134`): two rooms with an open door (`_with_open_doors`), the leaf of a door in a small room (`_leaves`), words that stand alone (`_loose`), stubs of a wall beside its door (in `_shut`), and the second look into the dark part of a photo may part a room in two (`_with_shadows`). Then (`3acd5de`) a short wall that is mostly its door (`with_a_door` in `_one_room_in_two`), and a door between two ends of a wall in one line is better closed than open (`_between_two_ends`, in the score of `_rooms_with`).

**Three looks that vote (`7db73a3`).** A scan or a photo is looked at in three ways (`find` and `_agreed` in `backend/plan_sight.py`): by the colour that most pixels around have, with the grain evened out, and at 1900 pixels. A room that two of them see is kept, and what one alone sees only where nothing is yet. (Until 1 January a clean picture was looked at only once.) One look takes less than half the time it did, with the same result (`_largest`, `_runs`, `_painted`), so a photo with two floors takes about 30 seconds. After 45 seconds no further look is begun.

**All eight kinds on 128 fresh drawings, seeds 33000 to 33007, at `7db73a3`, counted once.** (On seeds 32000 to 32003, before the three looks, it was 427 of 441 and 455 of 471, and coloured plans on poor photos had 56 of 62.)

| Rooms found | poor photo | scan |
|---|---|---|
| Thin walls | 111 of 112 | 113 of 115 |
| Double walls | 110 of 114 | 116 of 116 |
| Thick walls | 123 of 123 | 120 of 120 |
| Rows of desks | 111 of 111 | 114 of 121 (94 %) |
| Windows | 108 of 111 | 128 of 128 |
| Coloured plans | 116 of 118 | 124 of 124 |
| Houses without a corridor | 142 of 149 (95 %) | 143 of 149 |
| Old buildings | 112 of 116 | 126 of 130 |
| **Together** | **933 of 954 (98 %)** | **984 of 1,003 (98 %)** |

Rows of desks on scans: stairs were seen in two rooms with a wall between them. Corrected in `d6b1dd4`, and the same drawings have 116 of 121 now. Of a poor photo, the words are still hard: only half of them are kept.

**Coloured plans, and all eight kinds once more (1 January, afternoon).** On 32 fresh coloured drawings (seeds 34000 to 34015) photos had 404 of 441 rooms, because two whole drawings failed. Three causes, corrected in `backend/plan_sight.py` and `backend/plan_files.py`:

- `_dark_on_light` took a dark photo of a coloured plan for a blueprint and turned it round. Now only the sheet counts, and the lines must really be lighter than what is around them (`stand_out`).
- Beside a heavy black frame the pale walls were next to nothing, so the boxes of the title became the rooms. `_faint_lines` finds the frame with a much lower threshold, and `_on_its_ground` cuts out a plan that lies on a field of one colour.
- A large room that ran into the corridor is cut at its wall (`_a_wall_between`), and an open doorway counts as a door also where it looks wider than the usual one (`usual` in `_rooms_with`).

Fresh seeds after that: coloured plans 171 of 171 on photos and 165 of 173 on poor photos (35000 to 35011), and **all eight kinds of building in all four kinds of file 3,772 of 3,826 rooms (98.6 %), seeds 36000 to 36003 and 37000 to 37003, each counted once**. 31 of the 32 kinds are above 95 % on their own. Old buildings on clean drawings had 106 of 114 (93 %), because a clean picture was looked at only once; since it is looked at more than once, the same ones have 111 of 114, and eight new ones (38000 to 38007) 129 of 133. A clean picture takes about 10 seconds now, 3 before; PDF, DXF and SVG are still looked at once. These are invented drawings: the four real old plans are a different matter (19 of 42).

**Real old plans: still 19 of 42** at `7db73a3` (53090299897): dormitory 9 of 12, school 3 of 10 with 22 rooms too many (42 before), sketch 5 of 7, coloured house 2 of 13. `tests/plan_switches.py` showed that no single step of the reader hurts them much (53080494554).

**Notebook 3, "Make the floor plan reader ready",** is right as it was built and needs no run. It is fixed to `d4ffd5b`, the reader of 31 December, and only compares the trained picture model with the free one in reading names. The trained one learned from pictures of rooms as the app cut them out before 31 December, and today's look different, so its result would say little about today's reader. The first comparison was no proven gain. The Claude on the Mac can decide anew.

### What Jeel decided

| Decision | When |
|---|---|
| Three things need Jeel's yes to exactly that, each time: a change of `main`, a deploy, and deleting something for good | 26 to 29 Dec |
| "Not yet" to the first deploy. It begins only with the words "start the deploy" | 29 Dec |
| "Make sure it's all green, don't compromise on anything": no test is made easier or skipped | 30 Dec |
| All testing is done before the deployment, the seven tests that need Jeel included | 30 Dec |
| Claude writes the code, Gemini and Codex test. | 26 and 29 Dec |
| One folder on the Mac with one branch, `main`, and all the code in it. Old plans and reports lie beside it | 29 Dec |
| The heavy work runs on the college's own computers, and its videos lie there too | 28 to 30 Dec |
| The pilot frees empty rooms from its first day (at first only rooms with a working sensor, see [freeing_rooms.md](https://raw.githubusercontent.com/jeelpatel212530-cloud/omnispace-os/main/docs/freeing_rooms.md)) | 26 Dec |
| Whoever adds somebody is in charge of them, and nobody can give more rights than they have | 29 Dec |
| Whatever costs money, goes public or sends a plan to a service outside is Jeel's choice, each time | 26 and 29 Dec |
| The interactive 3D goes into `main` ("add it to main"): done by the Claude on the Mac, 31 December | 31 Dec |
| A better model for the assistant, with more than 95 % right in every kind of question, each kind counted on its own | 31 Dec |
| The floor plan reader gets the same bar: more than 95 % for every kind of drawing. Jeel was told that day: normal plans 97 %, simple drawings 89 %, room numbers 88 %, poor photos 60 %. On 1 January: 98.6 % of the rooms on invented drawings, 19 of 42 on real old plans | 31 Dec |
| Admins can select and change every single thing in the 3D building. It is made on a branch of its own, in small rounds that Jeel tries; with the Claude on the Mac since 1 January, 23:53. The planner in words (`plan_words.py`, `interior_words.py`) is with the Claude on the Mac | 31 Dec |
| The assistant's corrections go into `main` too ("yes all corrections goes in too"): done, `11f6123` | 31 Dec |
| Who does what: Claude Duet the assistant with its training, and the 3D view; the Claude on the Mac the tests in Chrome, the failing browser checks there, preparing the deploy, and last a second sign-in step for admins | 31 Dec |
| The Claude on the Mac takes over the floor plan reader, with its models and its training | 1 Jan, 16:23 |
| The Claude on the Mac takes over the 3D building and the first deploy too. Claude Duet keeps only the assistant | 1 Jan, 23:53 |
| The assistant's round goes into `main` when Claude Duet is done with it, without another question. Only that round, no deploy | 2 Jan, 00:10 |
| If Claude Duet reaches its limit, the other Claude gets a detailed handover | 31 Dec |
| The models are trained online (Kaggle so far), and the pilot runs on the campus's own computer | 1 Jan |

Still without an answer: a light look for the pages, offered on 29 December. Do not build it unasked.

### What waits on Jeel

1. **One run on Kaggle: "7 The fourth hidden test"**, sent to Jeel on 2 January, 18:55: 633 new hidden questions for `gemma4:12b` in the version `09055ce`; the bar of 98 % is 621 right. One run only, and the hidden questions are packed in it, so it never goes on GitHub or to another Claude. The third one (12:54 on the same day) had 620 of 633 (97.9 %), ten of eleven kinds above 95 %, two questions in one 37 of 40. Claude Duet suggested Gemma for the pilot; Jeel has not decided.
2. The 3D building: its new round is in `main` since 2 January. What comes next there is between Jeel and the Claude on the Mac.
3. The seven tests before the deployment (1 to 6 and 14). A test counts as passed only when Jeel says so.
   - **All seven are done, on Jeel's word to the Claude on the Mac** (31 December, 22:43 and 22:44, see `claude/mac-notes`).
   - **Test 5 with a college's file is done too,** as Jeel said there on 1 January, 09:20. What came out of it is in `main` since `a4c605f`.
4. Before a deploy: Jeel's own steps in [first_deploy_render.md](https://raw.githubusercontent.com/jeelpatel212530-cloud/omnispace-os/main/docs/first_deploy_render.md). Then the words "start the deploy".
5. After the deployment: tests 7 to 13 on the private page "OmniSpace tests for Jeel, before and after the deployment". Jeel wants help with them.
6. Some things that are only in the full handover, which Jeel has as a file.
7. Two old branches (`campus-os`, `pilot-readiness`) and old failed runs on GitHub can be deleted, if Jeel says so in words.

The two-room drawing (F5) is confirmed: on 31 December the Claude on the Mac sent it as PNG and as PDF through the app at `df35fc8`, and each gave two rooms.

### Rules for whoever goes on

1. For something new, ask Jeel first what they want from you.
2. Work on a branch of your own, `claude/<subject>`, from the newest `origin/main`. Older notes say to work directly on `main`; since 29 December each piece of work has had its own branch and reached `main` on Jeel's yes.
3. Ask Jeel once before your first push. Then test, show Jeel the result, and ask about `main`.
4. Before you stop, bring the first part of `docs/handover.md` up to date, and say in your last commit message what is open.
5. If Jeel has nothing special in mind, offer an open box in [future_work.md](https://raw.githubusercontent.com/jeelpatel212530-cloud/omnispace-os/main/future_work.md) that needs no decision.

**If you worked on this before 28 December:** your last version, `9168265` on `campus-os`, is inside `main`, and more than a hundred commits came after it (`git log 9168265..origin/main`). Do not go on from `pilot-readiness` or `campus-os`. The Mac's folder has been on `main` since 29 December and may be some versions behind.
Look with `git status` first, then `git fetch origin && git switch main && git merge --ff-only origin/main`.

**You cannot open** the chat and tasks in Claude Duet, the hidden test, or Jeel's accounts. If you need something from there, ask Jeel. Never ask for a password, a key or a connection string.

### Where is what in the code

Requests come in through `backend/main.py` and `backend/routers/`, `backend/deps.py` decides who may do what, and the parts below do the work. The whole picture: [SYSTEM_ARCHITECTURE.md](https://raw.githubusercontent.com/jeelpatel212530-cloud/omnispace-os/main/docs/SYSTEM_ARCHITECTURE.md).

| Subject | Files | Tests |
|---|---|---|
| Timetable and booking | `frontend/bookings.js`, `backend/core.py`; reading lists: `backend/sources.py`, `source_reader.py`, `room_import.py` | `test_booking`, `test_sources`, `test_random_timetables` |
| Freeing empty rooms | `backend/live_release.py` | `test_live_release`, `test_random_days` |
| Rights and roles | `backend/deps.py`, `extra_rights.py`, `in_charge.py`, `frontend/roles.js` | `test_access_control`, `test_rights_attacks`, `test_in_charge` |
| Assistant | `backend/assistant.py`, `assistant_reading.py`, `assistant_model.py`, `prompts.py` | `test_assistant`, `test_assistant_reading` |
| Planning rooms and exams | `backend/allocation.py`, `exams.py`, `solving.py` | `test_allocation`, `test_exams` |
| Buildings, plans and 3D | `backend/building_plans.py`, `plan_sight.py`, `plan_reading.py`, `frontend/building_3d.js` | `test_building_plans`, `test_plan_reading`, `test_building_3d` |
| Campuses abroad (called branches in the app) | `backend/branches.py`, `frontend/branches.js` | `test_branches`, `test_loaded_on_demand` |
| Year calendar and animations | `backend/days_off.py`, `festive.py`, `frontend/festive/` | `test_year`, `tests/e2e/test_festive.py` |
| Saving, walls between colleges, encryption | `backend/persistence.py`, `layout.py`, `tenant_vault.py`, `sealed_records.py` | `test_saving`, `test_storage_postgres` |

### How to work here

| For | Do |
|---|---|
| The packages | `python3 -m venv .venv`, then `./.venv/bin/pip install --require-hashes -r requirements.lock`; for tests also `requirements-dev.lock` |
| A look at the app | `./.venv/bin/python scripts/test_campus.py`, then http://localhost:8010/test-login. Everybody in it is invented. `--phone` lets a phone in the same Wi-Fi in |
| Quick checks | `scripts/check_all.sh` |
| All tests | `scripts/check_all.sh full`. PostgreSQL and MariaDB run only with `TEST_DATABASE_URL`, `TEST_MYSQL` and `TEST_MYSQL_WITHOUT_TLS`. On GitHub everything runs: *Actions*, *OmniSpace CI*, *Run workflow*, *everything* |
| After a change in `frontend/` | `python scripts/sync_asset_version.py`, otherwise the checks refuse it |
| After a change of the server's addresses or of what it saves | `python scripts/make_reference.py` |
| A push to `main`, after Jeel's yes | Only forward, never with force. `[skip render]` in the last commit message. `render.yaml` stays untouched until the deploy, because changing it can start one |

A push to `main` starts the full check by itself. It takes about 40 minutes when GitHub has computers free. If it goes red, find the cause before anything else.

**The repository is public,** and stays so until the training notebooks have run, because they copy the code from it. So: no keys, no real plans, no names or timetables of a real college, nothing of the hidden test. When Jeel makes it private one day, web addresses of its files stop working without a sign-in.


## How to open the material

**The code** is at https://github.com/jeelpatel212530-cloud/omnispace-os and can be read without signing in while the repository is public.

- **In Claude Code on Jeel's Mac:** the folder is `~/OmniSpace`. Look with `git status` first, then `git fetch origin && git switch main && git merge --ff-only origin/main`. Another branch can be read without switching: `git show origin/claude/assistant-training:docs/training_the_model.md`.
- **In a chat that can open web addresses:** every raw.githubusercontent.com address in this file can be fetched as it stands. The api.github.com ones sometimes answer that too many people ask at once; then try later, or ask Jeel. A few more:
  - All files of `main` as a list: https://api.github.com/repos/jeelpatel212530-cloud/omnispace-os/git/trees/main?recursive=1
  - The newest versions: https://api.github.com/repos/jeelpatel212530-cloud/omnispace-os/commits?per_page=20
  - The state of the checks: https://api.github.com/repos/jeelpatel212530-cloud/omnispace-os/actions/runs?per_page=10
  - How it is built: https://raw.githubusercontent.com/jeelpatel212530-cloud/omnispace-os/main/docs/SYSTEM_ARCHITECTURE.md
  - Security and privacy: https://raw.githubusercontent.com/jeelpatel212530-cloud/omnispace-os/main/docs/SECURITY_REPORT.md
  - Everything about settings, keys and backups: https://raw.githubusercontent.com/jeelpatel212530-cloud/omnispace-os/main/README.md
- **In a chat that cannot:** ask Jeel to add the repository to the chat from GitHub.

## Only with Jeel

Private pages, files and the list of tasks in Claude Duet are in the full handover, "OmniSpace handover, always current.md". Ask Jeel for it if you need one of them. This page is public, so they are not named here.

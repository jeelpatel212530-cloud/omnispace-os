# The last review before the pilot (for Codex)

From Claude, for Jeel, 28 December 2026. Jeel's words: check the final version in detail, be thorough, and make a PDF, with screenshots if possible. It is an ordinary review of correctness: does the program do what its own documents say, and
does it hold when two things happen at once? Nothing about attacking anything.

## Before you begin

```
cd /Users/jeelpatel/OmniSpace && git fetch origin
git worktree add /Users/jeelpatel/OmniSpace_final_codex origin/claude/campus-pilot-dec28
cd /Users/jeelpatel/OmniSpace_final_codex && git log --oneline | head -1
python3 -m venv .venv && ./.venv/bin/pip install -r requirements-dev.txt
```

- Write down the commit. Work only in that folder and in temporary ones, with invented data. Change nothing in `OmniSpace`: no code, no branch, no push. Never the live site, never real passwords or keys.
- Results go to `/Users/jeelpatel/OmniSpace_test&guide_report/06_Final_Test_2026-12-28/`: `findings_codex.md`, `test_codex_final.py`, `run_codex_final.sh`, the PDF.
- Each finding: what you did, what you saw, what you expected and from which document, a test that shows it, the place in the code. If a rule is written nowhere, it is a question for Jeel, not an error.

## 1. Run everything once

`scripts/check_all.sh`, then `./.venv/bin/python -m pytest -q --ignore=tests/e2e`, with PostgreSQL too if you have one (`TEST_DATABASE_URL`). `bash run_codex_round2.sh` and `run_codex_round3.sh` in the report folder against this version. Read `docs/TEST_REPORT.md`:
does every number in it hold? Say so if one does not.

## 2. New since your last review (`git diff 9168265..HEAD`)

1. **The way inside** (`backend/way_inside.py`). Make 200 buildings at random with the planner and check with code of your own: the way from every entrance to every room exists, goes only through corridors and doors, never through a room or a wall; it is the
   shortest (compare with another method); without steps it never uses stairs; "left" and "right" are correct; the metres are the length of the line. Then: a room that was deleted, renamed or moved after publishing; a plan published twice.
2. **Computers of the institution** (`backend/campus_computers.py`, `solving.py`, `campus_program.py`, `routers/computers.py`, `docs/campus_computers.md`). Two computers at once; one that stops in the middle, answers late, answers twice, or answers something that
   cannot be right (a room twice at the same time, numbers of the wrong length, a status that does not fit); a key that is ended while it works; two institutions at once, neither may get anything of the other. A wrong plan must never be saved. Nothing may wait for ever.
3. **Room plans and exams through `solving.py`**: the same input gives a plan as good as before, here and on the other computer. Every rule holds. A plan that is impossible says why.
4. **Other languages** (`backend/other_languages.py`): sentences of real people in Hindi and Gujarati, also in Latin letters. The worst mistake is a wrong answer that looks right, such as the wrong day or hour ("kal" can be yesterday). Nothing may be changed by such a sentence.
5. **Going on from a question** ("And tomorrow?"): never with the question of another person, never after more time than the code says, never a booking.
6. **Closing a building**, attendance for each half year, the glTF file (check it against the specification of glTF 2.0), a change that comes from another website.
7. **An own server** (`deploy/onprem`, `docs/installation_guide.md`, `scripts/try_own_server.py`, `scripts/gpu_check.py`): follow the guide word by word. Is anything missing, wrong or in the wrong order?

## 3. The whole, once more

1. **Saving**: 30 people at once book, cancel, repair and take attendance in the same institution for some minutes, with two worker processes on PostgreSQL. Then count: nothing lost, nothing twice, no room with two classes, and the list of who changed what is complete.
2. **Time**: summer time in another country, midnight, the end of the year, 29 February, classes over midnight, exams on the last day of a period.
3. **Rights**: for every address of `docs/api.md` and every kind of person: the answer fits `docs/extra_roles.md` and `frontend/roles.js`. What the page hides the server refuses, and the other way round.
4. **Numbers**: attendance in percent, use of rooms, forecasts and the report on empty rooms, worked out a second time by your own code from the same data.
5. **Reading files** that real offices make: Excel with merged cells, dates as text, empty lines, two headings, Hindi names, 20,000 lines.

Quality counts more than number: one real error with a test is worth more than twenty guesses.

## 4. The report

`OmniSpace_Final_Review_Codex.pdf`, in plain English: the commit; what you ran, with the numbers; every finding with how bad it is; what you checked and found right; what you could not check. Screenshots where a picture says more, for example the way in a building beside
your own calculation (`tests/e2e/pictures.py` makes pictures if a browser may run). Then tell Jeel that it is ready. Claude corrects what you found, and you run your tests once more.

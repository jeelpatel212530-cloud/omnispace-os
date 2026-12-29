# Round 2: own roles and other places (for Codex)

From Claude, for Jeel, 29 December 2026. This is an ordinary check of correctness: does the program do what its own documents say, and are the answers of the server right? Gemini goes through the pages in Chrome with pictures, so leave
that out. If something cannot be run here or is refused, write NOT TESTED with the reason and go on. Gemini takes it over.

**In this round:** `docs/extra_roles.md` (institutions make their own roles) and `docs/places.md` (other places on the campus), with what they touch. The whole app was tested last night: don't repeat it. **Not in this round:** making a
building from a plan or a photo. That comes in round 3.

## 1. Set up

A copy of its own, fixed to the version that is tested. It touches nothing in `OmniSpace`.

```
(
COPY="$HOME/OmniSpace_round2_codex"
RESULTS="$HOME/OmniSpace_test&guide_report/07_New_Features_2026-12-29"
cd "$HOME/OmniSpace" || exit 1
git fetch origin || exit 1
[ -e "$COPY" ] && { echo "STOP: $COPY is there already. Is it from this round? Then go on with step 2."; exit 1; }
git worktree add --detach "$COPY" 0e180b5 || exit 1
cd "$COPY" || exit 1
echo "The copy is here:    $(pwd)"
echo "It is this version:  $(git rev-parse --short HEAD)   (must be 0e180b5)"
mkdir -p "$RESULTS" && echo "Results go here:     $RESULTS"
python3 -m venv .venv && ./.venv/bin/pip install -q -r requirements-dev.txt && echo "READY"
)
```

It must say the folder `OmniSpace_round2_codex` directly in your home folder (on Jeel's Mac `/Users/…/OmniSpace_round2_codex`, not inside `OmniSpace` or the report folder), `0e180b5` and `READY`. If not, stop and tell Jeel what it says. Work only in that copy, with invented data. Change no code of the app, no branch, no push, never the live site.

Results: `findings_codex.md`, `test_codex_round2.py` and `run_codex_round2_new.sh` in the results folder. Each finding: what you did, what you saw, what you expected and in which document that stands, a test that shows it, the place in the code. If a
rule is written nowhere, it is a question for Jeel, not an error.

## 2. Run what is there

`PYTHON=./.venv/bin/python bash scripts/check_all.sh`, then `./.venv/bin/python -m pytest -q --ignore=tests/e2e`. `git diff --stat 02ad3ef..HEAD` shows what is new. Start with `backend/in_charge.py`, `backend/extra_rights.py`, `backend/governance.py`,
`backend/amenities.py`, `tests/test_in_charge.py`, `tests/test_amenities.py`. `tests/campus_case.py` has a small institution for tests.

## 3. Own roles

The rule: whoever makes a role is in charge of it, and nobody can give, make, change or keep more than they have themselves.

1. **The rule as a calculation of its own.** Write a small model of `docs/extra_roles.md` in your own words (who is in charge of whom, which rights each person has, in which order rules count). Make 300 random institutions with 5 to 40 people, up to five levels, roles that allow and
   forbid, roles that build on others, and changes in random order: make, change, copy, give, take back, pause, delete, change who is in charge, remove a person, change a basic role. After every step the server and your model must agree for every person and every right.
2. **Consistency after every step**: nobody has through a role of somebody in charge a right that this person lacks; nobody is in their own charge, also not around a circle; every person and role has somebody in charge who is still there, or the admins; no role is lost.
3. **Two changes at the same moment** in two threads and with two worker processes: the admin takes a right away while the head gives it on; two people change the same role; a head is removed while a role is made. Afterwards point 2 must still hold.
4. **The page and the server agree.** `may()` in `frontend/roles.js` decides what is shown. For each single right as the only extra one, for a student and for a teacher: every address of `docs/api.md` answers as `docs/extra_roles.md` says, and what the page shows is not refused. Make a table.
5. **Data from before.** Load data that was saved by version `02ad3ef` (members and roles without anybody in charge) into this version, change something, save, load again. Nothing may be lost or get stronger, and the admins are in charge.
6. **Every sentence** of `docs/extra_roles.md`: true or not?

## 4. Other places

1. **Opening times** (`is_open`, `opens_next`, `hours_in_words`): compare with a calculation of your own for each minute of two weeks: over midnight, the same time twice, single days, every day, the hours when clocks change in Berlin and New York, institutions in other time zones.
2. **Classes never go there.** 200 random campuses with courts, fields, hostel rooms, canteens and guest rooms: automatic room plans, exams, free rooms, moving a class, the operations agent, *What if?*. None of them ever uses one. A hostel room cannot be booked by any address, and its air and power are never switched.
3. **Numbers**: do seats, use of rooms, forecasts and the overview count a court or a hostel room where only rooms for classes are meant? Work it out a second time from the same data and say where it changes a number that a dean reads.
4. **Adding, changing, deleting** by the server's addresses: every kind, with 0, 1 and 60 courts, codes that are taken, names that are taken, an institution without any rooms, a playground that becomes a hostel, an old outdoor area that becomes a place. No leftover floors, wings or rooms.
5. **Visitors' parking**: number of places changed while visitors are there, to fewer than are used, a place that is deleted while a pass names it.
6. **Lists of rooms** (`room_type` in `backend/source_reader.py`): 100 real names of rooms from Indian colleges. Which are read as the wrong kind?
7. **The assistant**: 60 questions about places in ordinary English, also with names that contain ordinary words ("Park View Hostel", "Pool Block", "Library Cafe") and questions that are not about a place ("When does the exam period open?", "Is room A101 open?"). The worst mistake is a wrong answer that looks right.
8. **Every sentence** of `docs/places.md`: true or not?

Quality counts more than number: one real error with a test is worth more than twenty guesses.

## 5. The report

`OmniSpace_Round2_Codex.pdf` in the results folder, in plain English: the version; what you ran, with the numbers; every finding with how bad it is; what you checked and found right; what was NOT TESTED, so that Gemini can do it. Tell Jeel that it is ready.

## 6. Afterwards

When Jeel has the PDF, this removes the copy. The results stay:

```
git -C "$HOME/OmniSpace" worktree remove --force "$HOME/OmniSpace_round2_codex" && git -C "$HOME/OmniSpace" worktree list
```

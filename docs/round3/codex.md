# Round 3: a building from its drawing (for Codex)

From Claude, for Jeel, 29 December 2026. An ordinary check of correctness: does the program do what `docs/plans_from_drawings.md` says? Gemini goes through the pages in Chrome, so leave that out. If something cannot be run or is refused, write NOT TESTED
with the reason and go on.

## 1. Set up

```
(
COPY="$HOME/OmniSpace_round3_codex"
RESULTS="$HOME/OmniSpace_test&guide_report/08_Plans_2026-12-29"
cd "$HOME/OmniSpace" || exit 1
git fetch origin || exit 1
[ -e "$COPY" ] && { echo "STOP: $COPY is there already. Is it from this round? Then go on with step 2."; exit 1; }
git worktree add --detach "$COPY" 3215bb9 || exit 1
cd "$COPY" || exit 1
echo "The copy is here:    $(pwd)"
echo "It is this version:  $(git rev-parse --short HEAD)   (must be 3215bb9)"
mkdir -p "$RESULTS" && echo "Results go here:     $RESULTS"
python3 -m venv .venv && ./.venv/bin/pip install -q -r requirements-dev.txt && echo "READY"
)
```

It must say `3215bb9` and `READY`. If not, stop and tell Jeel what it says. Work only in that copy, with invented data. Change no code of the app, no branch, no push, never the live site.

**Did you begin with an older version?** Keep what you have. The program that opens pictures was replaced since then, so only repeat part 3, points 1 to 3, with pictures (PNG, JPG, WebP, TIFF, BMP, GIF) on this version, in a copy with another name (put `_b` behind it).
If `pip` starts to build `opencv` itself, the Mac is older than macOS 15: stop that, and tell Jeel.

**Plans of a real institution are private.** They stay on this computer: never into the repository, the PDF, a picture in the PDF or any service on the internet. Write only numbers about them, for example "6 of 11 rooms".

Results in the results folder: `findings_codex.md` and `test_codex_round3.py`. Each finding: what you did, saw and expected, the document where that stands, a test that shows it, the place in the code.

## 2. Run what is there

`PYTHON=./.venv/bin/python bash scripts/check_all.sh`, then `./.venv/bin/python -m pytest -q tests/test_plan_reading.py`. Start with `backend/plan_files.py`, `backend/plan_sight.py`, `backend/plan_reading.py`, `backend/building_plans.py`, `tests/drawings.py`.

## 3. What to check

1. **The numbers.** `tests/drawings.py` draws plans whose rooms are known. Write a generator of your own that draws differently: other widths of walls and doors, doors as arcs and as gaps, rooms in L shape, colours, 50 to 400 pixels for each room. 100 plans. How many rooms are at the
   right place, how many are too many? Do the numbers in the document hold? For which kind of drawing does it fail?
2. **Files.** DXF in metres, millimetres, feet and without a unit; two floors beside each other and above each other; PDF with a scale, with several pages, turned pages, mixed sizes; SVG with transforms, nested groups, styles in CSS. Is the size in metres right?
3. **Pictures and limits.** `backend/pictures.py` is new: phones held in every way (EXIF 1 to 8), transparent and 16-bit pictures, scans with several pages, a small file that says it is enormous. Damaged, empty and very large files, a file with the wrong ending, 9 floors, 401 rooms. Every answer is a sentence and never an error 500, and the server goes on working for others meanwhile.
4. **What is guessed is marked.** For 50 plans: every room whose kind, number, seats or size did not come from the file is marked, and nothing can be published before the tick.
5. **What the model says is checked.** Put a stand-in in the place of the model that answers with unknown kinds, room numbers that do not exist, very long names, broken JSON, nothing at all, or too late. The plan must stay as it was, and the page must get a plain sentence.
6. **The drawing stays inside.** Without the tick for this one drawing no address outside is called, whichever model the institution has chosen.
7. **Rights.** Every address with `drawing` in `docs/api.md`, as each kind of person and as the admin of another institution.
8. **Published buildings.** Rooms do not lie on each other, floors fit, every room can be reached or it is said that it cannot, numbers are there once only. Then: does booking, the way inside and *Rooms for classes* work with them?
9. **Every sentence** of `docs/plans_from_drawings.md`: true or not?

One real error with a test is worth more than twenty guesses.

## 4. The report

`OmniSpace_Round3_Codex.pdf` in the results folder, in plain English: the version, what you ran with the numbers, every finding with how bad it is, what was right, what was NOT TESTED. Tell Jeel that it is ready.

## 5. Afterwards

When Jeel has the PDF, this removes the copy. The results stay:

```
git -C "$HOME/OmniSpace" worktree remove --force "$HOME/OmniSpace_round3_codex" && git -C "$HOME/OmniSpace" worktree list
```

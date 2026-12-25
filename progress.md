# Progress

What is done, what is being done, and how to carry on. Updated after every step.
Future work is in [future_work.md](future_work.md).

**Last update:** 25 December 2026, 20:50 IST

## Who does what

| Who | Job |
|---|---|
| Claude | Code: fixes, storage, review and merging |
| Codex | Independent test of the code |
| Gemini | Live Chrome testing, the PDF report with screenshots, and all documentation |
| Jeel | Decisions, approvals, sign-ins, secrets |

## Rules everyone follows

- The live site stays suspended until the "Before launch" list in future_work.md is done.
- The platform owner and master admins see nothing of an institution until its admin allows it.
- Commit only when Jeel asks. Do not push: a push starts a deploy on Render.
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

Four AI testers then used the test institution as its owner, its staff and students, an attacker and a usability reviewer. They found the list below.

## In progress

| Part | State |
|---|---|
| Rooms, timetable, booking, calendar import, repairs, buildings | Starting |
| Storage: rows instead of one text, several workers, real backup | Starting |
| AI assistant, voice, analytics, energy, notifications | Waiting for the first two |
| Screens: right institution, roles, daily jobs, plain words, phone | Waiting for the first two |

After each part: Claude reviews it, merges it, runs every test, saves it here. After all four: Codex tests, Gemini tests in Chrome and writes the documents, then commit.

## How to carry on in a new session

1. Read this file, then future_work.md.
2. Run the tests: `./.venv/bin/pip install -r requirements-dev.txt`, then `PYTHONPATH=. ./.venv/bin/python -m pytest -q --ignore=tests/e2e`
3. Continue with the first unfinished row above.

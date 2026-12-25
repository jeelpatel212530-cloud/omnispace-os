# Progress

What is done, what is being done, and how to carry on. Updated after every step.
Future work is in [future_work.md](future_work.md).

**Last update:** 25 December 2026, 22:35 IST

## Who does what

| Who | Job |
|---|---|
| Claude | Writes the code, in this folder, in small commits on the branch `pilot-readiness` |
| Gemini | Live Chrome testing, small error fixes, the PDF report with screenshots, and all documentation |
| Codex | Independent test of the code |
| Jeel | Decisions, approvals, sign-ins, secrets |

## Rules everyone follows

- The live site stays suspended until the "Before launch" list in future_work.md is done.
- The platform owner and master admins see nothing of an institution until its admin allows it.
- Commit each finished step once its tests pass. Do not push: a push starts a deploy on Render.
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

Gemini also began on the rooms part on 25 December at 22:00, because this file was out of date. Everything in that draft is covered by item 9. It is kept on the branch `gemini-rooms-draft`.

## In progress, one after the other

| Part | State |
|---|---|
| Codex's 15 findings about access and accounts | Done: `tests/test_access_round1.py` |
| Storage limits: archive for old records, messages with retries, shared request limits, late-repair message, real file to move to an own server | Done: `test_archive`, `test_messages`, `test_request_limits`, `test_encryption_and_backup`. Screens for the archive and the sensor keys come with the screens part |
| AI assistant, voice, energy, notifications | Not started |
| Screens: right institution first, roles, daily jobs, plain words, phone | Not started |

After each part: every test on SQLite and PostgreSQL, a live check with the test institution, a commit here, this file updated. Then Gemini runs its 79 checks (`05_Final_Build_Test_2026-12/test_plan.md` in the report folder) and Codex tests again.

## How to carry on in a new session

1. Read this file, then future_work.md.
2. Run the tests: `./.venv/bin/pip install -r requirements-dev.txt`, then `PYTHONPATH=. ./.venv/bin/python -m pytest -q --ignore=tests/e2e`
3. Continue with the first unfinished row above.

# Plan: what was built in which order, and what comes next

The specification names eleven phases. Most of them were finished on the branch `campus-os` before 28 December (list in [../progress.md](../progress.md)). This is what each still needed.

| Phase | Before 28 December | On 28 December | Open |
|---|---|---|---|
| 0 Audit | Reviews by Gemini and Codex | Whole check on three databases, comparison with the specification, these documents | |
| 1 Institutions, sign-in, rights | Done | | A right for one building alone (Jeel decides) |
| 2 Campus, rooms, editing | Done | Department and position of a building, closing a whole building at once | Permanent seat numbers |
| 3 Drawing buildings, 2D and 3D | Done, for admins | For everybody, with ways inside and outside; glTF | Import from DXF or IFC |
| 4 Rooms and exams | Done | On a computer of the institution | |
| 5 Attendance | Done | By semester | A real machine |
| 6 Assistant and models | Done | Hindi and Gujarati, going on from a question, model on a computer of the campus | Evaluation with a larger model |
| 7 Roles and tasks | Done | | |
| 8 Forecasts | Done | | Real numbers of an institution |
| 9 Cloud and own server | Done | Rehearsal with the data of `main`, settings and costs for Render | The first deploy, after Jeel's yes |
| 10 Security, tests, measurements | Done | Requests from other websites refused, new measurements | A test by an independent company |

## The phases of 28 December

### A. Heavy work on computers of the institution
1. **Built:** the campus program takes rooms, exams, invigilators and questions to a language model, works them out and sends the answer. A card shows which computers are connected.
2. **Files:** `backend/campus_computers.py`, `backend/solving.py`, `backend/routers/computers.py`, `backend/campus_program.py`, `frontend/computers.js`; changes in `allocation.py`, `exams.py`,
   `ai_models.py`, `knowledge.py`, `spatial_ai.py`.
3. **Decision:** the campus asks for work, so no port has to be opened. The list of work is in memory: after a restart the person presses again. Small plans stay on the server.
4. **Tests:** `test_campus_computers`; once with a real server and the real program over HTTP. Highest memory with 200 classes and 150 rooms: 180 MB instead of 320; 300 classes and 300 rooms: 232 MB instead of 600.
5. **Security:** a key only for this; every plan is checked again; no names in it.
6. **Remains:** with several server processes the work is picked up more slowly. Not tried with a real graphics card.

### B. Models and ways for everybody
1. **Built:** plan and 3D for everybody of the institution, the way from door to door, step-free, distance and direction with GPS, Google Maps.
2. **Files:** `backend/way_inside.py`, `frontend/way.js`, `frontend/plan_view.js`; changes in `buildings.js`, `rooms.js`, `building_plans.js`, `routers/spaces.py`.
3. **Decision:** phones draw the picture themselves, so the server has no graphics work at all. Inside, one scans the QR code of a door instead of trusting GPS.
4. **Tests:** `test_way_inside`, and the browser test `a_building_from_words_to_the_campus`.
5. **Security:** the position stays on the phone.
6. **Remains:** buildings without a published plan have only the description.

### C. The rest of the gaps
Languages, going on from a question, semester, glTF, department, closing a whole building, second lock against other websites. Files: `other_languages.py`, `assistant.py`, `plan_geometry.py`, `attendance_trends.py`, `engines.py`, `main.py`.
Tests: `test_other_languages`, `test_building_plans`, `test_attendance_trends`, `test_security_findings_gemini`.

**What stops us:** nothing in the program. The deploy waits for Jeel's yes.

## Next, in this order

1. First deploy with the site closed ([first_deploy_render.md](first_deploy_render.md)), after Jeel's yes.
2. One computer of the college as a "computer of our institution", with Ollama and a graphics card if there is one; then `tests/ai_evaluation.py` with its model.
3. One building of the college drawn and published; five people find a room with it.
4. One real source of data (timetable or attendance machine).
5. What the pilot shows. Only then import from DXF, permanent seats, rights for one building.

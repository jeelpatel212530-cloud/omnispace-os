# What of the specification is there

28 December 2026, branch `claude/campus-pilot-dec28`. **Yes** means: in the program, and a test of it ran that day. **Partly** says what is missing. **New** was built on 28 December.

## 2. Assistant

| Asked for | State | Where |
|---|---|---|
| Commands in normal words, answers that depend on who asks | Yes | `assistant.py`, `test_assistant`, `test_assistant_reading` |
| Several questions in a row ("and tomorrow?") | **New** without a language model, for questions about rooms; with one, it gets the last sentences of the talk | `test_other_languages`, `assistant_model.py` |
| Other languages | **New**: usual questions about rooms in Hindi and Gujarati, the answer is in English. Everything else needs a language model | `other_languages.py` |
| Rules of the house from documents, with the source | Yes | `knowledge.py`, `test_knowledge` |
| Tools, typed answers, preview and a yes before a change | Yes | `supervisor.py`, `test_supervisor` |
| Reports, analysis, reasons for a proposal | Yes | `test_supervisor`, `test_operations_agent` |
| The eight example commands | All understood, tried one by one on 28 December | |

## 3. Models

OpenAI, Claude, Gemini, Ollama, vLLM and others with the same form; choice, stand-in, limits, cost, versions, embeddings, own model only: **yes**, see [AI_ARCHITECTURE.md](AI_ARCHITECTURE.md).
**Not proven:** real keys of OpenAI and Claude; a model on a real graphics card.

## 4. The campus as data

| Asked for | State |
|---|---|
| Institution, campus, building, floor, room | Yes, each with its own id |
| Seat | **Partly**: a room knows its number of seats; a seat with a number exists in an exam. Permanent seats would need a drawing of every room |
| Building: name, place, floors, size, entrance, step-free, department | Yes; department and "take the position of this device" are **new** |
| Building: open or closed | Yes: a room, a wing or a floor; the whole building with one press is **new**. Classes that lose their room are listed |
| Room: all listed properties, own types | Yes |
| Everybody sees the building, flat and in 3D, and finds the way inside and to it | **New**: `way_inside.py`, `frontend/way.js`, `test_way_inside` |

## 5. Drawing a building

| Asked for | State |
|---|---|
| From a sentence to a checked plan, with what is missing or contradicts | Yes: `building_plans.py`, `test_building_plans` |
| 2D and 3D, choose and move rooms, versions, undo and redo, publish with all rooms | Yes. **New**: a detailed 3D view with materials, light, doors, windows and furniture, to walk in; windows and furniture are made up, and the page says so: `building_3d.js`, `test_building_3d`, `test_detailed_3d` |
| Rules on size, doors, corridors, stairs, lifts, collisions, neighbours | Yes: `plan_geometry.py`, `test_generated_plans` |
| Walk through a building and use it: rooms, stairs, lift, doors, boards, the counter of the canteen | **New** (30 December): `building_walk.js`, `building_inside.js`, `building_play.js`, `test_building_3d` |
| An institution's own logo, pictures, videos, names, tags and interactions in 3D, by an editor or in its own words | **New** (30 December): `interiors.py`, `interior_words.py`, `own_files.py`, `building_editor.js`, `test_interiors`, `test_interior_words`. Also every single part, its size, place, material and colour: `interior_looks.py`, `part_words.py`, `building_parts.js`, `test_interior_looks`. Each branch has its own, guests only look, and a moved building keeps its inside: `test_interiors_branches` |
| Export | SVG, DXF, JSON; **new** glTF for Blender and other 3D programs |
| Import | From a description, DXF, PDF, SVG, scans and photos, with a person who compares it before it counts, and OmniSpace's own JSON. **Not** from DWG, Revit or IFC: `plan_files.py`, `plan_sight.py`, `test_plan_reading`, [plans_from_drawings.md](plans_from_drawings.md) |
| An architect's drawings with water, drains and wiring as layers in 3D; GLB and IFC models and 360° pictures as they came | **New** (1 January 2027): `architect.py`, `architect_shapes.js`, `architect_3d.js`, `test_architect`, [from_an_architect.md](from_an_architect.md). Heights that the drawing does not say are marked as assumed. **Not** from DWG, RVT, SKP |
| Shapes | **Partly**: rooms are rectangles |
| Three.js and others looked at | Yes: canvas without a library was kept, reasons in [building_design.md](building_design.md) and [SYSTEM_ARCHITECTURE.md](SYSTEM_ARCHITECTURE.md) |
| Says that a plan is no approved architect's plan | Yes, on the page and in the files |

## 6 and 7. Rooms and exams

Everything on the two lists: **yes** (`test_allocation`, `test_random_timetables`, `test_exams`, `test_exam_seats`, `test_random_days`). Details and limits in
[rooms_for_classes.md](rooms_for_classes.md) and [exams.md](exams.md). **New:** large plans are worked out by a computer of the institution and checked again by the server.

## 8. Attendance

| Asked for | State |
|---|---|
| By hand, from files, with QR codes, from machines, corrections, limits, warnings | Yes: [attendance.md](attendance.md) |
| By course, student, teacher; day, week, month | Yes; semester is **new** |
| Trends, forecast with its range, what is unusual, comparison, students at risk | Yes, with fixed statistical methods, never with a consequence by itself |
| A real machine (eSSL, ZKTeco) | **Not proven** |

## 9. Agents

Eight roles with typed tools, limits, retries, once only, cancel, a yes, and a record: **yes**, see [tasks.md](tasks.md). On purpose they are not eight language models.

## 10. Forecasts

Demand, use, what-if, what is unusual, comparison with the simplest guess, version, drift: **yes**, see [looking_ahead.md](looking_ahead.md). **On purpose not:** deep learning, a training pipeline
for models; there is no authorised data, and 52 weekly numbers do not need it. Forecasts were only tested with made-up numbers.

## 11. Many institutions

Separation, own settings, roles, 17 single rights, roles that people make for those in their charge and never with more than they have themselves, plans with limits, parts to switch off, own look, own choice of models, import, export, backups, list of who changed what: **yes**.
**New, 30 December:** branches in other cities and countries, each with its own buildings, departments, people, clock and free days, on one page with a map; see [branches.md](branches.md). One timetable or one report over several branches: no.
**Partly:** a right for one building or one department alone. Jeel decides whether the pilot needs it. There is no payment in OmniSpace.

## 12. Cloud and own server

Docker for Render, for a rented machine and for the campus, own database, own model, meaning search in the own database, offline core, backups with a test of putting back, own model only:
**yes** ([installation_guide.md](installation_guide.md)). **Not proven:** Render with this version; a computer of a college.

## 13. Security

See [SECURITY_REPORT.md](SECURITY_REPORT.md).

## 14. Pages

All twelve named pages exist. Phone, keyboard, screen reader and contrast are checked in the browser tests.

## 15, 16 and 20. Tests, measurements, documents

[TEST_REPORT.md](TEST_REPORT.md). Every document of the list exists. The demonstration data are described in [demo_data.md](demo_data.md).

## Added after the specification

| Asked for | State |
|---|---|
| Animations for festivals and seasons on the sign-in page and in the app; institutions add their own | Built: 32, each with something that happens at a touch, and own ones from drawings, colours and pictures. [year_and_animations.md](year_and_animations.md) |
| A surprise over the whole page when the site is opened | Built: once a day on each device, with *Skip*, and the admin can leave it off |
| Navratri with the goddess of each norta and a pandal at a touch, Uttarayan with ordinary houses | Built |
| Annual functions and special events with name, date and place | Built |
| A calendar of the year for each institution: days on and off, holidays, events, linked to an animation or not | Built. **Not there:** a day that follows the timetable of another weekday, copying a year into the next |

## Not proven with the real thing

Everything above was tested with made-up institutions. Only a pilot can show: real sensors, a real attendance machine, a real SQL Server or ERP, a graphics card with a large model, real phones in
real corridors (the position inside a building is off by 10 to 50 metres), Google sign-in at the real address, and people who have never seen the program.

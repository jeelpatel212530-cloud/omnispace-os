# Audit of the project

28 December 2026, on the branch `claude/campus-pilot-dec28`. The question was: what of the specification "Campus Operating System" (28 December) is already there, what is not?
Read were the code, not only the documents; what counts as there has a test that was run on that day ([TEST_REPORT.md](TEST_REPORT.md)). The result section by section is in
[FEATURE_MATRIX.md](FEATURE_MATRIX.md).

## What it is

| | |
|---|---|
| Server | Python 3.12, FastAPI, one process; about 42,000 lines in `backend/`, 331 addresses in `backend/routers/` ([api.md](api.md)) |
| Pages | HTML, CSS and plain JavaScript in `frontend/`, no build step and no script from outside; 33 scripts, about one for each part of the menu |
| Data | PostgreSQL (Neon in the cloud) or SQLite; one row for each record, walls between institutions in the database itself ([database.md](database.md)) |
| Solving | Google OR-Tools (CP-SAT) for rooms, exams and invigilators |
| Language models | Optional: OpenAI, Claude, Gemini, or an own one through Ollama or vLLM ([AI_ARCHITECTURE.md](AI_ARCHITECTURE.md)) |
| Where it runs | Docker: Render, a rented machine (`deploy/own-cloud`), or the institution's own server (`docker-compose.onprem.yml`) |
| Checks | More than 1,300 tests, browser tests, style, types, security patterns, known weaknesses of packages, on every push (`.github/workflows/ci.yml`) |

## What depends on what

- `backend/main.py` puts everything together: turn of each institution, saving, limits, headers, the list of who changed what.
- `backend/deps.py` makes one of each part and holds the checks of rights. The routers only read a request and call a part.
- `backend/core.py` holds the records and the rules about rooms and time; `persistence.py`, `database.py` and `layout.py` save them.
- Everything that plans (`allocation.py`, `exams.py`, `foresight.py`) solves through `solving.py`; everything that asks a language model goes through `ai_models.py`; everything that
  calls an address somebody typed in goes through `outbound.py`.
- Packages: 15 direct ones in `requirements.txt`, all pinned with their fingerprints in `requirements.lock`. Known weaknesses on 28 December: none (`pip-audit`).

## Before the work of this evening

The base was sound: style, types and security checks passed, and so did all tests on SQLite, PostgreSQL and MariaDB except one that was wrong itself. Of the twenty sections most were there. These were the gaps:

| Gap | Done now |
|---|---|
| Large plans needed 600 MB on the server; the free one of Render has 512 | A computer of the institution works them out ([campus_computers.md](campus_computers.md)) |
| A language model could only be reached by the server, not in a campus behind a firewall | The same computer runs it, on its own graphics card |
| The plan of a building was only for the admin | Everybody of the institution sees it, flat and in 3D |
| No way inside a building, only "door 3 on the left" | Drawn and described from door to door, over stairs or lift, also without steps, also between two buildings |
| Nothing used the position of the phone | *Where am I?* shows distance and direction to the buildings and opens Google Maps; the position stays on the phone |
| Questions in Hindi or Gujarati needed a language model | The usual ones are understood without |
| "And tomorrow?" was not understood | It goes on from the question before |
| Attendance by day, week and month, not by semester | Added |
| No 3D file for other programs | glTF |
| A building had no department and could only be closed wing by wing | Both added |
| A second lock against requests from other websites | Added |
| Three browser checks were out of date | Corrected |
| The documents asked for by name | These |

## Weak spots that stay

- **One process.** The records are in the memory of the server. For a university of 1,500 rooms and 20,000 classes that is 160 MB and fast, but one server answers about 25 to 35 requests a second
  ([TEST_REPORT.md](TEST_REPORT.md)). More processes work (`WEB_CONCURRENCY`), each with its own copy.
- **Long files.** `spatial_ai.py`, `routers/spaces.py`, `core.py` and `voice_assistant.js` have more than 2,000 lines each. They work and are tested, so they were not taken apart.
- **Style and types** are only enforced for the newest and most delicate files, not for all.
- **Not proven with the real thing:** see [FEATURE_MATRIX.md](FEATURE_MATRIX.md), last part.

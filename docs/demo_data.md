# Data for trying things out and for showing them

Everything here is invented. None of it may be mixed with real data.

| What | Where | What it holds |
|---|---|---|
| Test Campus University | `scripts/test_campus.py`, file `data/test_campus.db` | buildings, rooms, a week of classes, a group of students, people for each role |
| Two sample institutions | loaded by `start.sh` | rooms, a timetable and sensors, without signing in |
| Sample timetable | `pilot_kit/sample_block_timetable.csv` and `.ics` | a week of classes to import |
| Measurements | `tests/benchmarks.py` | makes campuses of 27 and 427 rooms and measures them |
| Questions for the assistant | `tests/ai_evaluation.py` | 47 questions, 8 wishes, and documents with orders hidden in them |

## Showing it in ten minutes

1. `./.venv/bin/python scripts/test_campus.py --fresh`, then http://localhost:8010/test-login as Asha Rao (owner).
2. *Assistant*: "Create a new academic building with five floors and 6 classrooms on each floor", then *Start the task*, look at the draft, *Yes, do it*.
3. *Plan a building*: the same building in 3D.
4. In a private window as the facility manager: *Rooms for classes*, find other rooms for the classes of a closed room, and ask for approval.
5. As the owner: approve it. *Records and settings*, *Who changed what* shows both people.

The forecasts show only "needs at least 8 numbers" here, because the test institution has no past.

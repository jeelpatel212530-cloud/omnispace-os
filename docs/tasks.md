# Tasks and approvals: work of several steps

Under **Tasks and approvals**, for the admin, facility managers and people with the right *Change the timetable*. The assistant offers the same: "This is a
task of several steps. Shall I start?"

| Say | Steps |
|---|---|
| "Create a new academic building with five floors …" | draw it, check it, **yes?**, put it into the campus |
| "Generate next month's exam timetable" | look for exam rules in your documents, list the exams, work out times and rooms, check every rule, **yes?**, publish |
| "Optimize classroom utilization next week", "Fix the room problems" | collect the classes, work out rooms, check every rule, **yes?**, change the timetable |
| "Allocate rooms for 2,000 students tomorrow from 10 am to 12 pm" | find free rooms, check them, **yes?**, book |
| "Generate an institutional performance report" | count rooms, repairs, exams and use, add the forecast, count again. Attendance is added for those who may see it. Print or save as PDF |

What is missing, a day say, is asked for. Under *Waiting for a decision on other pages* stands everything else that waits for you.

## Who does what

There are eight roles (Supervisor, Campus design, Rooms, Exams, Attendance, Analysis, Documents, Checker). **They are not eight language models.** Each owns a
few tools, and a tool is an ordinary function of OmniSpace with typed arguments. Which tools a task uses and in which order is fixed in `RECIPES`
(`backend/supervisor.py`). The brief asked not to use agents where a simple function is more reliable, and this is such a place: a solver finds rooms better than a
model, and a rule can be tested.

A language model is asked for two things: to read a wish in other words or another language, and to read the description of a building. It fills in a form, and
every entry is checked. A number that is not in your sentence is thrown away and asked for. It never chooses a tool and never says yes. Without a model the
sentences above still work, in English.

## What keeps it under control

- **Rights.** Every step is made with the rights of the person who has the task open, and they are checked again at every step.
- **Approval.** Only the last step changes the campus, always after a check, and always after a yes from somebody who could do it on the page itself. If the plan was
  changed after the check, the yes is refused.
- **The checker** uses other code than what made the plan: `plan_geometry.problems`, `ExamPlanner._changed_since`, `RoomPlanner.problems`.
- **Once only.** The same request sent twice is one task. A step and its mark "done" are saved together.
- **Interruptions.** A step whose server stopped is taken again after 90 seconds, three times at most. If the plan is impossible it says why and does not try again.
- **Limits.** 180 seconds of work, 4 calls to language models, 10 steps, 10 open tasks for a person, 2 working at the same time in one institution. The others wait in line.
- **Cancel** works at any time. The result of a step that is just running is then not saved. Drafts stay on their page.
- **Written down.** Each task keeps its steps, results, times and who said yes, for 90 days. Every request is also in the list of who changed what.

## Limits

- Tasks go on while somebody has the page open. That is on purpose: nothing happens in the name of a person who has left. Opened again, a task goes on by itself.
- The exam task makes one exam for every course of every group. Labs and projects have to be taken out under *Exams*.
- "Allocate rooms" uses the usual seats, not the wider ones for an exam.
- Reading other languages needs a language model. It was tested with prepared answers, and with the own model only where the test report says so.

# Guide for admins

You run the institution in OmniSpace. Facility managers do much of the daily work; some things only you can do.

## The first day

1. **Rooms.** *Plan a building* draws one from a description, or reads the floor plan that you have, from a CAD file, a PDF, a scan or a photo ([plans_from_drawings.md](plans_from_drawings.md)). Or bring in what you have under *Records and settings*. [building_design.md](building_design.md), [connect_your_data.md](connect_your_data.md)
2. **Timetable.** *Timetable and booking* takes a CSV or calendar file and says what does not fit before anything is saved.
3. **People.** *People and permissions*: invite people and give each one a role. Single rights can be given or taken on top of that. A head of department can make roles for their own people, never with more than they may do themselves. [extra_roles.md](extra_roles.md)
4. **Position and entrance of each building.** *Find your way*, *Change* the building. Stand at its door with your phone and press *Take the position of this device*. After that Google Maps leads people there. *Add another place* there: parking, playground, hostel, cafe, pool and others ([places.md](places.md)).
5. **A computer of your own, if you like.** *Our institution*, *Computers of our institution*: it works out large plans and can run a language model, so that a small server is enough. [campus_computers.md](campus_computers.md)
6. **Branches, if you have campuses in other places.** *Our institution*, *Campuses in other places*: each one gets its own buildings, people and local time. [branches.md](branches.md)
7. **Parts.** *Records and settings*, *Parts and plan*: switch off what you do not need. Nothing is deleted. [parts_and_plans.md](parts_and_plans.md)

## What only you decide

| What | Where |
|---|---|
| Put plans for exams or for the rooms of many classes into effect | *Exams*, *Rooms for classes*, or *Tasks and approvals* |
| Put a planned building into the campus | *Plan a building* |
| The drawings of an architect with pipes and wiring, a 3D model, pictures to stand in | *From an architect* ([from_an_architect.md](from_an_architect.md)) |
| How a building looks in 3D: logo, pictures, videos, and what happens when somebody comes | *Find your way*, *3D*, *Stand inside*, *Change it* ([building_design.md](building_design.md)) |
| Who gets more time in exams | *Exams*, *Students who need more time* |
| Whether attendance is taken, and how long it is kept | *Attendance*, *Settings* |
| Who answers free questions: built in, a model on your server, or a service outside | *Records and settings*, *Assistant* |
| Whether the platform's team may look at your data, and until when | *People and permissions* |
| Keys, backups, moving to your own server | *Records and settings* |

You can give several of these to somebody else as an extra right.

## Jobs with several steps

*Tasks and approvals* prepares a building, an exam timetable, rooms or a report from one sentence. It makes drafts and checks them. Nothing changes on the campus before you say yes. [tasks.md](tasks.md)

## The year, festivals and events

*Year calendar* holds holidays, vacations, weekly days off, extra working days and events with their hours and place. Festivals can be taken from a list with checked dates. An entry can bring an animation along, and you can make your own from drawings, colours and pictures: *Our institution* > *Animations*. It can also fill the whole page for a few seconds, once a day, when somebody opens OmniSpace; you can try that with *See it* and leave it off. Nothing is shown before you choose it. [year_and_animations.md](year_and_animations.md)

## Every week

- *Tasks and approvals* shows what waits for you.
- *Operations agent* suggests repairs, moves and empty rooms to free. It asks unless you allowed a kind of step. [freeing_rooms.md](freeing_rooms.md)
- *Look ahead* needs eight weeks of data for a forecast. [looking_ahead.md](looking_ahead.md)

## Data about people

- Attendance is off until you switch it on. Names of students are encrypted and never go to a language model.
- A comparison of groups says that they differ, not why. It must not be the only reason for a decision about a person.
- *Records and settings*, *Who changed what* lists who did what. Nobody can change that list without it being noticed.
- A person who leaves: remove them under *People and permissions*. A student can be removed from the lists together with their marks.

## If something goes wrong

| What you see | What to do |
|---|---|
| "Something has changed since this was planned" | Press *Work it out* again. Somebody booked or closed a room meanwhile. |
| "Names are missing for the room of their own" | Enter the students who get more time, or change the number at the exam. |
| A class has no room | The plan says which rooms were too small, closed or taken. |
| The assistant cannot reach the language model | It answers from its rules. *Assistant* in the settings shows the reason. |
| Something was deleted by mistake | A backup restores the whole institution, not one thing. Ask who runs the server. |

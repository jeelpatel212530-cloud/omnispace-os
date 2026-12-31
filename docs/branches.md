# Branches: one organisation in many places

An organisation can have campuses in other cities and countries. Each branch has its own buildings, departments, rooms, timetable, people, local time and free days. All of them stand on one page with a map of the world,
and people change from one to the other there or with the button at the top. An organisation with one campus sees nothing of this, apart from one card under *Our institution*.

## For the admin

1. *Our institution*, card *Campuses in other places*, **Add a branch**. The first time OmniSpace asks where the main campus is, because it needs the country and the time zone.
2. For each branch: name, country, city, address, time zone, the days of the week without classes, and, if somebody there shall look after it, the email address of its admin. A country with one time zone needs no choice.
3. Open the branch. Everything on the page is about it now: add buildings and rooms, bring in the timetable, invite people, as for the first campus.

| Who | What they can do |
|---|---|
| Admin of the main branch | Everything in every branch. Adds, changes and closes branches, and moves a building from one to another |
| Admin of a branch | Everything in their branch. Looks around in the others |
| Teachers, managers, students | What they always could, in their own branch. Somebody can be on the list of several branches, with another role in each |
| Everybody of the organisation, in another branch | Look around: rooms, timetable, directions, 3D, questions to the assistant. No names, no changes. The admin can switch that off for each branch |
| Other organisations | Nothing. Each branch is as closed to them as an institution is to another: own records in the database, own key, own backup |

- **Times** are always those of the branch that is open. The page says how far it is ahead or behind. A class at 10:00 stays at 10:00 when the clocks change in spring. Somebody who corrects the time zone later is asked whether the classes keep the time on the clock or the moment.
- **Free days**: weekly ones (for example Friday and Saturday) with the branch, holidays under *Timetable* in the branch. Exams are not put on either.
- **The assistant** answers about the branch that is open. Name another one ("Which rooms are free in London at 3 pm?", "What time is it in Tokyo?", "And in Sydney?") and it answers there, with the local time. It changes nothing from afar: for a booking in London, open London first.
- **Closing a branch** deletes nothing. Its people cannot get in, nobody sees it, and it can be opened again.
- **Moving a building** takes its floors, rooms, equipment and drawings along. Not while something is booked in it or a room has the number of one that is there already.
- **A plan with limits** counts all branches together.

## Who does the heavy work

| Work | Where |
|---|---|
| Planning rooms and exams, language model, reading plans and photos | On the computers of the branch ([campus_computers.md](campus_computers.md)). If it has none, on those of the main branch, unless its admin switched that off |
| Drawing maps, plans and 3D | On the device of the person who looks |
| Pictures, videos and sounds in 3D | OmniSpace stores uploads in the branch’s database records. A linked video stays on the organisation’s server |
| A whole branch | On **its own server**, if it has one: enter its address with the branch. Then nothing of it is here except the card that leads to it |
| **What our server still does** | Signing in and rights, each search, booking and saved change, the live view, reminders of late repairs, and keeping the records in the database |

Our server does not hold everything in memory. As soon as all institutions together need more than `LOADED_DATA_MB` (setting, see README), rooms, classes, plans and attendance are loaded only for the branches that somebody works with, and the ones
unused for longest leave again. The first person who opens a sleeping branch waits a moment longer. Late repairs are passed on also in a sleeping branch; empty rooms are freed, and the operations agent and attendance do their rounds only where somebody is, and everywhere once a day.
Measured numbers: [TEST_REPORT.md](TEST_REPORT.md), "Many branches".

## How it is built

**Buildings in 3D.** Each branch can [customise its buildings](building_design.md#make-a-building-your-own). Guests from another branch can walk through the current saved version and view the files it uses. They cannot edit it, open drafts or browse earlier versions. The branch admin can turn off visits.

When a building moves, its current interior and up to five earlier versions go with it, including the files they still have. A file used by another building or one of its earlier versions also stays in the original branch. Deleted files stay deleted. The move stops before anything changes if the files would exceed either storage limit. The defaults are 20 MB per branch and 100 MB across the organisation (`INTERIOR_FILES_MB`, `INTERIOR_FILES_MB_ALL_BRANCHES`).

A branch **is an institution of its own** in the program, which knows the main branch it belongs to (`group`). That is why every rule, number of a room, clock, right, key and backup is right for each branch without a special case, and why nothing had to be moved for
organisations that exist already.

- `backend/branches.py`: who is what where, adding, changing, closing, moving. `backend/routers/branches.py`: the addresses.
- `_in_branch()` in `backend/deps.py`: which branch a request is about. The address says it, or what is sent, or the header `X-Branch` that the page adds. The person then has the institution and the role they have there, for this one request.
- `backend/assistant_elsewhere.py`: questions about other branches.
- `backend/persistence.py` (`wake`, `_make_room`) and `ON_DEMAND` in `backend/layout.py`: what is in memory. New code that reads rooms or classes of an institution calls `store._assert_tenant(...)` first, as everywhere: that loads it. `tests/test_loaded_on_demand.py` compares every page with and without it.
- `frontend/branches.js`, `frontend/world.json` (outlines from Natural Earth and time zones from tzdata, both free for every use; made by `scripts/make_world.py`). No map service is asked, so nobody outside learns who looks at which place.
- `python -m tests.worldwide --branches 60` measures an invented organisation.

Not there: one timetable over several branches, moving a class to a room in another branch, and one report over all branches together.

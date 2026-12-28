# Future work

Found by testing on 25 December 2026. Tick an item only when a test proves it.

## Before launch

**Rooms and timetable**
- [x] A room with a class on shows as booked, and frees itself when the class ends
- [x] Booking with a date and time; no double booking; cancel a booking; find a free room
- [x] Calendar import: Indian time zone, weekly classes, cancelled dates, all-day events
- [x] CSV timetable import that really imports
- [x] Every repair has a due time and reaches the alarm; students can report a fault
- [x] Edit and delete buildings and rooms; no invented locations, lifts or sample rooms

**Storage**
- [x] Save rows, not one big text; several workers; each institution separated in the database
- [x] Real encrypted backup outside the database, and a restore that is tested
- [x] Encryption keys that do not sit next to the data

- [x] Old records move to an archive that can be searched; each institution sets how long they are kept
- [x] Messages are kept until they are delivered; late repairs send one; request limits count for all workers together

**Access and accounts (Codex, 25 December)**
- [x] Taking back access closes every open permission; two decisions on one request cannot both count
- [x] Suspending or removing a master admin ends their account's access; appointing one says what is still needed
- [x] A removed person cannot come back through a change or sign-in that was already on its way, nor with an old session after a new invitation
- [x] Two changes at once can never leave an institution without an admin
- [x] A renewal can be used once; signing out ends it on every address of the app
- [x] Each institution has its own key for sensors; a key writes only there
- [x] Live screens stop the moment access ends
- [x] Guest passes only for the institution's own rooms
- [x] A new institution always has a first admin who can really join; a refused one leaves nothing behind
- [x] The access log counts every read, and only changes that happened
- [x] An address that somebody types in never leads the server into its own network
- [x] Every text and every request has a size limit; the browser runs only the app's own scripts

**Assistant and numbers**
- [x] Never acts on the wrong room; answers everyday questions from real data
- [x] No invented advice, savings or energy actions
- [x] Notification settings do not erase each other

**Screens**
- [x] Load the right institution first; no demo leftovers
- [x] New: older records (search, download, how long they are kept), sensor keys, choosing booking times, free rooms, edit buildings, a student's fault report
- [x] Timetable by date: the page loads yesterday to 14 days ahead, any other day is asked for
- [x] Each role sees only what it can use; plain words; works on a phone and with a keyboard

**Attendance**
- [x] Off until the admin switches it on; names encrypted; closed to the platform team for good; one student can be forgotten completely
- [x] The documents for institutions say what is stored when attendance is on (Gemini)
- [ ] The institution's own rules on data protection allow it (each institution, before it switches it on)

**Codex, round 2 (26 December): correctness of imports and bookings**
- [x] 1 A refreshed timetable never puts a class back into a room that an exam took over; the same for calendar files
- [x] 2 Confirming applies exactly what was shown; 7 an empty timetable says what it does, and does it after a "yes"
- [x] 3 Small timetables ask too when more than a third disappears; 5 the same for the campus program
- [x] 4 An import of rooms is saved completely or not at all; 9 a changed building, floor or type is taken over
- [x] 6 The last date can disappear; 8 preview and import agree; 10 a corrected number of people is taken over
- [x] 11 A backup that cannot be found again is not called a success
- [x] 12 A room that somebody is using is not booked without a question, and the teacher in it is told; 13 two moved classes can share one free room
- [x] A caretaker's or any other person's name in a list of rooms is never read

**Timetables of a real department (Claude, 26 December)**
- [x] A list for each section, all sheets at once, afternoon times, ground floor, rooms written in another way
- [x] Days without classes (holidays, festivals, vacation): the weekly timetable makes a pause
- [x] The same room number in several buildings (C-101, D-101), in lists of rooms, building plans, timetables, calendars and the assistant

**Freeing empty rooms (Jeel, 26 December)**
- [x] Only for a reason, never during an exam; the teacher is asked first and gets the room back with one press; one choice for all buildings
- [ ] Try it with real sensors in one building, and look at "taken back" in the report every day of the first week

**Extra roles (Claude, 27 December)**
- [x] The screen says that extra roles do not change yet what somebody can open or do (before, "Forbid" looked as if it worked)
- [x] They count now (Jeel: "fix it ASAP"): fifteen things to allow or forbid, on the server, on every page and for the assistant ([docs/extra_roles.md](docs/extra_roles.md))
- [ ] An extra role for one building or one department alone. Today it counts for the whole institution. Jeel decides first which of the sixteen things should be limited in this way, and whether the pilot needs it: it touches more than sixty addresses

**Outside the code**
- [x] First real Docker build, on Jeel's Mac (27 December): the shared service, the own server and the own cloud start, with backup, restore and a restart
- [x] The specification "Campus Operating System" compared with the program, gaps built (28 December): [docs/FEATURE_MATRIX.md](docs/FEATURE_MATRIX.md)
- [ ] First deploy on Render, with the site still closed to the public. Rehearsed on 28 December with the data of `main` on PostgreSQL; the settings, the order and the costs: [docs/first_deploy_render.md](docs/first_deploy_render.md)
- [x] A lecture hall behind one network address can sign in at once (28 December); before, about ten people a minute
- [ ] Move the Google client secret and the GitHub recovery codes out of Downloads (Jeel)
- [ ] Privacy statements in the proposal match what the app does

## After launch

- [x] Delete a shift; add equipment, note a service, and enter walking times on a screen (27 December)
- [ ] Sensors and switches: the app sends orders on its live feed, a small gateway in the building has to carry them out (BACnet, Modbus)
- [ ] One booking at a time in the assistant; "every Monday" goes through the timetable import
- [ ] Connect real key services (AWS, Azure, Google), or keep them hidden
- [ ] Local AI model on a rented GPU, one day, before buying hardware
- [ ] On-campus version tested on one ordinary computer of a college. On Jeel's Mac it starts and works (`scripts/docker_check.sh`)
- [ ] Attendance of staff on night shifts: today a day ends at midnight
- [ ] Attendance: try it with a real machine (eSSL, ZKTeco); staff can say "I am here" from home, so allow it only from the campus network if an institution wants that; students marking themselves present with a code that the teacher shows; a message when somebody falls below the limit
- [ ] A message on a closed phone when a colleague would like the room (today it is shown when OmniSpace is open)
- [ ] Connect your data: a database where the building of a room stands two tables away (class, room, building) needs a view today, if several buildings have the same number
- [ ] Connect your data: try it with a real SQL Server and with a real ERP of a university

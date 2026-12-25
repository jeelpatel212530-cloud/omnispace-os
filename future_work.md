# Future work

Found by testing on 25 December 2026. Tick an item only when a test proves it.

## Before launch

**Rooms and timetable**
- [ ] A room with a class on shows as booked, and frees itself when the class ends
- [ ] Booking with a date and time; no double booking; cancel a booking; find a free room
- [ ] Calendar import: Indian time zone, weekly classes, cancelled dates, all-day events
- [ ] CSV timetable import that really imports
- [ ] Every repair has a due time and reaches the alarm; students can report a fault
- [ ] Edit and delete buildings and rooms; no invented locations, lifts or sample rooms

**Storage**
- [ ] Save rows, not one big text; several workers; each institution separated in the database
- [ ] Real encrypted backup outside the database, and a restore that is tested
- [ ] Encryption keys that do not sit next to the data

**Assistant and numbers**
- [ ] Never acts on the wrong room; answers everyday questions from real data
- [ ] No invented advice, savings or energy actions
- [ ] Notification settings do not erase each other

**Screens**
- [ ] Load the right institution first; no demo leftovers
- [ ] Each role sees only what it can use; plain words; works on a phone and with a keyboard

**Outside the code**
- [ ] First real Docker build and deploy on Render, with the site still closed to the public
- [ ] Move the Google client secret and the GitHub recovery codes out of Downloads (Jeel)
- [ ] Privacy statements in the proposal match what the app does

## After launch

- [ ] Custom roles do not yet change what a person can open: finish them or remove them
- [ ] Connect real key services (AWS, Azure, Google), or keep them hidden
- [ ] Page security policy without inline scripts
- [ ] Local AI model on a rented GPU, one day, before buying hardware
- [ ] On-campus version tested on one ordinary computer

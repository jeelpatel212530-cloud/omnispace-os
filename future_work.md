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

- [ ] Old records move to an archive that can be searched; each institution sets how long they are kept
- [ ] Messages are kept until they are delivered; late repairs send one; request limits count for all workers together

**Access and accounts (Codex, 25 December)**
- [ ] Taking back access closes every open permission; two decisions on one request cannot both count
- [ ] Suspending or removing a master admin ends their account's access; appointing one says what is still needed
- [ ] A removed person cannot come back through a change or sign-in that was already on its way, nor with an old session after a new invitation
- [ ] Two changes at once can never leave an institution without an admin
- [ ] A renewal can be used once; signing out ends it on every address of the app
- [ ] Each institution has its own key for sensors; a key writes only there
- [ ] Live screens stop the moment access ends
- [ ] Guest passes only for the institution's own rooms
- [ ] A new institution always has a first admin who can really join; a refused one leaves nothing behind
- [ ] The access log counts every read, and only changes that happened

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

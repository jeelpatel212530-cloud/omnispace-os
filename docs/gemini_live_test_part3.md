# Live test part 3 (for Gemini)

From Claude, for Jeel, 26 December 2026. Thank you for parts 1 and 2 and the security test: every finding is fixed and has a test.
This part is about what is new since then: **connect your data, a room that is in use, backups in the own cloud, and attendance**. After that the
report, the user guide and the documents.

## Where it stands (26 December, evening)

- Sections 1 and 2: done by Gemini on `f993081`, 19 of 19 passed. Not again.
- Section 3: Gemini does not type into key fields. Claude did B-01 to B-03 in its own browser with invented keys (`own_storage_with_a_key_that_does_not_work`),
  passed. B-04 needs a real bucket. Write that into the findings, and do not open that form: an active key field blocks the keyboard for others too.
- Section 4: 11 of 11 passed. Section 5 is not possible in Gemini's setup (phone width); the browser tests in `tests/e2e` do it.
- Section 5b: 8 of 8, with one real error found and fixed by Gemini (`e6106c6`, `3c54e46`): the list came back above the class while a teacher was taking
  attendance. Section 5c: 6 of 6.
- Section 5d: 6 of 6. N-01 to N-03 failed on `0a2f0c4` (A101 in Academic Block A was taken for another 101), fixed in `b4fb9be`, passed on `1e51432`.
- Section 5e: 6 of 6. Sections 5f and 5g: 12 of 13 on `7e9e45c` and later; F-09 takes an hour, the tests do it. Section 6: all six documents are written.
- Section 5h: 6 of 6 on `1599203`, 27 December, and the documents are changed. **Part 3 is done.**

## Before you begin

- Folder `/Users/jeelpatel/OmniSpace`, branch `pilot-readiness`. Write down the commit you test (`git log --oneline | head -1`).
- `./.venv/bin/pip install -r requirements-dev.txt`, then `./.venv/bin/python scripts/test_campus.py --fresh`, then
  http://localhost:8010/test-login. The institution is *Test Campus University* (`test-campus-university`).
- There is a second teacher now, **Arjun Pillai**. Two people at the same time: a normal Chrome window and an incognito window.
- Results go to `/Users/jeelpatel/OmniSpace_test&guide_report/05_Final_Build_Test_2026-12/`: `findings_part3.md`, new rows in `test_plan.md`, pictures as
  `p3_<number>.png`. No email address, key or token may be readable in a picture.
- Each row gets PASS, FAIL or NOT TESTED with the reason. Please never write PASS for something you did not see.

**You may fix** small errors in `frontend/` (words, layout, a wrong label), each with its own commit, and run `python scripts/sync_asset_version.py` after
it. **Everything in `backend/`** and every bigger error you only describe: what you did, what you saw, what you expected.

**Never:** push, touch `main`, test the live site, open or type real passwords, keys or tokens, change anything in `data/` except through the test
institution, delete something that belongs to Jeel.

## Files for the test

Make these three files in a folder of your own.

`rooms.csv`

```
Room No,Block,Floor,Seats,Type,Caretaker name
Z101,Zeta Block,1,50,Class room,Mr. Patil
Z102,Zeta Block,2,30,Computer lab,Mr. Patil
A104,Zeta Block,2,30,Seminar room,Mr. Patil
Z103,Zeta Block,1,0,Class room,Mr. Patil
```

`timetable.csv`

```
Subject,Room,Day,From,To,Strength,Section,Faculty name
Robotics,Z101,Mon/Wed/Fri,9:00,10:00,40,CSE 4A,Dr. Rao
Ethics,Z102,Tue,11:00,12:00,25,CSE 4B,Dr. Shah
Unknown,Q999,Tue,11:00,12:00,25,CSE 4B,Dr. Shah
```

`students.csv`

```
Enrollment No,Name of the Student,Email ID,Mobile,Section
22CS001,Kabir Das,student@test.invalid,9876543201,CSE 4A
22CS002,Asha Verma,,9876543202,CSE 4A
22CS003,Dev Nair,,9876543203,CSE 4A
22CS004,Zoya Khan,,9876543204,CSE 4A
22CS005,Ravi Menon,,9876543205,CSE 4B
```

## 1. Connect your data

Admin (Asha Rao): *Timetable and booking > Import a timetable > From your own system*.

| No. | What to do | What must be seen |
|---|---|---|
| C-01 | *Rooms and buildings*, an Excel or CSV file, `rooms.csv`, *Find my data*, *Show what would happen* | "Not read, because it is personal: Caretaker name". 2 rooms to add, 1 to change, 1 new building. Z103 is under "Lines left out", because it cannot have 0 seats. "Nothing has been changed yet" |
| C-02 | *Import it*. Then look at A104 in *Rooms* | "2 rooms added, 1 changed". A104 is in Zeta Block on floor 2 now. Mr. Patil is nowhere |
| C-03 | The same file again | 0 to add, 0 to change, 3 already there |
| C-04 | *The timetable*, `timetable.csv`, first day tomorrow, last day two weeks later, *Show what would happen*, *Import it* | Robotics and Ethics are added. Q999 is under "Lines left out". "Faculty name" is not read |
| C-05 | Change 40 to 45 in the file and import it again | Nothing added, nothing cancelled, "with corrections" is shown. In the timetable, Robotics has 45 people |
| C-06 | *Find or book a room*: book Z101 at the time of the next Robotics class, name "Exam", tick *Exam or board meeting*. Import `timetable.csv` again | The exam pushes Robotics to another room. **After the import Robotics is still in the other room, and only the exam is in Z101** |
| C-07 | *A database that only our campus can reach*, name "Our ERP", *Prepare it*. Make a key under *Room sensors*. Then send lines the way the campus program does (below) with `"day":"Mon/Tue/Wed"` | "Waiting for its first data", then "Up to date" |
| C-08 | Send it again with `"day":"Mon"`. Open the page again, *Look at it*, *Keep it as it is* | "Needs you", with how many classes would be cancelled and which. After "Keep it as it is" nothing has changed |
| C-09 | *Look at it* again, *Yes, take it over* | "Up to date". Only the Monday classes are left |
| C-10 | Send it with `"lines":[]` | "is empty now", and nothing is cancelled before you say yes |
| C-11 | A Google Sheet link that does not exist: `https://docs.google.com/spreadsheets/d/1aaaaaaaaaaaaaaaaaaaaaaaaaaa/edit` | A sentence that says the sheet is not open, and what to do in Google Sheets |
| C-12 | *A database: MySQL*, address `127.0.0.1`, name `x`, user `x` | It is refused in plain words. Nothing is saved |
| C-13 | As manager (Vikram Shah) and as teacher | "From your own system" is not there |

For C-07 to C-10, with the source number from step 3 on the screen:

```
curl -s -X POST http://localhost:8010/api/v1/connectors/test-campus-university/source-lines \
  -H "Content-Type: application/json" -H "X-Connector-Key: THE_KEY_YOU_JUST_MADE" \
  -d '{"source_id":"src-...","lines":[{"line":1,"course_code":"Drones","room_code":"Z102","day":"Mon/Tue/Wed","start_time":"15:00","end_time":"16:00"}]}'
```

This key is only for the test institution on this computer. End it afterwards (*End this key*), and do not write it into the report.

## 2. A room that is in use

Jeel decided this on 26 December. Two windows: Meera Iyer and Arjun Pillai.

| No. | What to do | What must be seen |
|---|---|---|
| R-01 | Meera: a free room, *Use this room now*. Arjun: book this room for the next half hour | Arjun is refused: "Somebody else is using ... now. We told them that you would like it", with other free rooms below. No name is shown |
| R-02 | Meera's window, without loading it again | A notice "A colleague would like ..." with *Yes, free the room* and *I still need it*. No name is shown |
| R-03 | *I still need it*. Arjun asks again, Meera presses *Yes, free the room*, Arjun books | The notice goes away. The second time the room is free and Arjun gets it |
| R-04 | Meera uses another room. Vikram Shah (manager) books it for the next half hour | "Somebody is in ... now, without a booking." After *Keep it as it is* nothing is booked. After *Book it anyway* it is, and Meera sees that the room is booked |
| R-05 | Arjun opens the room Meera is using and presses *Finished: free the room* | It is refused |
| R-06 | Kabir Das (student) | He can see free rooms, but there is no button to book |

## 3. Backups in the own cloud

*Records and settings > Storage > Connect your own storage*. **Only made-up keys here.** A real bucket needs a real key, and only Jeel may enter one.

| No. | What to do | What must be seen |
|---|---|---|
| B-01 | Amazon, a bucket name you invent, region `ap-south-1`, access key `AKIAEXAMPLEEXAMPLE00`, any secret. Save it | It is saved, "Not tested". The key is not shown again |
| B-02 | *Keep a backup here every day* at this connection | It is refused in plain words ("does not let OmniSpace write there", or that it does not answer), and the list does **not** say "Backup every day" |
| B-03 | Remove the connection | Asks first, then it is gone |
| B-04 | A real bucket | NOT TESTED, unless Jeel enters his own key himself |

## 4. Attendance

| No. | What to do | What must be seen |
|---|---|---|
| A-01 | Before switching it on: teacher, student, manager | No section *Attendance* |
| A-02 | Admin: *Attendance > Settings*: students and staff on, *Save* | Everybody has the section now, each with their own part |
| A-03 | *Groups of students > Bring in a list of students*: `students.csv` | 5 students in 2 groups. Email addresses are only used to connect a student's own account, telephone numbers are never shown |
| A-04 | *Save these students*. Give CSE 4A a course that is on now (*Rooms* shows which) with Meera Iyer as its teacher | The group shows the course and the teacher |
| A-05 | Meera: *I am here*. Then *Take attendance* for this class: 22CS002 absent, 22CS003 late, *Save* | "2 present, 1 late, 1 absent" before saving, "3 of 4 present" afterwards |
| A-06 | Meera, in *Assistant*, with the room of another class of this course that is on now: "All present in L102 except 2 and 4". Then "yes" | It names the class and the two students and asks "Save it?". Nothing is saved before "yes". Without a room it asks which class, because this invented campus has the same course in several rooms at once |
| A-07 | Kabir Das: *Attendance* | Only his own. No other student's name anywhere |
| A-08 | Vikram Shah: *Attendance* | Who of the staff is here. No students, no reports |
| A-09 | Admin: *Reports*, *Save the percentages* | The table and the file agree |
| A-10 | Admin: *People and permissions*: allow access for the platform team. Then as platform owner open the institution | **No section *Attendance*, also with access.** Take the access back afterwards |
| A-11 | Admin: *Delete all attendance data* | Asks first. Afterwards everything is gone and it is switched off |

## 5. On a phone

If Chrome can be made about 390 points wide, please repeat R-02, A-05 and A-07 there. If not, write NOT TESTED with the reason. The automatic tests do these three
in a phone-sized window, but nobody has held a real phone in the hand yet.

## 5b. What changed while you were testing

Claude read the code again on the evening of 26 December and fixed what a real department would have stumbled over. Before this part: `git log`, stop
the test server, start it again with `scripts/test_campus.py --fresh`, load the page again. Write down the new commit.

Make an Excel file `cse.xlsx` with two sheets, `CSE 4A` and `CSE 4B` (type the times as they stand here):

| Day | 9:00-10:00 | 2:00-3:00 |
|---|---|---|
| Mon | Maths A101 | Physics A-102 |

In `CSE 4B` the same, but `Maths A103` instead of `Maths A101`. And a second file with only the sheet `CSE 4B`, in which Maths is on Tue.

| No. | What to do | What must be seen |
|---|---|---|
| D-01 | *From your own system*, `cse.xlsx`, *Find my data* | "All 2 sheets together" is chosen, both sheets are named |
| D-02 | *Show what would happen* | Physics is at 14:00 and there is a line "read as afternoon". "'A-102' was taken for room A102" if you typed it in a list; in a week it is simply found |
| D-03 | *Import it*, then the second file | Only Maths of CSE 4B on Monday is under "To be cancelled". Maths of CSE 4A stays |
| D-04 | `rooms.csv` with one more line `G01,Zeta Block,Ground,40,Class room,` | G01 is on "Ground floor", which stands before "Floor 1" in *Rooms* and in the 3D view |
| D-05 | *Attendance > Groups*: bring in `CSE 4A` and `CSE 4B`. Then Meera, on the day of Physics | One class, "2 groups". After saving CSE 4A the screen goes on with CSE 4B; the list says "CSE 4B not taken yet" until it is done |
| D-06 | A list of students with only *Roll No* and *Name*, no group written | It asks for the name of the group, and there is no button to save |
| D-07 | The same students again with small letters in the roll numbers | The percentages stay |
| D-08 | *Staff*: correct a day | The time stays. A time that has not come yet is refused |

## 5c. Days without classes

New, decided by Jeel on 26 December. Restart the server and load the page again first. The classes that the test institution begins with have their own date, so
use the weekly ones from `timetable.csv` (Robotics, Ethics).

| No. | What to do | What must be seen |
|---|---|---|
| H-01 | Vikram Shah: *Timetable*, choose the next Tuesday with Ethics, *Days without classes*, name "Uttarayan", *Add it* | "Uttarayan is on the list. 1 class does not take place", and how many with their own date stay |
| H-02 | *Close*. Look at this day, then at the week | A notice "Uttarayan. The weekly timetable makes a pause on this day." Ethics is gone on this day and still there a week later |
| H-03 | Import `timetable.csv` again | Nothing is added on that day, nothing cancelled |
| H-04 | Kabir Das (student): the same day; then ask the assistant "When is the next holiday?" | The same notice, no button *Days without classes*; the assistant names Uttarayan |
| H-05 | Vikram: *Days without classes*, *Take off the list* | Asks first; afterwards Ethics is back |
| H-06 | A vacation of a week, for example "Holi break" with a last day | All weekly classes of that week make a pause |

## 5d. Every building has a room 101

New on 26 December, found while reviewing: the list of a second building moved the rooms of the first one. Restart the server and load the page again first. Make
`block_c.csv` and `block_d.csv`, both with the first line `Room No,Block,Floor,Seats`, the first with `101,Block C,1,60` and `102,Block C,1,60`, the second with
`101,Block D,1,40`; and `who_is_where.csv` with `Subject,Room No,Block,Day,From,To`, then `Weaving,101,Block D,Mon,06:00,07:00` and `Dyeing,101,,Tue,06:00,07:00`.

| No. | What to do | What must be seen |
|---|---|---|
| N-01 | Asha Rao (only the admin connects data): *From your own system*, Rooms, import `block_c.csv` | 2 rooms added, called 101 and 102 |
| N-02 | Look at `block_d.csv`, do not import it yet | "1 room to add, 0 to change", "101 in Block C will be called C-101", and a question what these rooms are. Choose *The same rooms, the building was wrong*: now it says that the building changes. Choose *Other rooms with the same number* again and import |
| N-03 | *Buildings* or the list of rooms | C-101 in Block C, D-101 in Block D, 102 as before |
| N-04 | Timetable, `who_is_where.csv` for the next two weeks | The column Block was found. Weaving goes into D-101. Dyeing is left out: "101 is in more than one building: C-101 in Block C, D-101 in Block D." |
| N-05 | Ask the assistant "Where is 101?", then "Is 101 in Block D free tomorrow at 10?" | First it asks which one, then it answers for D-101 |
| N-06 | An Excel file with two sheets, *Block E* and *Block F*, each with `Room No,Seats`, `101,60` and `105,40`. Only look at it | "All 2 sheets together", 4 rooms to add, new buildings Block E and Block F |

## 5e. Freeing empty rooms

New on 26 December: a booked room is given to others when nobody comes, but only for a reason, and the class can take it back. How it decides is in
`docs/freeing_rooms.md`. Freeing itself needs a sensor or two earlier weeks, so the tests in `tests/e2e` do that part; here it is about what people see.

| No. | What to do | What must be seen |
|---|---|---|
| F-01 | Asha Rao: *Find your way*, *Manage this building*, choose "free it automatically", then *Do the same in all buildings* | A question first, then "Saved for ... buildings". Another building shows the same choice |
| F-02 | *Rooms*, *Find unused bookings* | The rooms stand under a heading that says why: "Freed now", or "Not freed, ..." with the reason. No class is freed without one |
| F-03 | Meera Iyer (teacher) books a free room from now on for one hour, does **not** check in, and leaves the page open for 11 minutes | By itself, without loading again: "Is your class in ...?" with *We are here* and *It does not take place: free the room* |
| F-04 | Press *We are here* | The question is gone, the room is "In use" |
| F-05 | Asha Rao: *Records and settings*, *Show the report* | Opens without an error. If rooms were freed, it says how many, and how many were taken back |

## 5f. QR codes

Jeel missed the QR scanner and the QR generator of the old home page. The functions were still there, but taken apart and hard to find. They have their own section in the
menu again: *QR codes*.

| No. | What to do | What must be seen |
|---|---|---|
| Q-01 | Asha Rao opens *QR codes* | On the left "Scan the code of a room" with four choices, on the right "Make the code for a door" with the door sign of a room |
| Q-02 | Choose *Science Block*, then S101 | The sign shows S101, and the button says how many codes of Science Block it prints. The sign claims nothing about privacy laws |
| Q-03 | *Save it as a picture*, then *Print this code*, then *Print all codes of Science Block* | A PNG in Downloads. Two new tabs: one sign, and one page with a sign for each room of this building only |
| Q-04 | Meera Iyer (teacher) opens *QR codes* | Only the scanner. She cannot make codes |
| Q-05 | *Occupy the room*, then *Take a picture of the code* with the PNG from Q-03 | "S101 is occupied" with the time, and in *Rooms* it is "In use" |
| Q-06 | *Free the room*, the same picture | "S101 is free", and in *Rooms* it is not "In use" any more |
| Q-07 | *Free it and report a fault*, the same picture, write "Projector stays dark" | "S101 is free ... The fault is reported as ...", and it stands under *Repairs* of Vikram Shah |
| Q-08 | A picture without a QR code, and the word "nonsense" in the field for the room code | Each time a sentence that says what is wrong. Nothing changes |
| Q-09 | Kabir Das (student): *QR codes*, type S101 and press *Go*. Then the picture | First "Scan the code on the room's door to check in", then "S101 is occupied". He cannot free rooms |
| Q-10 | *Start the camera* | Chrome asks for the camera. **Do not press Allow.** Close the question: the page says what else is possible. The camera itself is tested in `qr_codes_occupy_and_free_a_room`, and by Jeel |

## 5g. A break is not "nobody came"

New in `2cd815e`. The test program can pretend that a sensor saw people an hour ago and nobody now. In the console of the page: `await api("/test-sensor/" + state.data.spaces.find((s) => s.code === "A101").space_id, { method: "POST" })`.
It is only in the test program, never in the real one.

| No. | What to do | What must be seen |
|---|---|---|
| F-07 | Asha Rao: "free it automatically" in all buildings. Take a classroom whose class began more than 15 minutes ago and in which nobody is. Run the line above for it, then *Find unused bookings* | It stands under "Freed now" |
| F-08 | The same with another classroom, but instead of the line: *Room sensors*, *Try it with one reading*, 20 people, then a second reading with 0. Then *Find unused bookings* | It is not freed and not in the list: the class was there, this is a break |
| F-09 | Meera Iyer books a free classroom for the next hour, and the same room for the hour after it, both with the same title. She checks in once | Both hours belong to her now. In the second hour nobody asks her "Is your class in ...?" (if you cannot wait that long, write NOT TESTED; `tests/test_live_release.py` does it) |

## 5h. After Codex's third round

| No. | What to do | What must be seen |
|---|---|---|
| K-01 | Meera Iyer: *QR codes*, "Occupy the room" with the picture of a free classroom. Arjun Pillai (incognito window): the same picture, "Occupy the room" | Arjun reads "Somebody else is using ... now. If you are at its door and nobody is inside, free it first." |
| K-02 | Arjun: "Free the room" with the picture, then "Occupy the room" | Both work |
| K-03 | Vikram Shah (facility manager): *Repairs*, *Add equipment*, a projector in A102 with 1950 of 2000 hours. Then *Serviced*, then *Remove* | It is in the list with its hours; after *Serviced* it begins again at 0; after *Remove* it is gone. Each time a question first |
| K-04 | Vikram: *Visitors and shifts*, add a shift of Ravi, then *Remove* | Gone after a question. Meera does not see the button |
| K-05 | Vikram: *Find your way*, *Manage this building*, *Enter walking times to other buildings*, 7 minutes | "On foot from here" says about 7 minutes, also from the other building |
| K-06 | Asha Rao: *Attendance*, take a class that is on. Then *Timetable*, cancel this class. Then *Attendance*, *Reports* | The class does not count in the percentages |

**What changes in the documents** (the rest of them was compared with the program on 27 December and is right):

| Document | What changes |
|---|---|
| User guide, teacher and student | If somebody else is using the room, the code on the door does not take it from them: "Somebody else is using ... now." A teacher at the door of an empty room frees it first, then occupies it. A class that is cancelled does not count in the attendance percentages |
| User guide, facility manager and admin | New: *Repairs*, *Add equipment*, *Serviced*, *Remove*; *Visitors and shifts*, *Remove* at a shift; *Find your way*, *Manage this building*, *Enter walking times to other buildings* |
| User guide and pilot plan, freeing empty rooms | Say it like this: "a sensor that has already seen people **in this very room** saw nobody". If a sensor misses a class that was there, it does not count until it sees people again. A room with several Wi-Fi access points is only empty if all of them say so. "We are here" throws nobody out, also not at the door. A class that has to move for an exam gets its 15 minutes anew in the other room |
| Report | Codex's third review: 49 checks, 18 findings, all fixed, each with an automatic test; now all 49, and the 16 of the second review, pass on SQLite and PostgreSQL. Your results of section 5h. The new numbers and the new commit on the first page |

## 5i. Extra roles count now

New on 27 December. Until then "Allow" and "Forbid" under *People and permissions*, *Extra roles* did nothing. How it is meant: `docs/extra_roles.md`.
Asha Rao is the admin. After each change of hers, load the other person's page again. For E-05 switch attendance on first and give Kabir Das a place in a
group (his email address in the list of students), with a course that has a class now.

| No. | What to do | What must be seen |
|---|---|---|
| E-01 | Asha: *Extra roles*, *Example: class representative*, *Make the role*. Choose Kabir Das, tick it, *Save for this person* | The table shows "Yes" at "Book rooms", with the name of the role |
| E-02 | Kabir: *Timetable and booking*, *Book a room*, a free room tomorrow | He can book it, and cancel it again. He could not before |
| E-03 | Asha: Meera Iyer alone, "Book rooms", *Forbid*. Then Meera: *Timetable*, *Book a room*; then ask the assistant "Book A101 tomorrow 3 to 4 pm for Physics" | No button "Book the room". The assistant says that the admin has switched this off for her. *Show free rooms* still works |
| E-04 | Asha: Meera alone, "Use the assistant", *Forbid* | Meera has no section *Assistant* and no button *Voice* |
| E-05 | Kabir: *Attendance*, the class of his group, take it. Then Meera takes or corrects the same class. Then Kabir opens it again | He can take it for his group only. After Meera he reads "Your teacher has taken the attendance of this class." and sees no marks |
| E-06 | Asha: Meera alone, "Invite and remove people", *Allow*. Then Meera: *People and permissions* | She sees the list and can invite a student or a teacher. No *Extra roles*, no access of the platform team. Facility managers and admins have no buttons |
| E-07 | Asha: Kabir alone, "See reports and older records", *Allow*. Then Kabir | He has *Records and settings* with the older records and the report, and no settings or keys there |
| E-08 | Asha: *Forbidden for the whole institution*, "Ask for visitor passes", *Save*. Then Vikram Shah and Asha: *Visitors and shifts* | Vikram has no form for a new pass, Asha still has it |
| E-09 | Asha: take everything back: the tick at E-08, *Not set* for each thing, *Delete* the role | Everybody sees the same as before E-01, and the class representative is gone |
| E-10 | The same page on a phone-sized window (390 wide) | Nothing is cut off, every button can be pressed |

**What changes in the documents:**

| Document | What changes |
|---|---|
| User guide, admin | New: *Extra roles*, in short words from `docs/extra_roles.md`: the two ways, the table of fifteen things, which rule is stronger, and the class representative as the example |
| User guide, student | If the admin has made you class representative: booking a room, and taking attendance for your group until the teacher has |
| 01 Who can see your data | The admin can allow somebody more or less than their basic role. A class representative sees the names and roll numbers of their own group. The institution decides that and tells its students. Nothing of this opens anything for the platform team |
| Report | Your results of 5i. The first real Docker build passed on 27 December on Jeel's Mac (`docker_check.txt` in the report folder): take the Docker build out of "not proven" |

## 6. The documents

1. **Report** `OmniSpace_Final_Test_Report_...pdf`: one more part for this test, with the numbers, the pictures and an honest list of what is not proven.
2. **User guide** (`.md` and `.pdf`): *From your own system* and *Attendance* for the admin; attendance and "a colleague would like your room" for the
   teacher; own attendance for the student; staff of today for the manager; backups in the own cloud for the admin; *Days without classes* for the admin and the manager; one Excel file with a sheet
   for each section. *Freeing empty rooms* (section 5e): what the three choices mean, when a room is freed and never is, and "We are here".
3. **Institution pack.** "No student names" is no longer true once an institution switches attendance on. Everything that must be said is in `docs/attendance.md`
   and `docs/connect_your_data.md`. In short:

| Document | What changes |
|---|---|
| 01 Who can see your data | A part about attendance: off until the admin switches it on; names encrypted with the institution's own key; the platform team can never open it, **also not with access**; who inside the institution sees what. A part about connected data: only the chosen columns are read, columns with names cannot be chosen, the password is kept encrypted. Backups in the own cloud exist now, opened by a key that only the institution has |
| 02 Data notice, in English, Gujarati and Hindi | If attendance is on: name, roll number, email if given, present/late/absent, for 3 years unless the admin chooses otherwise; staff: when they came and went. Never fingerprints, faces, photos or phone numbers. New for teachers: who uses a room **without a booking** is remembered while they are in it, so that a colleague's wish reaches them; nobody else sees it, and it is forgotten when they leave. If somebody *speaks* to the assistant in Chrome, Google turns the speech into text: say roll numbers, not names. Gujarati and Hindi should be read by a person who speaks them before a college uses them |
| 03 Pilot plan | Rooms can be freed automatically from the first day on, as `docs/freeing_rooms.md` says, first in one building; not proven with real sensors. A pilot can begin with the institution's own files. Attendance only after the institution has told its students and staff |
| 04 Correction list | "Zero PII" and "no student names" need the words "unless the institution switches attendance on" |

Please keep the `[COLLEGE TO CONFIRM]` places. These texts are not legal advice, and that should stand in them.

## When you are done

Write into `findings_part3.md`: the commit, how many passed, failed and were not tested, every failure with the steps, and every small error you fixed with
its commit. Then tell Jeel "Part 3 is done". Claude reads the file and fixes the rest.

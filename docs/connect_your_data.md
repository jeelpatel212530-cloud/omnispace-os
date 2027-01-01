# Connect your own data (bring your own cloud)

Agreed with Jeel on 26 December 2026. Why: a college already has its rooms and its timetable somewhere. Nobody should
type them in again, and the college keeps control of its data.

## What it does

1. **Connect your data.** From an Excel or CSV file, a Google Sheet or web link, or a database (PostgreSQL, MySQL or
   MariaDB, SQL Server). OmniSpace finds the tables, suggests which column is what, shows what would happen, and only
   then imports. A connected source is read again by itself.
2. **Backups in your own cloud.** An encrypted copy every day in the institution's own storage (Amazon S3, S3-compatible,
   Google Cloud through its S3 address, Azure), opened by a key that only the institution holds.
3. **Everything in your own cloud.** The institution runs its own copy of OmniSpace (`DEPLOY_MODE=byoc`) on its own
   database. Not chosen: splitting our one database over the clouds of many institutions. That is harder to keep safe,
   and one slow database would slow down everybody.

## Rules

- **Only reads.** Every connection is read-only, and the only statements are "list the tables" and "read these columns".
  Nobody can type SQL.
- **Only the chosen columns** are read. Columns with names, email addresses or phone numbers cannot be chosen. The one exception is the
  teacher of a class in a timetable: you choose that column yourself, or *Do not read it*. Everybody who can open your timetable sees the
  names, but visitors from another branch and the screens at the doors do not.
- The password is encrypted with the institution's own key and never shown again. Only the institution's admin can
  connect, change or stop a source; the platform team never.
- The connection to a database is encrypted. On a shared server only addresses on the open internet are allowed
  (`backend/outbound.py`).
- **A source that is suddenly nearly empty changes nothing.** If reading it would cancel more than a third of its coming
  classes, whatever the size of the timetable, OmniSpace stops and asks the admin. A "yes" applies exactly what was shown,
  also when the source has changed since; what came in later gets its own question. This is the same for the campus program
  and for a timetable that is empty now.
- **A list with dates that begins tomorrow, or is empty, says nothing about today.** Many systems only give out what is still to come. So today's classes stay.
- Rooms are added and updated, never deleted: name, building, floor, seats and kind of room, and only what the list says. A
  line that cannot be right is left out and named. A lab or server room does not lose its protection by an import.
- If the list says only "lab", the name of the room decides: *Computer Lab 1* is a computer lab, *Chemistry Lab* one with chemicals. If the name doesn't say it either, the lab is protected and not offered as a free room, and the import says so.
- An import is saved completely or not at all.
- Classes that people cancelled or released stay that way, and a class that had to leave its room for an exam stays where it
  was moved to, until the timetable itself says something else.
- **A database that is only reachable inside the campus:** the admin downloads a small program that runs there. It reads
  the database, keeps the password there, and sends only the finished lines.

## Shapes of timetables it understands

One line per class: a day of the week (name, short form or number) or a date; start and end, or one column "09:00-10:00",
or a period number with the institution's own period times. A column can point to another table (`room_id` → `rooms.code`).
Or a weekly grid as people draw it in Excel: days on one side, times on the other, "DBMS LH-204" in the cells. Two batches in one cell ("B1 DBMS LAB 1 / B2 OS LAB 2") are two classes at the same time.

**One sheet or file for each section.** Sheets of the same kind (one for each section, room or day) are read together. A file is about
the sections that are named in it, by a column, by the sheet or by the name of the file. So the list of 4B never cancels a class
of 4A, and a lecture that stands in both lists is one class with both groups. What would be cancelled is named in the preview.
A list that names no section says all there is about its courses.

**Times.** "2:00" is two in the afternoon when nothing in the table is written like 14:00, also when Excel made 02:00 of it, and
"5:30 to 7:00" is an evening. The preview says so. "06:00" alone stays a morning. The same is true for *From a spreadsheet*.

**Rooms.** "A-101", "a 101" and "Room A101" are the room A101, if there is only one that it can be. The preview says it. Between two
numbers the mark counts: 1-11 is not 11-1.

**The same number in several buildings.** Many campuses begin with 101 in every building. Then the building stands in front of all of them (C-101,
D-101) and the number on the door is kept (`number`). This happens by itself with a list of rooms and with a building plan; a room that is known
as 101 gets its new code then, and everything about it stays. A timetable, a calendar, a machine at the door or the assistant can say C-101, "Block C
101", "101 (Block C)", or 101 with the building in its own column. If nobody says the building, nothing is guessed: it is named, except that a class that
already came from this source at this day and time stays in its room. Another meeting of the same course can be in another building, so it is named too.
If a list has both 101 in Block C and a room that is really called C-101, the first one becomes BLOCK C-101. When a list has a known number in another building, it is another room, or the building was wrong
before: the preview says which of the two it takes and lets the admin choose. A101 in Block A is no other 101: its letter is on the door. "C Block" and "C" are the building "Block C".

**A list of rooms for each building.** If the list has no column for the building, the admin says it once for the whole list; a sheet or a file that
is called "Block C" is suggested. Several sheets of the same kind are read together, and each is the building (or the floor) it is called after.

**Holidays.** The admin or the facility manager enters them under *Year calendar*, or under *Timetable > Days without classes* (`backend/days_off.py`, [year_and_animations.md](year_and_animations.md)). Weekly classes make
a pause on them: rooms are free, attendance is not expected, a timetable that is read later knows the day, and everything comes back when the
day is taken off the list. What was planned for that very day stays: a booking, an exam, a line with a date, a single event of a calendar.
Whoever says last when a class takes place decides: a weekly timetable that replaces a list with dates makes the pause again.

**Floors.** "Ground", "G", "GF" and 0 are the ground floor; "1", "1st", "First floor" and "I" are floor 1 above it. What is not clear
(a basement, two floors at once) is named, and the room stays where it is or goes to floor 1.

## Where it is

`backend/source_reader.py` reads (it stands alone, because the campus program uses it too), `backend/sources.py` keeps
the connections and imports, `backend/routers/sources.py` the addresses, `frontend/sources.js` the screen.
The timetable is imported by `backend/engines.py`, a list of rooms by `backend/room_import.py`. Which room is meant: `backend/room_names.py`.

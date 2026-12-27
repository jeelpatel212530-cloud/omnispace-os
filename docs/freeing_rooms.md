# Freeing rooms that stay empty

A room is booked, and nobody comes. OmniSpace can give it to others. For each building the admin or the facility manager
chooses under *Find your way*, *Manage this building* what happens then:

| Choice | What happens |
|---|---|
| only record it | Nothing on the screens changes. It is counted for the report |
| mark it as empty for staff to check | The room shows "looks empty". Nobody loses it |
| free it automatically | What follows on this page |

"Do the same in all buildings" sets it everywhere, also for buildings that are added later.

## When a room is freed

That nobody checked in proves little: teachers forget it. So a room is only freed for one of two reasons:

1. **A sensor in this room saw nobody**, at least five minutes after the class began and in the last 15 minutes. A sensor somewhere else in the building
   does not count, and neither does one that has never seen people in this room itself: a broken sensor always says "nobody". If a class was there although the
   sensor saw nobody, the sensor does not count until it sees people again. What counts is when a sensor measured, not when its reading arrived.
   An access point that sends no number says nothing. A room with several access points is only empty if all of them say so.
2. **This class always checks in, and today it did not.** The last two classes of the same course and group both had a check-in.
   Taking attendance counts as a check-in. For a booking by hand: the last two of the same person under the same name.

In every other case the room stays booked, and staff see that it looks empty and why it was not freed.
A class that has checked in keeps its room, whatever a sensor says later. So does a class that a sensor has seen (people in the room more than five minutes
after it began): a break, or an early end, is not "nobody came".
Whoever scans the door in the last 15 minutes before the next class is checked in for that one; the class that is still on keeps its room too, because
somebody is there. One check-in is enough for several hours: if the same class goes on in the same room after a break of at most 15 minutes, nobody has to check in again, and nobody
is asked. The same goes for groups that share a lecture. "Finished: free the room" ends it for the next hours too: then they are ordinary classes that have not checked in.
So on the first day only rooms with a working sensor are freed. Rooms without one begin class by class, after somebody has checked in twice in a row.

**Never freed:** exams, tests, quizzes, vivas, board meetings, and everything with a priority of 80 or more. Also not wet labs, server rooms and all other protected
rooms: they are not for whoever looks for a free room.

A class that has to leave for an exam gets its time anew in the other room: the 5, 10 and 15 minutes begin when it moves.

## What happens, minute by minute

| After the beginning | What happens |
|---|---|
| 10 minutes | The teacher is asked: "Is your class in A101?", in OmniSpace, and by email if the institution has a mail server. The email goes to this teacher alone |
| 15 minutes | The room is freed if there is a reason. The teacher always has at least five minutes to answer |
| until the planned end | "We are here" gives the room back, with one press |

- Who the teacher is, OmniSpace knows from the attendance groups or from the booking. Without a known teacher nobody is asked; the tablet at the door shows from when on the room is free.
- "We are here" works in the message, in the room's details, with the door code and on the tablet at the door. Taking attendance does the same.
- If somebody else has the room by then, nobody is thrown out, also not at the door: the teacher sees who has it and which rooms are free now. The same
  goes for a room that was closed for repair meanwhile.
- A press on the tablet that arrives late (no connection) counts for the class that was on when somebody pressed, never for the next one and never for one that has not begun yet.
- A room that was freed without a sensor says "Please look inside before you use the room".

## Is it right often enough?

*Records and settings*, "Show the report", tells how many rooms were freed in the last month, and how often the class was there after all and took its room back.
If that happens more than now and then, go back to "mark it as empty" and look at the sensor or at who checks in.

## Not proven yet

It is tested with made-up sensor readings and classes, not with real sensors or a real week of teaching. Begin with one building and look at the report every day.

Code: `backend/live_release.py`. Tests: `tests/test_live_release.py`, and `empty_rooms_are_freed_and_given_back` in `tests/e2e/test_daily_jobs.py`.

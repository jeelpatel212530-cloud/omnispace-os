# Rooms for many classes at once

Under **Rooms for classes** the admin and the facility manager give rooms to a whole list of classes in one step.

## The way of a plan

1. **Bring the classes in.** Write them, bring in a list (Excel or CSV: course, groups, students, day or date, start time, end time, equipment, building, department), or press *Take classes from the timetable*. When a room closes or is too small, *Find other rooms for them* takes just the classes that have the problem.
2. **Work it out.** Every class gets one room for all its days.
3. **Look at it.** Each room comes with its reasons. *Change room* shows every room, and what is against it. A room chosen by hand stays; other classes move only if they must.
4. **Approve.** The facility manager asks for approval, the admin approves or sends it back with a remark. The admin can let somebody else approve, with the right *Approve plans* (see [extra_roles.md](extra_roles.md)). Only now anything is in the timetable. Just before that everything is checked once more; if something has changed, nothing is written and the message says what.
5. **Take it back**, if need be. New bookings leave the timetable, also those that somebody has moved to another room since. Classes that were moved go back to their old room if it is open and free.

## What always holds

Enough seats, the equipment, step-free where it is asked for, marked for exams where it is asked for, the room is open, nobody else is in it. Labs, stores and technical rooms are only given to a class that asks for that kind of room. What a room has is entered under *Find your way*, *Manage this building*, *Change*. A room nobody has marked as step-free does not count as step-free.

If there is no such room, the class gets none, and the plan cannot be approved. It says how many rooms fall out for which reason, which classes want the same rooms at the same time, what would help, and at which other hours a room is free.

A class over midnight belongs to the day it begins.

## What is weighed

Few empty seats, short ways between two classes of a group, rooms of the own department, the building that was asked for, staying in the room a class has. Each from 0 to 10. If nobody has entered how long the way between two buildings is, 5 minutes are counted, and the plan says so.

## Limits

600 classes, 200 days and 20,000 single dates in one plan. The search takes about 20 seconds at most. If it ends before it is certain that nothing better exists, the plan says that too. It does not move classes to another time by itself, and it knows nothing about teachers: two classes of one teacher at the same time are not noticed.

The search is constraint programming with Google OR-Tools (CP-SAT), in `backend/allocation.py`: first as many classes as possible, then the best rooms. No AI model is involved, and nothing leaves the server.

If a class has more students in the timetable or in the lists of its groups than when it was planned, the plan cannot be approved until it is worked out again. Then it counts with the new number. A smaller number that somebody wrote on purpose stays as long as the class does not grow.

# Looking ahead: how many rooms will be needed, and what if

Under **Look ahead**, for the admin, facility managers and people with the right *See reports and older records*.

## How many rooms will be needed

- Three numbers: hours that rooms are booked on a day with classes, the most rooms in use at one moment, and how many booked hours the sensors saw
  nobody. The first two for the campus, a building or a type of room; the last one only for the campus and only where sensors are.
- Every finished week is added up once a day and kept. Up to 52 weeks count. Only numbers are kept, nothing about a person.
- Weeks without classes are left out, and hours are counted per day with classes, so that a break or a holiday does not look like less demand.
- The forecast goes 6 weeks ahead. Six simple methods are tried on the past; the simplest guess ("as last week") stays unless another was at least
  5 % closer. The page says which one it is and how far off it was. With fewer than 8 weeks there is none.
- Beside the forecast stands what is in the timetable already.

## Is it any good? (drift)

Each week the forecast for that week is written down with its range and the version of the methods. When the week is over it is compared with what
happened. Ranges are made to hold in 8 of 10 cases. If so few of the last 12 held that this would hardly be chance (less than 5 %), the page says
"Do not trust this forecast at the moment". After a change of the methods the count begins again.

## What if

Takes the classes of one week and counts, moment by moment, how many find a room with enough seats: with more or fewer students, with a building closed
(or rooms, by API), with new rooms. This is counting, not guessing: a test compares it with every possible way of giving rooms out.

**Not looked at:** equipment, ways between buildings, rooms of a department, other hours. So it finds the **least** that is missing. For a real timetable
use *Rooms for classes*. Classes without a number of students fit everywhere, and the page says how many there are.

## Limits

- Tested with made-up weeks (`tests/test_foresight.py`), not with the past of a real institution.
- A new term, a fair, a strike or a changed timetable is in no forecast.
- There is no learning model behind it (no neural network): with 52 numbers, a bigger model would only pretend to know more.
- Nothing happens by itself because of a forecast.

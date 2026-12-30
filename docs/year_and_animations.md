# The year calendar and the animations

Every institution has a calendar of its own for the whole year, and can let a festival, a season or an annual function appear in the app with an animation.
Nothing is shown until somebody who looks after the institution chooses it. To try the drawings without an account: `python scripts/make_festive_tryout.py page.html`.

## The year calendar

*Year calendar* in the menu. Everybody in the institution can read it. The admin, the facility manager and whoever has the extra right *Change the timetable* can change it.

| What | What it does |
|---|---|
| Holiday or vacation | The weekly classes make a pause, as before |
| Weekly days off | For example every Sunday, or the 2nd and 4th Saturday of a month |
| Extra working day | Classes take place although it is a day off |
| Event | Name, one or several days, hours and place, for example the annual function. Classes go on. It does not book a room |
| Festivals and holidays from a list | 31 entries. Choose for each one whether it is a holiday, an event or nothing |

The year can begin in another month, for example in June. The rooms, the timetable, exams, attendance, the forecast and the assistant ask one place whether a day has classes:
`names_on` in `backend/days_off.py`, and `dayOff` in `frontend/app.js`, which says the same. A working day beats a holiday, a holiday beats a weekly day off.
An exam plan has its own choice for Sundays, and that choice decides there.

**Dates that move.** Diwali, Eid, Easter and others are on the list with checked dates for 2027 and 2028 only, each with the page it was read from
(`backend/festive_days.py`). A date that follows the moon says that it can differ by a day. Every date can be changed after it is taken. For later years the list
says that it does not know yet; somebody has to add the dates from the same sources. The Indian dates are those for government offices in Delhi: other states differ.

## The animations

There are 32: 19 festivals, 5 seasons, 8 for own days such as an annual function, sports day or convocation. All are drawn by code in `frontend/festive/`; there are no
pictures or videos of others in them. **Each one does something at a touch:** the goddess of the night goes in light and petals and leaves a pandal with garba, the pot of curd breaks, the
peacock opens its tail, the caps fly. *Our institution* > *Animations* shows what is on, what comes, and the choices:

- **When:** it follows an entry of the calendar and moves with it, or it has days of its own, once or every year.
- **Where:** a strip at the top of the page, dim behind the page, on the tablets at the doors.
- **Over the whole page:** for a few seconds when somebody opens OmniSpace, once a day on each device. The first touch belongs to the drawing, the next one ends it; *Skip* and any key end
  it at once. It comes only if it is there within the first seconds and the person has not begun to do something. *See today's opening again* is in the menu, under *Animations*.
  The admin can leave it off, and try it with *See it* before anybody else does.
- **The nine nortas:** Navratri shows the goddess of each night with her name, Hanukkah one more light each evening. The first night is that of the calendar entry, if that is about as long as
  the feast, otherwise that of the list with checked dates. If a norta lasts two days that year, or two fall on one day, the admin says which.
- **Words and colours:** the institution's own.
- **Your own animation:** up to six small drawings and four pictures of your own, how they move, what is at the edge, colours. It gets the opening too, with your words as the title. No code,
  and nothing that could run as code.

Only who may change how the institution looks can choose animations: the admin, or an own role with that right. A manager without it can fill the calendar, and an entry then has no
animation until the admin gives it one. The platform owner chooses what is on the sign-in page, under *Institutions*.

**Everybody can have it quieter.** The strip has a button to stand still and one to hide it for today. *Animations* in the menu: moving, standing still or switched off, on this device.
Whoever has asked the device for less motion gets a still picture and no opening.

On the sign-in page the drawing fills the space behind the form.

**Where it never is.** In exams and attendance, while an emergency notice is on the screen, and on printed pages. The strip has a place of its own, so it lies over nothing.

## What it needs

- The server sends a short list once when the page is opened. The drawings are loaded only on a day on which something is shown, and then only the one of that day: about 70 to 90 KB where
  the server packs them, as Render and the own server do. The browser keeps them.
- Each device draws by itself, at most 30 pictures a second, and rests after a minute. A device that is too slow gets fewer dots, less light and fewer sparks, and in the end a still
  picture, without being asked. In the opening that still picture changes softly at a touch.
- What was measured stands in [TEST_REPORT.md](TEST_REPORT.md), "Animations".

## For developers

- `backend/year.py` the calendar, `backend/festive.py` the animations and their limits (80 shown, 20 own, 4 pictures of at most 40 KB each), `backend/routers/festive.py` the addresses.
- `frontend/year.js`, `frontend/festive.js` (shows), `frontend/festive_edit.js` (chooses). `festive.js` runs on the door tablet too and needs nothing from other files.
- `frontend/festive_draw.js` has the list of all drawings, the own animations, what flies behind the page, and what runs a drawing. `frontend/festive/` has `engine.js` (light, smoke, noise),
  `kit.js` and `more.js` (people, houses, trees, fireworks, titles), `figures.js` (the goddesses, Ganesha, Krishna and what they need), `run.js` (levels for slow devices, the opening) and one
  file for each drawing.
- A new drawing: a file with `R.scene("key", ...)`, its line in `SCENES` in `festive_draw.js`, its key in `SCENES` in `backend/festive.py`, and if it has a day, in `backend/festive_days.py`.
  It must be a function of time only, leave a dark place for the words, and must not flash: no spot may change its brightness by a tenth more than three times a second. A speed that changes at the
  touch goes through `b.run(t, slow, fast, seconds)`; `t * speed` would make everything tremble while it changes. To see all of them on
  one page: `python scripts/festive_look/build_try.py page.html`.
- The titles are set in Cinzel Decorative (SIL Open Font License, `frontend/festive/letters.LICENSE.txt`).
- What an institution adds is checked again on the server: lists of allowed choices, colours as `#rrggbb`, words that are never read as code, pictures
  only as PNG, JPEG or WebP (told by their first bytes, no SVG) and only small.
- Not there: "this Saturday follows Monday's timetable", copying a whole year into the next, sounds.

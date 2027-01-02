# Plan a building

From a description to a plan on the screen, by hand from there, and then into the campus. Only the admin, and people with the right
"Change buildings and rooms", see this page.

**A plan is a first idea, not an architect's plan.** OmniSpace checks geometry: nothing overlaps, every room can be reached and is big
enough for its seats. It does not check building, fire, structural or accessibility rules, and it does not say that a plan meets them.
Before anybody builds, an architect and the authority have to. The same sentence stands on the page and in every saved file.

## From words to a plan

1. Open **Plan a building** and describe it: "Create a four-floor academic building with eight classrooms on each floor, two
   laboratories, staircases, elevators, accessible entrances, and a total student capacity of 1,500."
2. Fixed rules read the numbers, kinds of rooms, floors, sizes, the plot and what should stand next to what. Only if a piece is not
   understood, the language model of your institution is asked (see [language_models.md](language_models.md)). What the rules read counts;
   what the model adds is checked like a form. Without a model, the page says what it did not understand.
3. The page lists what was decided by itself (for example seats, stairs) and what does not add up (for example 1,500 students in rooms
   for 400, or step-free without a lift).

You can also begin with a building that is in OmniSpace (its rooms keep their codes; where they really are is not known, so move them) or
with a saved plan, or with a drawing or a photo of a floor plan: [plans_from_drawings.md](plans_from_drawings.md).

## Changing it

| What | How |
| --- | --- |
| Choose a room | Press it, or Tab and Enter |
| Move it | Drag it, or the arrow keys (half a metre) |
| Move a wall | Drag a yellow dot, or Shift and the arrow keys. "A wall that is moved belongs to both rooms" makes the neighbour give way |
| Exact numbers, code, kind, seats, department, door | The form below the plan |
| Stairs, lifts, washrooms | They stand at the same place on every floor, so a change counts for all of them |
| Floors | Number of floors; new ones are copies of the highest |
| Undo, redo, an older version | The buttons, or Versions. The last 60 are kept |
| Everything anew | "Change the list of rooms and draw it again" |

If two people change the same plan, the second one is told and sees the new state first.

## Checks

*Correct this* (cannot be published): rooms overlap, no door or no way to a door, too small for the seats, a code twice, stairs or lift not at
the same place on every floor, a floor without stairs, no entrance, no lift although one is wanted, outside of the plot.
*Worth a look*: long ways to the next stairs, long and narrow rooms, fewer seats than asked for.
A building that stands already, read from its drawing, is not judged like a new one: only overlaps and codes that are missing or there twice stop it. A room without a door is only *worth a look* then, and the
way to it says that the plan shows no door there. A size that was guessed has to be confirmed before anything is published.

## Into the campus

**Publish** adds the building, its floors and rooms with their real size. Publishing again updates them. No room is ever deleted: rooms that
are not in the plan any more are named, and you delete them yourself. A new room is not marked as step-free: do that when somebody has been there.

Saved files: SVG (one floor, a picture), DXF (all floors side by side, for drawing programs), JSON (the whole plan, can be brought in again).

## Seen by everybody

Whoever belongs to the institution sees what was published, under **Find your way**: flat, in 3D, and with the way from an entrance or a door to a room, without steps too
(`backend/way_inside.py`, `frontend/way.js`). A draft is seen only here. Outside, *Where am I?* shows how far the buildings are and in which direction, with the position of the phone,
which is not sent to OmniSpace, and opens Google Maps for the way there. The map position of a building is entered by the admin, who can also take the position of the device at the entrance.

## Limits

20 floors, 400 rooms, 250 m, 30 plans. Rooms are rectangles beside straight corridors. IFC, DWG and Revit files cannot be read; DXF, PDF, SVG and pictures can.

## The two views in 3D

**The detailed one** comes first where a device can do it: from outside with walls, windows, roof and entrances; one floor at a time, open from above, with floors, doors, stairs and furniture; and *Stand inside*, where
one looks around in a room and walks through its doors. The names of the rooms are written over it, a green dot means free now, and the way to a room is a yellow line on the floor.

| Do | How |
| --- | --- |
| Turn it | Drag, the arrow keys or the buttons |
| Come closer, move it | Two fingers; Ctrl and the wheel; the wheel alone once the building was pressed; the right mouse button moves it |
| Look at a floor, or at the whole building again | The floors above the picture; *From outside* |
| Go in | Press a room, then *Stand inside*. What one can do then: [Walk through a building](#walk-through-a-building-and-use-it) |
| See it over the whole window | *Large*, and Escape or *Close* to go back |

## Walk through a building, and use it

| Do | On a computer | On a phone |
| --- | --- | --- |
| Walk | W A S D or the up and down arrow keys, Shift to walk faster, or press the floor | The round pad, or press the floor |
| Look around | Drag, or the left and right arrow keys | Drag the picture |
| Another floor | Walk up the stairs, or go into the lift and choose | The same |
| Use a thing | Press it, or E or Enter when its name is shown | Press it, or the button with its name |
| Without steering at all | *Go to* walks to any room by the real ways; *What is here* lists everything that can be used in this room | The same |

Walls, shut doors and furniture stop you. Things do what OmniSpace does: a room sign or board shows what is on and opens booking, the way or a fault report, the counter of the canteen its times, the reception the search. These are the ordinary
pages with the ordinary rights: whoever may not book a room cannot book it here either. Lights and doors are only a picture for the person who presses them; nothing is switched in the real building. Whoever has set *less movement* on their device is moved
from place to place without the walk, and sound is off until somebody switches it on.

## Make a building your own

*Stand inside*, then *Change it*, for the admin and for everybody with the right *Change how buildings look in 3D* ([extra_roles.md](extra_roles.md)). Press a wall, the floor or a thing and choose. Only you see the draft, *Undo* takes a step back,
*Try it* lets you walk through it, and *Save for everybody* puts it into effect. The last five states can be brought back.

| What | Choices |
| --- | --- |
| Things of yours | Logo, pictures, screens (video, pictures in turn, text, what is on in the room), notices, stands with a text, furniture and plants |
| Rooms | Colour of the walls, floor, a name and tags. A room can be emptied and furnished anew |
| The building | Colour and bricks outside, a welcome, how doors open, where people begin, name and tags |
| What happens | *When* somebody steps into the building, comes into or leaves a room, comes near something or uses it, *then*: show a text or picture, play a video or sound, light, doors, the card of a room, a page of OmniSpace, the way to a room, or a web address with a press |

**Nothing of it is a program.** All of it comes from the lists in `backend/interiors.py`, and the server checks every value once more: no HTML, no scripts, no address that is not https. A rule never opens a web address or leads somebody away by itself; it offers a button.

**In your own words.** *Say what you would like*, or tell the assistant "put our logo over the entrance of the Science Block". Simple sentences are read by rules (`backend/interior_words.py`), the others by the model the institution has chosen, if there is one.
The model only names things from the same lists, a program checks each of them, and the result is a draft that a person looks at and saves. Without any model the editor does everything.

**Files.** Pictures (PNG, JPG, WebP, GIF; made smaller and written anew, so nothing hidden comes along), MP4 videos with H.264 up to 6 MB, MP3 and WAV up to 1.5 MB, together 20 MB for an institution and 100 MB for all branches of an organisation (`INTERIOR_VIDEO_MB`, `INTERIOR_FILES_MB`, `INTERIOR_FILES_MB_ALL_BRANCHES`). No SVG here.
OmniSpace keeps uploads in the database. Members of the branch can load them. If the branch welcomes visitors, guests from other branches of the same organisation can view files used in a saved building. They cannot edit the building or open files used only in drafts. See [Branches](branches.md).
**Longer videos stay with you:** give the https address of an MP4 file on your own server. It is asked for only when somebody presses play, and the page says from which address it comes, because that server then sees the visitor's internet address. Pages of video
services (YouTube and others) are not shown inside; a rule can offer them as a link.
**What a free server can carry** (looked up on 29 December 2026): Render's free plan sends 5 GB a month, Neon's free database keeps 1 GB and sends 5 GB a month. A video of 6 MB seen 800 times uses up the 5 GB, and then the free service stops until the next month. So keep videos on the
free server short, or on your own.

**Names and tags** of a building and of rooms are part of the campus: they are changed under *Find your way* and in the forms of rooms, or here with the same right, and found in the search, on the campus map and in the 3D. Rules can use tags ("every room with the tag quiet"). They are kept apart from the
equipment of a room, which booking looks at.

Everything that can be done in 3D is also there without it: rooms, booking, ways and fault reports in the ordinary pages, and the texts and pictures of an institution as a list under *What is here*.

**Every single part.** Whoever may change how buildings look can press any part they see, inside or outside: a wall, a window, a door, a lamp, a desk, a book shelf, a tree, the lawn, the sky. A page opens on which its size, place, material, colour and kind can be set, by hand with sliders that also
have − and +, or as an exact number. What is chosen counts for that one part, for all of its kind in the room, on the floor, on that side of the building, or in the whole building; the smallest wins. So a new colour for all lamps leaves the one lamp alone that has its own. The page says so, and *Make them all the same* changes that one too. In words, "the windows" leaves single ones alone and "all windows" means every one. A part can be taken away and brought back, and be as it was at first again. *Every part* lists them all, so nothing needs the
picture or a mouse. The same in words: "make the desks in 204 dark wood and a little wider". It is a draft until somebody saves it. Rooms, walls, stairs and the size of doors come from the plan and stay as they are there; these pages change only what they look like.
What was chosen is a list, `looks`, of `{what, where, set}` in the JSON of the building. `interior_looks.py` holds the table of what every kind of part can have, with the smallest and largest numbers, and checks each value; the page builds itself from the same table.

## What is real, and how it is drawn

**What is real and what is made up.** Rooms, corridors, doors, stairs, lifts, sizes and the height of a floor are from the plan. The plan knows no windows, no furniture and no materials, so all of these are made up by fixed rules, and
the text under the picture says so: windows in outer walls where the open air is, chairs as many as the plan has seats (or as many as fit), a board beside the door, trees and a lawn around the house. How the steps lie in their shaft is made up too.
Made up as well: the lamps and how bright a room is (a look, not a calculation of lux), fans, air conditioners, posters, what is written on the boards, tanks and solar panels on the roof, beds, benches and bicycles. Real are the signs beside the
doors (number and name from the plan) and the name of the building over its entrances. Nobody should order furniture, plan lamps or count windows from this picture. The glTF file still holds only what is in the plan.

**The simple one** is the view that was there before: coloured boxes on a canvas, without a library, with floors that can be pulled apart. It is there with one tick (*Simple drawing*, remembered on this device), and by itself when a device has no
graphics chip that can do it, when the files do not come, when the chip gives up, or when one picture takes longer than about a fifth of a second even in the fastest setting. The flat plan is SVG as before: every room is an element
that the keyboard and a screen reader reach, and everything that can be done in 3D can be done there.

**What the three best levels add.** In the room where one stands: light from its lamps and windows, darker corners, soft shadows under and between things, sun through the windows, what shines reflects a lit room, and furniture within some metres
is finely made (bent tubes, single books, keys, cups). Outside: windows with a room behind the glass, trees with leaves, beds, clouds, hills. The light is worked out once for a floor and kept in the colours of its walls and things, so it costs
nothing for each picture. The two fastest levels leave all of it out, so a weak device draws what it drew before. On the best level the furniture of an open floor, seen from above, is finely made too, unless there is too much of it.

**How it gets fast enough.** It is drawn only while something moves. Everything is worked out by the device of whoever looks at it; the server only sends the files once.
While somebody moves, the picture has as many points as the device draws in time (`building_sharp.js`): never fewer than about two thirds of those of the screen, and never coarser than the page. Pictures that took long because something was being built do not count, and what was
given up comes back when there is time again. As soon as nobody moves, the picture is drawn once more with all points, and with more than the screen has where the device can, so that edges are smooth. Only when even few points take too long does the building itself become simpler: five steps, `LEVELS` in `building_3d.js`.
The view, the doors and whoever walks start and stop softly (`spring`, `ease`, `glide`), the same with many pictures in a second as with few. Whoever has asked their device for little movement gets none of it.
From outside no furniture is drawn, and of an open floor only that one. Numbers are in [TEST_REPORT.md](TEST_REPORT.md).

**Three.js** (MIT License) is in `frontend/vendor/`, one file with only the parts that are used, 552 kB, 137 kB compressed. It comes from the own server, not from the internet, and is loaded only when somebody opens 3D; there is still no build
step. For a newer version: `scripts/make_three.sh`. Pictures of surfaces (wood, brick, terrazzo, lawn) are calculated in `building_surfaces.js`: a small one at once, and on a good device a finer one, a little at a time while nobody moves, and the furniture is made of simple bodies in `building_furniture.js` and `building_fine.js`; posters, boards and leaves are drawn on a canvas in `building_pictures.js`: no picture, model or texture of anybody else is in it.

Code: `backend/plan_words.py` (reading), `backend/plan_geometry.py` (drawing and checks), `backend/building_plans.py` (versions,
publishing), `frontend/building_plans.js`, `frontend/plan_view.js` (the simple view, and which one is shown), `frontend/building_shapes.js` (walls, windows and steps from a plan),
`building_furniture.js` (what stands where), `building_fine.js` (the same things finely made, what hangs on walls, plants), `building_light.js` (light and soft shadows, only numbers), `building_pictures.js`, `building_surfaces.js`, `building_sharp.js` (how sharp and how smooth), `building_looks.js` (what single parts look like), `building_3d.js` (drawing). Walking and using: `building_walk.js` (where one can walk, ways), `building_live.js` (what can be used, where something of an institution goes), `building_inside.js` (the person), `building_own.js` (draws what an institution has put there),
`building_rules.js` (when and then), `building_play.js` (what lies over the picture), `building_editor.js`, `building_parts.js` (its pages for single parts). On the server: `interiors.py`, `interior_looks.py`, `interior_words.py`, `part_words.py`, `own_files.py`, `own_tags.py`, `routers/interiors.py`.
`scripts/make_3d_tryout.py` makes one file with three invented buildings that opens with a double click, to try the view on a device. Tests: `tests/test_building_plans.py`, `tests/test_building_3d.py`, `tests/test_interiors.py`, `tests/test_interior_words.py`, `tests/e2e/test_detailed_3d.py`.

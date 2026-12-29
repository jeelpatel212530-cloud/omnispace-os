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
| Go in | Press a room, then *Stand inside*. Drag to look around, press on the floor to walk there |
| See it over the whole window | *Large*, and Escape or *Close* to go back |

**What is real and what is made up.** Rooms, corridors, doors, stairs, lifts, sizes and the height of a floor are from the plan. The plan knows no windows, no furniture and no materials, so all of these are made up by fixed rules, and
the text under the picture says so: windows in outer walls where the open air is, chairs as many as the plan has seats (or as many as fit), a board beside the door, trees and a lawn around the house. How the steps lie in their shaft is made up too.
Made up as well: the lamps and how bright a room is (a look, not a calculation of lux), fans, air conditioners, posters, what is written on the boards, tanks and solar panels on the roof, beds, benches and bicycles. Real are the signs beside the
doors (number and name from the plan) and the name of the building over its entrances. Nobody should order furniture, plan lamps or count windows from this picture. The glTF file still holds only what is in the plan.

**The simple one** is the view that was there before: coloured boxes on a canvas, without a library, with floors that can be pulled apart. It is there with one tick (*Simple drawing*, remembered on this device), and by itself when a device has no
graphics chip that can do it, when the files do not come, when the chip gives up, or when one picture takes longer than about a fifth of a second even in the fastest setting. The flat plan is SVG as before: every room is an element
that the keyboard and a screen reader reach, and everything that can be done in 3D can be done there.

**What the two best levels add.** In the room where one stands: light from its lamps and windows, darker corners, soft shadows under and between things, sun through the windows, what shines reflects a lit room, and furniture within some metres
is finely made (bent tubes, single books, keys, cups). Outside: windows with a room behind the glass, trees with leaves, beds, clouds, hills. The light is worked out once for a floor and kept in the colours of its walls and things, so it costs
nothing for each picture. Levels three and four leave all of it out, so a weak device draws what it drew before.

**How it gets fast enough.** It is drawn only while something moves. It begins with fine detail and goes down by itself (sharpness, shadows, simpler furniture) when a picture takes more than 45 ms: four steps, `LEVELS` in `building_3d.js`.
From outside no furniture is drawn, and of an open floor only that one. Numbers are in [TEST_REPORT.md](TEST_REPORT.md).

**Three.js** (MIT License) is in `frontend/vendor/`, one file with only the parts that are used, 552 kB, 137 kB compressed. It comes from the own server, not from the internet, and is loaded only when somebody opens 3D; there is still no build
step. For a newer version: `scripts/make_three.sh`. Pictures of surfaces (wood, brick, terrazzo, lawn) are calculated in `building_3d.js`, and the furniture is made of simple bodies in `building_furniture.js` and `building_fine.js`; posters, boards and leaves are drawn on a canvas in `building_pictures.js`: no picture, model or texture of anybody else is in it.

Code: `backend/plan_words.py` (reading), `backend/plan_geometry.py` (drawing and checks), `backend/building_plans.py` (versions,
publishing), `frontend/building_plans.js`, `frontend/plan_view.js` (the simple view, and which one is shown), `frontend/building_shapes.js` (walls, windows and steps from a plan),
`building_furniture.js` (what stands where), `building_fine.js` (the same things finely made, what hangs on walls, plants), `building_light.js` (light and soft shadows, only numbers), `building_pictures.js`, `building_3d.js` (drawing).
`scripts/make_3d_tryout.py` makes one file with three invented buildings that opens with a double click, to try the view on a device. Tests: `tests/test_building_plans.py`, `tests/test_building_3d.py`, `tests/e2e/test_detailed_3d.py`.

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

## Why it is drawn without a library

The flat plan is SVG: every room is an element that the keyboard and a screen reader reach. The 3D view is drawn on a canvas with a few
lines of code. Three.js and React Three Fiber were looked at: they would add a build step or a large file to a page that works offline
and without any outside script, for boxes that a canvas draws just as well. If real materials or models are wanted one day, Three.js
is the one to add.

Code: `backend/plan_words.py` (reading), `backend/plan_geometry.py` (drawing and checks), `backend/building_plans.py` (versions,
publishing), `frontend/building_plans.js`. Tests: `tests/test_building_plans.py`.

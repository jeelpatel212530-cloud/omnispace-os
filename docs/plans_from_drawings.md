# A building from its drawing

**Plan a building > From a drawing or a photo** makes a building out of its floor plan: a photo, a scan, a PDF, a CAD drawing or an SVG. Only the admin, and people with the right
"Change buildings and rooms", see this page. The result is a plan like every other one there ([building_design.md](building_design.md)): flat and in 3D, to be corrected by hand, and into the campus with **Publish**.

**A program reads the drawing, and it makes mistakes.** So the drawing lies under the plan, everything that was guessed has a dashed edge, and nothing gets into the campus before
somebody has ticked "I have compared this plan with the drawing".

## What can be read

| File | How |
| --- | --- |
| DXF from AutoCAD, Revit, ArchiCAD, LibreCAD ... | Best. Lines, words and the size come from the file. If the file does not say its unit, the doors tell which one it was, and somebody has to confirm the size. Floors beside each other become floors of the building |
| PDF from a drawing program | Every page is a floor, turned or not. Words come from the file, the size from "1:100" on a sheet of its true size |
| SVG | Lines and words come from the file. What the file hides is not read |
| Photo or scan: JPG, PNG, WebP, TIFF, BMP, GIF | The paper is straightened and the shadow taken out. Names and written measures are read on the server itself. What it cannot read well is marked, and a language model that sees pictures (below) can look at it once more |
| A sketch by hand | Closed walls are found like in a drawing, also with small gaps. The size is a guess, so set it. Without them the language model has to say where the rooms are. Doors are not needed |
| DWG, Revit, IFC, SketchUp, HEIC, Word, PowerPoint | Not possible. The page says what to save it as |

At most 10 MB, 80 million pixels, 8 floors in one file, 400 rooms. A file with more floors is refused with a sentence that says so; nothing is left out silently. A name keeps its first 100 characters.

## The steps

1. Choose the file. If you know how long the building is from left to right, say it: most drawings do not.
2. A CAD file is there after some seconds, a photo or a scan of a large plan after up to a minute. If your institution has a language model that sees pictures, it now looks at the names that were hard to read, twelve rooms at a time, while you can already work.
3. **Next room to look at** goes through everything that was guessed. *It is right* or *Save*, or change it: kind, number, name, seats, size. A room can also become a corridor or stairs here.
4. Set the **real length** if the page says that the size was guessed. All rooms and the drawing change with it. Such a plan cannot be published before; if the length is right already, press *Set it*. The doors that were seen in the drawing stay where they are.
5. **Publish**, with the tick.

## How it works

1. `backend/plan_files.py`, a separate program with a limit of time and memory and without any secret of the server, opens the file.
2. Two ways look for the rooms of a picture, and neither is a language model: nobody can write something into a drawing that changes them.
   `backend/plan_sight.py` follows rules: it finds lines, closes doors, and takes what is enclosed. That is exact on tidy drawings and finds crumbs on real plans full of furniture and measures.
   `backend/wall_model.py` asks a small net of our own, which has learned from invented drawings what is a wall, a door, a window, a staircase, furniture, or the border between two rooms without a wall.
   The net decides. The rules count where it is in doubt about most of the sheet, where a sketch has nothing but walls, and on a server that is too small for the net.
   From the net also come the doors that the drawing shows, which rooms are beside each other, and what a room is for when no word says it: a bathroom, a kitchen, a bedroom. Such a guess is marked.
3. Words that the file holds are used as they are. In a picture `backend/word_reading.py` reads them, with three small nets of PaddleOCR that lie in `backend/models` ([where they come from](../backend/models/README.md)). Nothing leaves the server for that.
   A number that stands alone in a room is the room's number if at least two others on the plan are like it (101, 102, 105). Otherwise it could be a measure, and the app suggests a number.
   Names also part rooms that have no wall between them, a kitchen and a living room for example. Rooms without a name that is sure are cut out and shown, numbered, to the language model, if there is one (`backend/plan_reading.py`). It only says what is written in room No. 7;
   where No. 7 is was found in step 2. What it answers is checked like a form: kinds from the list, numbers and names with a limit. An instruction in a drawing is only a strange name.
   If a model of your own answers within a minute, it reads the same rooms once more in another order, and a room that was not the same both times is marked as guessed. Of 385 rooms on good drawings, scans and photos
   373 were the same twice, and 368 of those right; of the other 12, 11 were wrong the first time (30 December 2026). On poor photos this helps less: of 104 that were the same twice, 32 were wrong. Take a better photo there.
4. Rooms become rectangles in metres that share their walls. How large a metre is comes, in this order, from: your length, the drawing program, the sizes written in the rooms, the measures along the walls, the scale on the sheet, the doors (wider ones where there are classrooms or laboratories, narrower ones in a home), and last the usual size of a room.

## The language model

| Where | Setting |
| --- | --- |
| On your own server | `LOCAL_VISION_MODEL`, for example `qwen3-vl:4b-instruct`, at the same address as `LOCAL_LLM_URL` ([local_model.md](local_model.md)) |
| On a computer in the campus | "Name of a model that reads pictures of floor plans" when it is connected ([campus_computers.md](campus_computers.md)) |
| None | Walls, and the words in PDF, DXF and SVG, are read all the same, and in photos and scans the words that are clear. You type the rest |

**The drawing stays in the institution.** If your admin chose Gemini, OpenAI or Claude for the assistant, that service can read the names of one drawing, but only after somebody has ticked it for this one drawing
(or pressed *Send it*). An institution on its own server never has this choice.

## What the server needs

The nets need a server with at least 1 GB of memory, and while a picture is read up to 700 MB of it. On a smaller one, such as the free plan of Render with 512 MB, OmniSpace does not start them: plans are then read by the rules alone,
and the names in photos are typed. No graphics card is needed.
Whenever the net of the walls cannot run, a note beside the plan says so and why: too little memory, its file is missing, or the package onnxruntime is not installed.

## How well it works

"At the right place" means that the found room and the real one overlap by at least half.

**With the net, as it is now (2 January 2027):**

| What was read | Rooms at the right place |
| --- | --- |
| 224 new drawings of eight kinds of college buildings, made for the test (seeds 42004 to 42009 and 42003, each counted once) | 2,586 of 2,590 (99.8 %) on clean pictures, scans and photos, 839 of 843 (99.5 %) on poor photos |
| 400 real plans of homes from Finland, which neither the net nor the people who built it had seen before | 3,117 of 4,046 (77 %) |
| The same 400, with the rules alone | 2,265 of 4,046 (56 %) |

On the real plans 76 % of the found rooms have the right area to within 10 %. Of the doors 75 % are found, and of the doors that are found 78 % are there. Of the windows 65 % are found. Which rooms have a door between them is right for 45 %. 65 of the 400 plans are right in every room.
Found too much are mostly pieces of large rooms, and spaces that the answers do not name. Without any written size, the doors give the size of the building to within 20 % on 85 % of the plans, and to within 10 % on half of them.
Most often missed are a kitchen that is open to the living room, entries, and terraces. So a real plan is a good start and needs somebody who compares it, room by room, and the page asks for that.
The real plans are those of [CubiCasa5K](https://zenodo.org/records/2613548), which has a non-commercial licence. They were only measured with: the net has learned from none of them, and none of them is in this repository.
140 others of the same collection were looked at while the reader was built: to choose its settings, to compare saved points of the training, and to see which kinds of invented drawings were missing. Whoever wants to sell OmniSpace should have that looked at.
Through the whole app the rules report 14,212 spaces on the 400 plans that are no room in the answers, and the net 2,143. Rooms with walls all around are right in 90 %, places that are open to others in 60 %.

**Before the net**, with the rules alone, which still read on a small server. Measured on 29 December 2026 where no other day is named.

**Drawings made for the test** (their rooms are known, 120 modern ones, half of them with windows, and 12 like a surveyor's drawing of an old building; with double, solid and thin walls, with desks, hatching and a sheet frame, clean, scanned and photographed):

| Drawing | Rooms at the right place | Rooms that are not there |
| --- | --- | --- |
| Modern building, 60 without windows | 831 of 880 (94 of 100) | 67 |
| Modern building, 60 with windows | 813 of 880 (92 of 100) | 84 |
| Old building with thick walls, all 12 | 156 of 176 (89 of 100) | 18 |

On 1 January 2027 the reader was asked about 128 new drawings of eight kinds, as poor photos (small, blurred, from the side, with a shadow) and as crooked scans, each counted once (`python -m tests.plan_rooms_exam 33000 8`):

| Rooms found | poor photo | scan |
|---|---|---|
| Thin walls | 111 of 112 | 113 of 115 |
| Double walls | 110 of 114 | 116 of 116 |
| Thick walls | 123 of 123 | 120 of 120 |
| Rows of desks | 111 of 111 | 114 of 121 (94 %) |
| Windows | 108 of 111 | 128 of 128 |
| Coloured plans | 116 of 118 | 124 of 124 |
| Houses without a corridor | 142 of 149 (95 %) | 143 of 149 |
| Old buildings | 112 of 116 | 126 of 130 |
| **Together** | **933 of 954 (98 %)** | **984 of 1,003 (98 %)** |

After that, dark photos, pale plans in a black frame and the looks at clean pictures were corrected. On 256 more new drawings, eight kinds as clean pictures, scans, photos and poor photos (seeds 36000 to 36003 and 37000 to 37003, each counted once), 3,772 of 3,826 rooms were at the right place (98.6 %). 31 of these 32 kinds were above 95 %.
The one below it, old buildings on clean pictures, had 106 of 114 (93 %). Clean pictures are looked at more than once since then: the same ones have 111 of 114, and eight new ones (seeds 38000 to 38007) 129 of 133 (97 %). A clean picture takes about 10 seconds now, before it took 3.

These programs were written by the same hand as the reader, so real plans of a campus are the test that counts.

**Real drawings from Wikimedia Commons, walls alone.** Much worse. Take these as a first sketch and correct it, or draw the building new:

| Drawing | Rooms at the right place |
| --- | --- |
| Measured drawing of a dormitory, clean | 9 of 12, and 10 pieces too many |
| Photo of an old, creased copy of a school | 3 of 10, and 22 pieces too many |
| House as a coloured SVG, two floors on one sheet | 2 of 13 |
| Sketch by hand with open rooms | 5 of 7, and 3 pieces too many |

**Names and kinds**, read by `qwen3-vl:4b-instruct` in the rooms that were at the right place:

| Drawing | Words read right | Kind read right |
| --- | --- | --- |
| Test drawing, clean | 15 of 15 | 14 of 15 |
| The same, scanned | 15 of 15 | 14 of 15 |
| The same, photographed from the side | 15 of 15 | 14 of 15 |
| The same, a poor photo, small and blurred | 9 of 14 | 10 of 14 |
| The real dormitory above | 7 of 7 | 6 of 7 |

Reading 12 rooms took about 105 seconds on 4 processor cores.

On a **graphics card** (Tesla T4 with 16 GB, 29 December 2026, the larger `qwen3-vl:8b-instruct`), a drawing with 15 places took 23 to 65 seconds in all:

| Photo of a test drawing | At the right place | Kind read right | Number and name read right |
| --- | --- | --- | --- |
| Straight from above | 15 of 15 | 14 of 15 | 15 of 15 |
| Scan, a little crooked | 15 of 15 | 14 of 15 | 15 of 15 |
| From the side, with a shadow | 15 of 15 | 14 of 15 | 14 of 15 |
| Poor: small and blurred | 15 of 15 | 9 of 15 | 7 of 15 |
| An old building with thick walls, scanned | 12 of 15 | 11 of 12 | 9 of 12 |

So: a clean PDF, a CAD file or a straight scan of a modern plan gives a good start. A photo of an old plan does not. If the walls were very hard to read, the page says so first. In every case somebody has to look at the result before it is saved, and OmniSpace asks for that.

## Limits

- Every room is a rectangle. A round room, or one with many corners, becomes the largest rectangle inside of it and is marked. If it was found by the net, the rest of a room with a corner stays as "other part", a place to walk that is open to it. Wings at an angle are found badly.
- Furniture that touches the walls, or the dashed line of an axis, can cut a room in two. Rooms without a wall between them are parted where the drawing shows a border or each has a name; otherwise they become one.
- Where two rooms are open to each other, the plan has a light line in place of an orange door, and the 3D view builds no wall there. The rest of a room around a corner is a part of its own, called "…, other part", and looks like the room.
- A verandah, a balcony, a terrace or a porch is known by its name. In 3D it has posts and a railing, which are made up. If the drawing shows no door to the outside, people come in over the verandah, or at the end of a corridor. If there is neither, the page says that there is no entrance.
- A corridor that nothing closes at its end is drawn up to the end of the last room with a door to it. Whether it goes on behind that, the drawing does not say.
- A door, a name or a size that the drawing does not show is not invented: the page says that it could not be seen.
- One closed space alone is no plan, because the frame of a page looks the same. Two rooms are enough, also without doors and words. Of 360 bare drawings with two to four rooms (thin and thick walls, double lines, with and without doors) 321 are read as they are drawn (31 December 2026), before 211. Most of the others
  have words that touch a wall or a door.
- Upper floors are laid with their upper left corner on that of the ground floor. If a floor is smaller, move it.
- A photo of a building from outside does not show its rooms. Describe such a building in words.

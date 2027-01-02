# From an architect

**From an architect** in the menu takes what an architect already has and makes it interactive. Only the admin, and people with the right "Change buildings and rooms", see this page, and the platform's own team never does, because it shows where
pipes and cables are. It stands beside [Plan a building](building_design.md): that one makes rooms to book, this one shows the whole house with what is in its walls. Nothing here changes the rooms of the campus.

| You have | You get |
| --- | --- |
| Drawings in 2D: DXF, PDF or SVG, with walls, water, drainage, wiring | One building in 3D, floor on floor. Every layer can be switched on and off, and a pipe says what it is when you press it |
| A model in 3D: GLB or IFC | The same model to turn, walk in, cut open, press and measure. The file is not changed |
| A picture all around (360°, "equirectangular", twice as wide as high) | You stand in it and look around, and come closer up to every point that the picture has |
| A usual picture (JPEG, PNG, WebP) | The full picture to come closer and move. Points in it lead to the next picture or say something |

**What does not work.** A usual picture does not become a building to walk in: it does not show what is behind a thing. DWG, RVT, SKP, MAX, FBX and OBJ are not read; the page says what to save them as. A scanned
drawing has no layers; for the rooms in it there is [Plan a building](plans_from_drawings.md).

## Drawings

1. Choose *Add drawings*. One file for each subject and floor is fine. The floor comes from the name of the file or the title in the drawing.
2. OmniSpace lays the drawings on each other by their walls. Walls that stand in several drawings are shown once.
3. Names such as `P-DOMW-COLD`, `E-LITE` or `Abwasser`, or a legend, tell what a layer is. Under **Please look at this** you say what the others are. Until then they lie flat on the floor.
4. Press a pipe, then *Change this layer*, to give a height or a size.

**A plan does not say how high a pipe hangs.** So every number on the card says where it comes from:

| Mark | Meaning |
| --- | --- |
| from the drawing | It is written beside this pipe, like `Ø25 CW AT +2700 AFFL`, or the file has it in 3D |
| from the pipe it joins | It is written beside a pipe that this one is connected to |
| you said it | Somebody has typed it here |
| worked out | It follows from other numbers, and the card says from which: a wall is as high as its floor, less the floor above it |
| assumed | Nobody has said it. The usual value is shown: 3.2 m from floor to floor, windows from 0.9 to 2.1 m, doors 2.1 m high, cables and water under the ceiling, drains under the floor with a fall of 1 in 100 |

**A DXF tells the most**, because it keeps the names of the symbols in it: a basin, a socket, a drain. A PDF or SVG has only their lines. Walls and pipes come out the same, but a basin is then only "Basin, toilet or the like", and a pipe that goes up through the floor cannot be known.

It is a picture of the drawings and no survey. Nobody should drill, build or order by an assumed height.

## Models and pictures

The file is kept byte for byte: nothing is made smaller, packed or saved anew, and a fingerprint (SHA-256) is compared when it arrives. *Save the original* gives the same file back. That includes what a camera has
written into a picture, such as the place where it was taken, so only people with the right above can open it. If the connection breaks while a large file is sent, choose the same file again: only what is missing is sent. The content of drawings, models and pictures is
encrypted in the database. The names of files, floors and layers are not.

- A GLB must carry its pictures and shapes inside, without Draco, Meshopt or KTX2. The page says so if it does not.
- From an IFC the server builds the shapes once. Walls, pipes and wires become layers, and each part keeps its name and its properties. This needs the package `ifcopenshell` on the server (below).
- *Only look at a 3D file* opens a GLB without sending it. That also works for one that is larger than the limit.
- *Show where it was taken* puts a picture on a floor of the building. A blue sign there opens it.

## With the keyboard

In the 3D building the arrow keys turn it (or walk), W A S D move, Page up and Page down look up and down while walking, and Enter says what the cross in the middle is on. In a picture, *Add a point* shows a cross: the arrow keys move it, with Shift in small steps,
Enter puts the point there, and Escape ends it.

## How it works

| File | What it does |
| --- | --- |
| `backend/architect_files.py` | Reads DXF, PDF and SVG with their layers, in metres. Runs as a program of its own with a limit of time and memory |
| `backend/architect_layers.py` | What a layer is, from its name, its colour in the legend, and the words beside a pipe |
| `backend/architect_models.py` | Looks into GLB, IFC and pictures, and makes a GLB from an IFC |
| `backend/architect_store.py` | The files in pieces of 4 MB in the database, encrypted with the key of the institution, and a copy on the server's disk that is encrypted too |
| `backend/architect.py`, `backend/routers/architect.py` | The buildings of an institution, and every change |
| `frontend/architect_shapes.js` | Raises the lines into walls, pipes and stairs. Only calculates, so Node can test it |
| `frontend/architect_3d.js`, `architect_pictures.js` | Show the building and the pictures with Three.js |
| `frontend/architect.js` | The page |

No language model is used. The same drawings always give the same building.

**Why it is made like this.** Three ways were possible for the drawings: a language model that looks at a picture of them, a program for architects such as Revit on a server, or reading the lines themselves. The
lines carry the exact places, and nothing about a pipe may be made up, so they are read. The building is raised in the browser and not on the server: switching a layer or changing a height then needs no new file.

**Settings.** `ARCHITECT_FILES_MB` is how much one institution may keep, usually 100. IFC needs `pip install "ifcopenshell>=0.9,<1"`, which is not in `requirements.txt` because it is large and most people
need it never. Without it, IFC is refused with a sentence that says to export a GLB.

**Tests.** `tests/test_architect.py`, and in a browser on a laptop and a phone `tests/e2e/test_architect.py`. `scripts/architect_sample.py` and `architect_sample_3d.py` make an invented house as drawings, models and
pictures, and `scripts/make_architect_tryout.py` one file with the page and that house in it, which opens without a server. `scripts/make_architect_three.sh` makes the file of Three.js again.

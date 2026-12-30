# Computers of the institution do the heavy work

OmniSpace runs on a small server in the cloud. What needs many processors, much memory or a graphics card is done by computers that the
institution has already. So nobody has to pay for a large server, and what is asked stays in the campus.

| Work | Where it is done |
| --- | --- |
| Drawing buildings, floors and the way to a room, flat and in 3D, also with materials and furniture | On the phone or computer that shows them, by its own graphics card |
| Giving classes rooms, planning exams and invigilators | On a computer of the institution if one is connected. Small plans are done by the server itself |
| Understanding the description of a building, reading a picture of a floor plan, open questions, finding documents by their meaning | By a language model on a computer of the institution, on its graphics card. Without one, fixed rules do it, as far as they understand it |
| Pages, sign-in, bookings, attendance, sensors | On the server |

## Connect a computer

**Our institution > Computers of our institution** (only the admin sees it). Save the program, make a key, then on that computer:

    pip install ortools                       # for planning
    python omnispace_campus.py --setup        # choose "computing"; asks for the address, the institution, the key and the models
    python omnispace_campus.py --compute      # leave it running

For a language model install Ollama or vLLM there first, and load a model, for example `ollama pull qwen3:4b-instruct`, and `ollama pull qwen3-vl:8b-instruct` for the names in photos of floor plans (they used 3.9 and 7.9 GB of the card in our test; `qwen3-vl:4b-instruct` is smaller). Then the admin chooses *Language
model on our own server* under Records and settings; nothing is chosen without that. Which model fits which card: [local_model.md](local_model.md).

Several computers can be connected, each with its own key. The next one that asks gets the next piece of work.

## How it works

- The program calls OmniSpace and asks whether there is something to do. The question is held for up to 20 seconds, so work begins within a second. **Nobody
  can call into the campus, and no port is opened.**
- Its key is good for nothing else, and only for its own institution. *End this key* under Room sensors stops it at once.
- It does four kinds of work and nothing else: solve a model of numbers, ask the language model, compare texts, read a picture. The address and the name of
  the model come from its own settings, never from OmniSpace. It never runs a program that it was sent.
- A plan is sent as numbers only: which class, room or teacher they stand for is not in it. The answer is checked against every rule before it becomes a plan. If it breaks one, or says that there is no solution, the server works it out itself, or says that the plan is too large for it.
- A question for the language model does hold what somebody wrote. It is kept in the memory of the server only while somebody waits for the answer, never saved.
- If the computer does not answer, a plan is worked out on the server if it is small enough; otherwise the page says that a computer is needed. A question is never sent to a service
  outside instead, unless the admin chose one to stand in.
- It asks only in the hours that were set up (usually 8 to 18), so that a free server and its database can sleep at night.

`SOLVE_HERE_UP_TO` says how large a plan the server takes on itself, in variables of the solver (0, the default: every plan). `deploy/render.yaml` sets 25,000,
which is about 200 classes for 150 rooms: with more, the 512 MB of the free server are not enough.

## Measured on 28 December 2026

| | On the server | On a computer of the institution |
| --- | --- | --- |
| 200 classes, 150 rooms (23,000 variables, 0.3 MB sent) | 320 MB on the server | 180 MB on the server |
| 300 classes, 300 rooms (61,000 variables, 1.1 MB sent) | 600 MB on the server | 232 MB on the server |

The saved program was run against a running server, both on one computer: connected after 0.6 seconds, 200 classes got one of 27 rooms in 1.4 seconds. In that test a small stand-in answered
in place of the language model; a real model on a graphics card, and a real campus network, have not been tried yet.

## Limits

Each worker process of the server has its own list of work, so with `WEB_CONCURRENCY` above 1 a computer finds the work a little later. One piece of work goes to one computer; it is not divided.

Code: `backend/campus_computers.py` (the list of work), `backend/solving.py`, `backend/routers/computers.py`, `backend/campus_program.py`, `frontend/computers.js`. Tests: `tests/test_campus_computers.py`.

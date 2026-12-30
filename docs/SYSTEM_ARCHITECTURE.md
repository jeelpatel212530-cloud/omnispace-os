# How OmniSpace is built

```mermaid
flowchart LR
  subgraph People
    P[Phones and computers<br/>draw plans and 3D themselves]
    T[Tablets at doors]
  end
  subgraph Server["Server (Render, rented machine or own server)"]
    M[main.py<br/>limits, turns, saving, audit] --> R[routers<br/>read the request] --> D[deps.py<br/>who may do what]
    D --> C[core.py: rooms and time]
    D --> PL[Planning<br/>allocation, exams, foresight]
    D --> B[Buildings<br/>plan_geometry, way_inside]
    D --> A[Assistant and tasks<br/>assistant, supervisor]
    D --> AT[Attendance]
    PL --> S[solving.py]
    A --> AI[ai_models.py]
    B --> AI
    Q[(campus_computers.py<br/>list of work, in memory)]
    S --> Q
    AI --> Q
  end
  DB[(PostgreSQL or SQLite<br/>walls between institutions)]
  subgraph Campus["Inside the campus"]
    PC[Computer with omnispace_campus.py<br/>OR-Tools, Ollama or vLLM, graphics card]
    SRC[(ERP, attendance machines, sensors)]
  end
  P & T -->|HTTPS| M
  M --- DB
  PC -->|asks for work, brings answers| Q
  PC -->|timetable, attendance| M
  SRC --- PC
  AI -.->|only if the admin chose it| OUT[OpenAI, Claude, Gemini]
```

Every arrow into the server begins outside; the server never calls into a campus.

## One change, from the button to the database

```mermaid
sequenceDiagram
  participant W as Page
  participant S as main.py
  participant H as Router and part
  participant D as Database
  W->>S: change, signed in by cookie
  S->>S: limits, size, other website?
  S->>S: wait for the turn of this institution
  S->>H: a copy of its data
  H->>H: may this person do it? are the rules kept?
  H-->>S: answer and changed records
  S->>D: records, line for "who changed what", in one go
  S-->>W: answer, only after it was saved
```

Work that waits for something else (a model, a solver, a cloud) runs without the turn and is checked once more when it is saved (`SLOW_PATHS`). If somebody else changed the same thing
meanwhile, it runs again.

## The campus as data

```mermaid
flowchart TD
  I[Institution] --> K[Campus] --> G[Building<br/>address, map position, department, entrance, step-free] --> F[Floor] --> Z[Wing] --> R[Room<br/>code, kind, seats, size, equipment, department, step-free, exams, state]
  R --> E[Equipment and repairs]
  R --> C[Classes and bookings]
  R --> X[Seats in an exam]
  G --> PM[Published plan<br/>corridors, doors, stairs, lifts]
```

Every record has an id of its own and belongs to one institution. A single seat exists as a record only in an exam, where a student gets one; otherwise a room knows how many seats it has.

## Decisions and why

| Decision | Reason | What it costs |
|---|---|---|
| A branch in another place is an institution of its own that knows its main branch | Clock, rights, key, room numbers and the wall in the database are right without a special case | Nothing works over several branches unless it is written for that |
| Records in memory, saved row by row | An answer in milliseconds; rules see everything at once | One process holds all; memory grows with the campus (160 MB for 20,000 classes). Above `LOADED_DATA_MB` only institutions in use are loaded, see [branches.md](branches.md) |
| One change at a time for an institution | No two bookings for one room, ever | Changes of one large institution wait for each other, about 10 to 30 ms each |
| Rules and a solver instead of a language model wherever something can be counted | The same input gives the same result, and it can be tested | A sentence in an unusual form needs a model |
| 3D drawn by the device that shows it, with Three.js from the own server, loaded only when opened | Materials, light and furniture without any work for the server or anything from the internet; still no build step | 137 kB more for whoever opens it; a simple view on a canvas stays for devices that cannot |
| Heavy work goes to a computer of the institution | A free server is enough, and questions stay in the campus | That computer has to be on |
| The way inside is worked out from the published plan | The same drawing that everybody sees, nothing to maintain twice | A building without a plan has only a description |
| Tasks have fixed recipes, not agents that talk to each other | Can be tested, cannot go astray, costs nothing | A new kind of task is a piece of code |

More: [database.md](database.md), [api.md](api.md), [building_design.md](building_design.md), [campus_computers.md](campus_computers.md), [installation_guide.md](installation_guide.md).

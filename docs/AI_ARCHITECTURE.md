# Artificial intelligence in OmniSpace: what does what

**The rule:** what can be counted or proved is done by code, a solver or statistics. A language model reads wishes and puts answers into words; it never decides, never changes anything and is
never needed. Without one, everything works except free questions and unusual descriptions.

| Job | What does it | Why not a language model |
|---|---|---|
| Rooms for classes, exams, invigilators, seats | OR-Tools CP-SAT, then a second check with other code | It must be right, and it can be proved that nothing better exists |
| Drawing a building, collisions, doors, the way inside | Geometry with fixed rules | The same wish always gives the same plan |
| Reading a description of a building | Fixed rules first; a model only for what they do not understand, and its answer is checked like a form | |
| Questions about rooms, classes, bookings, attendance | Fixed rules, in English; the usual questions about rooms also in Hindi and Gujarati (`other_languages.py`) | Answers in 10 to 50 milliseconds, for free, and never invented |
| Free questions, other languages, several questions at once | The institution's own model with tools that only read (`assistant_model.py`) | |
| Rules of the house, from documents | Search by words, and by meaning if there is an embedding model; the passage is quoted with its source | |
| Attendance and demand ahead | Six simple statistical methods, tried on the past; the simplest guess stays unless another is clearly better (`forecast.py`) | 52 numbers are too few for more |
| What is unusual in attendance | Tests of chance, corrected for looking at many students (`attendance_insights.py`) | |

## The model layer

```mermaid
flowchart LR
  Q[Assistant, tasks, buildings, documents] --> AM[ai_models.py<br/>who may be asked, in which order]
  AM -->|own model| L[local_llm.py]
  AM -->|only if the admin chose it| O[OpenAI, Claude, Gemini]
  L -->|address of the server| S1[Ollama or vLLM beside the server]
  L -->|campus_computers.py| S2[Ollama or vLLM on a computer in the campus]
```

| Asked for | How it is done | Where |
|---|---|---|
| One way of asking for all providers | The common form with tools and pictures; each provider has a translator | `ai_models.py` |
| Which model, and what if it fails | The admin names one that answers and one that may stand in. A provider that fails three times in a row is left alone for half a minute | `ai_models.py`, `gpu_adapter.py` |
| Own model only, without a silent way out | "Language model on our own server" never asks a service outside; an institution on its own server cannot even choose one | `may_use`, `test_cloud_choice` |
| Tokens, time, cost, limits a day | For each call, without what was asked. The admin sees the sums | `ai_usage_log` |
| Versions of the instructions | Each has a number; a test notices a changed text without a new one | `prompts.py`, `test_ai_models` |
| Checked answers | A building goes through `check_spec`, a task through a typed form; a number that nobody said is thrown away; a sentence that claims a booking is not shown | `building_plans.py`, `supervisor.py`, `assistant.py` |
| Orders hidden in documents | Sentences that give orders to a model are taken out before a model or a reader gets them, found by their words (`prompts.py`) and by their meaning, learned from some 660 examples (`orders_in_documents.py`); and the tools can only read | `knowledge.py`, `test_knowledge` |
| Personal data | Attendance never goes to any model. To a service outside go only sentences whose every word is known to be harmless | `outside_words.py`, `test_assistant`, `test_cloud_choice` |
| Meaning of texts | Embeddings from the own model, kept encrypted beside the text, compared in memory | `knowledge.py` |

## The eight roles

Supervisor, Campus design, Rooms, Exams, Attendance, Analysis, Documents, Checker: see [tasks.md](tasks.md). They are not eight models but eight sets of typed tools with fixed recipes, limits,
a yes before anything changes, and a line for each step.

## Own training

Not done, and not needed now: there is no authorised data of an institution, and the solver and the rules beat a trained model wherever we could compare. The way stays open: a model with
adapters runs in Ollama or vLLM under its own name and is chosen by that name. `tests/ai_evaluation.py` compares two models on the same questions.

## How good is it?

Asked on 28 December without a language model: the eight example commands of the specification. All were understood; for the ones about attendance the answer was that attendance is
switched off, as it was in the test institution. Tasks of several steps are offered, not begun.

With a model (`qwen3:4b-instruct`, 27 December, five questions, measured by the other Claude on a Mac without a graphics card): 4 to 16 seconds an answer. The larger evaluation in
`tests/ai_evaluation.py` needs a running model and was **not** run on 28 December. **Not known yet:** how good a larger model on a real graphics card is.

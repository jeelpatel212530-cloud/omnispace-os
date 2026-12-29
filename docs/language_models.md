# Language models

OmniSpace works without one. With one, the assistant also understands open questions, and descriptions of buildings are read better.
There are four: a model on your own server ([local_model.md](local_model.md)), Gemini, OpenAI and Claude.

## Who decides

| Who | What | Where |
| --- | --- | --- |
| Whoever runs the server | Keys, names of the models, prices | Settings of the server (below) |
| The admin of the institution | Which one answers, which one stands in, how many questions a day may go outside | Records and settings, Settings |

- Nothing goes to a service that the admin did not name. If the chosen one does not answer and nobody stands in, the answer comes from your own data, and it says so.
- An institution set to "Our own server" never uses a service outside, whatever else is set.

## What a service outside gets

| It gets | It never gets |
| --- | --- |
| An open question about rooms, if every word in it is known to be harmless | Attendance, and any question with a word that is not known: a name, an illness, a roll number |
| The rooms: code, type, seats, building, free or not. For staff also the number of open repairs | Names of classes and teachers, bookings |
| Overviews that it only puts into other words, such as saved energy | Your documents |
| Descriptions of buildings that the fixed rules do not understand. A floor plan only if somebody allows it for this one drawing ([plans_from_drawings.md](plans_from_drawings.md)) | Keys, passwords, settings |
| Recordings, only for Gemini and only if "Gemini" is also chosen for speech | |

A name cannot be recognised safely, so it is the other way round: `backend/outside_words.py` holds the words that say nothing
about a person. A question with any other word is answered from your own data, and the assistant says that it was not sent.
Recordings and descriptions of buildings are not checked in this way: do not speak or write names of people there. The tools of
the assistant, which can see classes and documents, are only used by the model on your own server.

## Settings of the server

| Setting | Meaning |
| --- | --- |
| `GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_SECOND_MODEL` | The second model is asked when the first does not answer |
| `OPENAI_API_KEY`, `OPENAI_MODEL`, `OPENAI_SECOND_MODEL` | Needs the name of a model |
| `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL`, `ANTHROPIC_SECOND_MODEL` | Needs the name of a model |
| `AI_PRICES` | `model=in/out` in US dollars per million tokens, separated by commas. Without it no cost is shown |
| `AI_CALLS_PER_DAY` | For each institution, 500 if it is not set. Its admin can choose another number |

A service that fails three times in a row is left alone for half a minute.

## What is written down

For each call: when, for what, which model, which version of our instructions, seconds, tokens, estimated cost, and whether it
answered. Not the question and not the answer. The admin sees the sums in the settings.

## For developers

`backend/ai_models.py` is the only place that talks to a service outside. The instructions are in `backend/prompts.py`;
a changed text needs a new number, and a test notices if it is missing.

Tested with prepared answers in the form each service documents. Not yet tried with a real key of OpenAI or Claude.

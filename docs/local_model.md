# A language model on your own server

Without one the assistant still answers questions about rooms, classes and bookings, and quotes your documents word for word.
With one it also understands free questions and puts the answer into its own words, in the language of the question.
Nothing is sent outside. An AI service on the internet answers instead only if your admin chose one to stand in, see [language_models.md](language_models.md).

**OmniSpace runs in the cloud and the graphics card is in the campus?** Connect that computer, see [campus_computers.md](campus_computers.md). The rest of this page is for a server that
reaches the model itself; which model to choose is the same for both.

## With Docker, on your own server

1. In `.env.onprem`:

       LOCAL_LLM_URL=http://llm:11434/v1
       LOCAL_LLM_MODEL=qwen3:4b-instruct

2. Load the model once. This is the only step that needs the internet:

       docker compose --env-file .env.onprem -f docker-compose.onprem.yml --profile llm-load run --rm llm-load

3. Start everything with the model:

       docker compose --env-file .env.onprem -f docker-compose.onprem.yml --profile llm up -d

   **With an NVIDIA graphics card** and the NVIDIA Container Toolkit on that computer, add the file that lets the model use it:
   `-f docker-compose.onprem.yml -f docker-compose.gpu.yml`. `docker exec omnispace-llm ollama ps` then says "100% GPU".

4. As admin: Records and settings, Settings, Assistant: "Language model on our own server".

A server without any internet: do step 2 on another computer and copy the Docker volume `omnispace_llm_models`.

## Which model

Choose one that can call tools and that answers without a long thinking step, or, like `gemma4:12b`, thinks only where it is asked to (`LOCAL_LLM_THINKING` below).

| Model | Size | What we measured |
| --- | --- | --- |
| `qwen3:4b-instruct` | 2.5 GB, about 4.5 GB of memory while running | 4 to 16 seconds for an answer, in Docker on an Apple M4 without a graphics card (27 December 2026, five questions) |
| The same | 6.5 GB with room for long questions | 13 to 50 seconds, 38 in the middle, on a server with 4 processors and no graphics card (28 December 2026, five questions, all right) |
| **`qwen3:4b-instruct` on a graphics card** (Tesla T4, 16 GB, 29 December 2026) | 3.9 GB on the card | **Our advice.** 1.6 seconds in the middle, 4.4 at most. 44 of 47 questions right, 8 of 8 wishes for a task read right |
| `qwen3:14b` on the same card | 10.5 GB on the card | Not better: 3.6 seconds in the middle, 20 at most. 44 of 47 questions right, 4 of 8 wishes for a task |
| `qwen3:4b` | 2.5 GB | Too slow there: it thinks first, about 50 seconds for each step |
| `gemma4:12b` on two Tesla T4 cards in Kaggle (1 January 2027) | 7.6 GB | The better answers: 593 of 625 new questions right, `qwen3:4b-instruct` 575. With the app's corrections of the same day, 605 (96.8 %); on a third set of 633 new ones, 2 January, 620 (97.9 %). 6 seconds in the middle against 3. For a card with at least 12 GB, better 16; without one it takes minutes |

These are single measurements on one computer, not a promise for yours. A bigger model needs a larger graphics card, and of the bigger ones here only `gemma4:12b` was better.
A GPU server can use vLLM or any other server that speaks the OpenAI way of asking: only `LOCAL_LLM_URL` and `LOCAL_LLM_MODEL` change.

`LOCAL_VISION_MODEL` is optional: a model that sees pictures reads the names in photos and scans of floor plans ([plans_from_drawings.md](plans_from_drawings.md)).

**A model that you trained yourself** ([training_the_model.md](training_the_model.md)) is a folder with a `Modelfile` and one or two `.gguf` files. Ollama takes it in once, in that folder:

    ollama create omnispace-plans -f Modelfile

or, with Docker, in the folder of OmniSpace, with the folder `omnispace-plans` in it:

    docker compose --env-file .env.onprem -f docker-compose.onprem.yml --profile llm-load run --rm -v "$PWD/omnispace-plans:/model:ro" --entrypoint sh llm-load -c "ollama serve > /tmp/log 2>&1 & sleep 5; ollama create omnispace-plans -f /model/Modelfile"

Then write `LOCAL_VISION_MODEL=omnispace-plans` and start OmniSpace again.
The one that reads plans takes 6.3 GB on the disk and about 8 GB of memory. Loading the models with `llm-load` leaves a model of your own as it is.

`LOCAL_EMBED_MODEL` is optional. With it documents are also found by their meaning, not only by their words. Documents that
were added before are found by their words until they are added again.

| Setting | What it does |
| --- | --- |
| `LOCAL_LLM_SECONDS` | How long an answer may take in all, 60 if it is not set. After that the assistant answers without the model. 120 is better for a model that thinks (next line): if its thinking does not end in time, its first answer stays. |
| `LOCAL_LLM_THINKING` | `no` lets a model that thinks first, such as `qwen3:14b`, answer at once (Ollama). `sums` lets it answer at once and think only where something has to be worked out: the best setting for `gemma4:12b`. On a computer of the institution: `"thinking": false` or `"thinking": "sums"` in `omnispace_computing.json`. |
| `LOCAL_LLM_AT_ONCE` | How many people it answers at the same time, 2 if it is not set. |

## What it can and cannot do

- It reads through the same rights as the person who asks. A student never gets a document that is for staff only.
- It cannot change anything. At most it proposes an instruction as a button, and pressing it goes the same way as typing it.
- An answer with a number that is in none of its sources, or one that claims that something was booked, is thrown away.
- Attendance and names of students are never given to it.
- A small model still makes mistakes, such as a wrong comparison between two correct numbers. The source is shown under the
  answer, so that people can check it.

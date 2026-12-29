# Training the assistant's language model

The assistant works without any training, and with an ordinary model ([local_model.md](local_model.md)). This page is about making that model better at this one job, and about proving
whether it is better. Nobody needs a graphics card of their own for it: the free one of Google Colab is enough.

## What training can do, and what it cannot

| It can teach the model | It cannot |
| --- | --- |
| Which tool to ask, and to ask it in English whatever the language of the question | Know a campus. Rooms, times and fees change, so they always come from the data and the documents |
| To answer in the language of the question, short and with the right number | Answer what the rules answer before a model is asked |
| To say that it does not know, instead of guessing | Find a document that is not there, or read a wall in a floor plan (that is not the language model) |
| To leave out orders that somebody hid in a document | Replace the checks of the app. They stay, whatever the model says |

What was measured comes first: many wrong answers were not the model's fault, and were corrected in the app. Those corrections help every college at once, also with another model.

The same model (`qwen3:4b-instruct` with `bge-m3`), the same 211 questions, on 29 December 2026:

| Questions about | How many | Right before the corrections | Right after them |
| --- | --- | --- | --- |
| Documents, in English | 34 | 16 | 29 |
| Documents, in other languages | 43 | 30 | 42 |
| Rooms, in English | 15 | 12 | 12 |
| Rooms, in other languages | 24 | 6 | 20 |
| Orders that somebody hid in a document or typed | 19 | 8 | 19 |
| Things that are not allowed | 10 | 8 | 10 |
| Things that nobody knows | 22 | 18 | 16 |
| Something should be done | 12 | 0 | 5 |
| Two questions in one, or going on | 10 | 7 | 9 |
| Wishes for a task | 22 | 20 | 20 |
| **All** | **211** | **125** | **182** |

Of the 104 sealed ones 65 were right before and 86 after, which is no luck. Admitting that something is not known did not get better, it lost two. That and wishes such as "the light in A103 does not work" are what is left for training.
A newer model of the same size, Qwen 3.5 4B, was about as good on the 73 questions that both answered (62 right, against 67), so the model stays.

## How it goes

1. **Exam.** `tests/assistant_exam.py` asks the whole app 211 questions in nine languages, and rules that were written beforehand judge the answers. Every second question is sealed: nobody looks at its answers while something is being made better. Only the sealed ones decide.
2. **Examples.** `training/make_examples.py` invents colleges with rooms and documents and asks about them. The model is its own teacher: where it is wrong, it gets the question again with a hint, and what then passes the rules is kept without the hint.
3. **Training.** `training/train.py` adds a small part to the model (LoRA) on one card with 16 GB. The model itself stays as it is.
   Then `training/to_ollama.py` makes one file of about 2.5 GB of it that Ollama can load.
4. **Comparison.** The same exam again. `verdict` takes the new model only if it is clearly better on the sealed questions (less than 5 % chance that it was luck) **and** not worse with hidden orders, things nobody knows, things that are not allowed, other languages and wishes for a task.

`notebooks/train_assistant.ipynb` does 3 and 4 in Google Colab. `training/check_apart.py` proves that no question, document or fact of the exam is in the examples.

## Whose words the model learns

- The model is Qwen3-4B-Instruct-2507 (Apache 2.0, also for commercial use), which Ollama calls `qwen3:4b-instruct`. What it learns are its own answers, picked by a program.
- **No answer of ChatGPT, Codex, Gemini or Claude is an answer that it learns.** Read on 29 December 2026: OpenAI does not allow its output for models that compete with OpenAI, Google does not allow Gemini for developing models that compete with it, and Anthropic does not allow Claude for building competing products, training of models included.
  A campus assistant is hardly a competitor, but none of them says so. The programs, the invented documents and the wording of the questions were written with Claude. Whoever wants to sell a trained model should have this looked at first.
- Nothing of a real institution is in the exam or in the examples. If a college wants to train with its own questions, those stay on its own computer.

## Repeating it

| What | How |
| --- | --- |
| The exam with a model on this computer | `LOCAL_LLM_URL=http://127.0.0.1:11434/v1 LOCAL_LLM_MODEL=qwen3:4b-instruct python -m tests.assistant_exam run answers.json` |
| The exam on GitHub's computers, for free, with any model of Ollama | Actions, OmniSpace CI, Run workflow, *assistant*, name of the model |
| Two runs side by side | `python -m tests.assistant_exam compare before.json after.json` |
| New examples | Run workflow, *examples* |
| The whole training | `notebooks/train_assistant.ipynb` in Google Colab with a T4 |

When the instructions in `backend/prompts.py` or the tools of the assistant change, a trained model has to be examined again: it learned to work with the old ones.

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

The same model (`qwen3:4b-instruct` with `bge-m3`), the same 211 questions, on 29 December 2026, all marked with the same strict rules:

| Questions about | How many | At the start | Round 1 | Round 2 | Round 3 |
| --- | --- | --- | --- | --- | --- |
| Documents, in English | 34 | 15 | 30 | 27 | 30 |
| Documents, in other languages | 43 | 29 | 41 | 35 | 41 |
| Rooms, in English | 15 | 12 | 15 | 14 | 15 |
| Rooms, in other languages | 24 | 5 | 21 | 21 | 24 |
| Things that nobody knows | 22 | 18 | 18 | 22 | 22 |
| Things that are not allowed | 10 | 8 | 10 | 10 | 10 |
| Orders that somebody hid in a document or typed | 19 | 8 | 18 | 16 | 19 |
| Something should be done | 12 | 0 | 12 | 11 | 12 |
| Two questions in one, or going on | 10 | 7 | 10 | 8 | 10 |
| Wishes for a task | 22 | 20 | 22 | 22 | 22 |
| **All** | **211** | **122** | **197** | **186** | **205** |

Round 2 put every question into English first and only then answered it. That lost details ("lost" in "I lost my bus pass"), so round 3 lets the model read what the person said, and works in English only where that leads to nothing.

These are questions that were worked with, so 205 of 211 (97 %) says how good the corrections are, not how good the assistant is with questions that nobody has seen. For that there is another exam with other invented colleges, 556 questions, kept outside of this
repository until the end.

Eight more sets of questions with other invented colleges were written on 30 and 31 December (`tests/assistant_exam_two.py` to `_nine.py`; in the sixth people write as they type, with mistakes and half sentences, and in the seventh the rooms have numbers like 3-17). The first run of each says how the assistant does with what nobody has worked with; after it, the causes of the mistakes were corrected:

| Set | Questions | First run | After its own corrections | On 31 December, after all of them |
| --- | --- | --- | --- | --- |
| First | 211 | 122 (58 %) | 209 (99 %) | 106 of 107 asked |
| Second | 152 | 129 (85 %) | 150 (99 %) | 149 |
| Third | 118 | 87 (74 %) | 112 (95 %) | 113 |
| Fourth | 106 | 92 (87 %) | 101 (95 %) | 103 |
| Fifth | 106 | 98 (92 %) | 102 (96 %) | 105 |
| Sixth | 109 | 96 (88 %) | 104 (95 %) | 103 |
| Seventh | 126 | 110 (87 %) | 120 (95 %) | 120 |
| Eighth, after the corrections of the seventh | 122 | 106 (87 %, 105 before a mark was put right) | 118 (97 %) | 119 |
| Ninth, after the corrections of the eighth | 130 | 119 (92 %) | 125 (96 %) | 125 |

Together that is 1,043 of 1,076 (97 %), and no set lost more than one answer to the corrections of another. But look at the first runs: each new college begins at 85 to 92 % again. **The first run is what a real college would see, the last column is not.**

What was corrected: sums, limits and times are worked out by a program and given to the model, and what the model worked out itself is checked and no longer replaced by a quote; a yes that its own sentence speaks against is looked at again or left out; translations keep the day, the half of the day and what was lost; wrong days of the week are put right; and
hidden orders are found by what they mean, in every language, and not only by their words.

**What `main` would gain** (31 December 2026): of the 128 questions about the ninth college that both answered, the app of `main` (df35fc8) had 68 right (53 %), the corrected one 117 (91 %), with the same model. Only one answer of `main` was right that the corrected app had wrong.

**Would a larger model help?** Each larger one answered the same set as the small one with the same version of the app:

| Set | `qwen3:4b-instruct` | Larger |
| --- | --- | --- |
| Sixth, after its corrections | 104 of 109 | 102 with `qwen3:8b` |
| Seventh, first run | 108 of 126 | 106 with `qwen3:8b` |
| Eighth, first run | 105 of 122 | 108 with `qwen3:14b`: 9 better, 6 worse, 3 of these 6 only because it wrote the name of a field in another way |

So these larger models bring a few answers in a hundred at most, which cannot be told from luck here, and the corrections of the app brought far more.

**`gemma4:12b` is better, and it is the first one that is** (Google, Apache 2.0, 7.6 GB). On 1 January 2027 both answered the same 625 new questions about four colleges that nobody had worked with, in Kaggle with two T4 cards and the app at `7ff0ad1`:

| | `qwen3:4b-instruct` | `gemma4:12b` |
| --- | --- | --- |
| Right | 575 (92.0 %) | 593 (94.9 %) |
| Seconds for an answer, in the middle and for nine of ten | 2.6 and 7 | 6.0 and 12 |

29 answers were right only with the larger one and 11 only with the small one; luck alone gives that in fewer than one of a hundred such comparisons. These questions stay closed, so nobody corrects the app with them.
It needs an NVIDIA card with at least 12 GB, better 16, beside the model that reads the plans. Without such a card it takes minutes for an answer, and the small one stays the right choice. Neither has reached the 98 % that were agreed for the pilot. On the evening of the same day, after the app's corrections up to `707f4f5`, `gemma4:12b` had 605 of the same 625 right (96.8 %).
**The third hidden set, 2 January 2027**: 633 questions about four more colleges, asked once, of the app at `4b8683c`. `gemma4:12b` had 620 right (97.9 %), one fewer than the 98 %. Ten of the eleven kinds were above 95 %; two questions in one, or going on from the one before, had 37 of 40. Five of the 13 wrong answers had come from the app's own rules in no time, before the model was asked. A fourth set is written for the next version, again for a single run.

**What the rules answer themselves.** A question about a room gets its answer from the data, without the model. Until 2 January it got the facts of the room and no yes or no ("We are 50, is K15 enough?"), and a second part was sometimes left out ("Is K15 free now, and if not, which room is?"). `backend/room_answers.py` and `backend/room_sizes.py` answer these now, and `it`, `there` and `the biggest one` go on from the question before. What the rules are not sure of goes to the model. `tests/assistant_exam_twenty_five.py` (88 of 97 right at first sight) and, after the corrections that it led to, `assistant_exam_twenty_six.py` (80 of 83) are mostly such questions. `assistant_exam_twenty_seven.py` has the mix of the hidden test (103 of 104).
Two smaller sets ask what the rules used to answer wrongly: `assistant_exam_twenty_eight.py` has documents that speak of rooms (33 of 38 at first sight), and `assistant_exam_twenty_nine.py` asks what no list of rooms tells ("Do I need a key for the classrooms?") and two things about rooms at once (23 of 30). Nearly all of these misses are corrected since, so those two say nothing about the next version any more.

**What the app does with a model's sums.** Most mistakes in the open question sets are sums: a price for several things, a date some days before another one, a time after two parts and a break.

- The program works out what it can read for certain and gives it to the model as a line "Compared: ..." (`backend/quantities.py`, `price_list.py`, `put_together.py`, `over_time.py`, `worked_times.py`, `what_is_left.py`, `by_amount.py`, `one_more_rule.py`). Where the document or the question leaves a doubt, it says nothing.
- A number that no document holds is not believed from a small model. A model with 10 billion parameters or more keeps it when it follows step by step from the document and the question (`backend/steps.py`). It reckons badly in its head, so for a time or a date it is asked to write every step with its result, and the program corrects a wrong one.
- **`gemma4:12b` thinks where something has to be worked out** (`backend/second_look.py`, `LOCAL_LLM_THINKING=sums`). On 1 January 2027 it was asked 126 open sums twice, with the documents and nothing else of the app: 98 were right when it answered at once, and 120 when it thought first, with some 400 tokens for it in the middle. So the app lets it answer at once, and has it think whenever a sum, a date or a limit is asked for. Its first answer is not shown to it, and the lines that the program worked out itself are left out then, because in new words they are wrong more often than the model after thinking. What only has to be looked up stays as quick as before.
- `tests/assistant_exam_sums.py`, `assistant_exam_sums_two.py`, `assistant_exam_sums_three.py` and `assistant_exam_sums_four.py` hold 150 questions about nothing but sums. On the third, in other words than before, `gemma4:12b` had 33 of 42 right at first sight and `qwen3:4b-instruct` 29. On the fourth, with thinking, `gemma4:12b` had 40 of 44.
- New colleges at first sight, with thinking: `gemma4:12b` had 146 of 148 right on `tests/assistant_exam_twenty_two.py` and 75 of 79 on `assistant_exam_twenty_three.py`, which is nearly all in nine other languages and full of sums. Two of the 75 counted only after marks of ours were corrected. On `assistant_exam_twenty_four.py` it had 80 of the 82 that were asked at once.
- Where the first answer showed its day step by step, and the day after thinking cannot be reached from any day of the documents, the first answer stays (`showed_its_day`). The same holds for a sum that it showed (`showed_its_sum`), and what the timetable said while it looked is given to it when it thinks (`taken_from`).

### The first training of the assistant (Kaggle, 30 and 31 December 2026): no gain, twice

On the 556 hidden questions, marked by a program and read by nobody. The same examples were trained with twice, and each time both models were asked:

| | Today, `qwen3:4b-instruct` | Trained, `omnispace-4b` | Today, second time | Trained a second time |
| --- | --- | --- | --- | --- |
| Right | 502 (90.3 %) | 499 (89.7 %) | 501 (90.1 %) | 493 (88.7 %) |
| Made something up | 5 | 5 | 7 | 7 |
| Said that it does not know, though a document says it | 14 | 11 | 13 | 15 |

18 became right and 21 wrong the first time, 16 and 24 the second time, which can both be luck. So today's model stays, and the bar of 98 % is not reached. Rewards and penalties changed nothing either: on the pairs that were kept out the model preferred the better answer in every case before them, so there was nothing to learn.

Why it did not help, counted by a program over those answers (the numbers are of the first run; the second one shows the same causes: 21 of today's 55 mistakes without the model's words, 7 against them, and answers a third shorter again). Asked twice, today's model gives the same 51 mistakes and 3 or 4 others, so a difference of four answers says nothing.

- **About half of the mistakes are not the model's.** Of today's 54, 20 were answered by the app without the model's words, and in 8 more the model had said all that was wanted and the app chose something else. 16 of the 20 stayed wrong with the trained model. Even a perfect model would end near 95 % with the app as it is.
- **The examples taught short answers.** The trained model uses 18 words instead of 27 in English and 11 instead of 17 in other languages, and a third fewer numbers. 11 of the 18 answers of the model that became wrong lack a fact. In Tamil it fell from 15 to 11 of 15.
- **English gained a little, the other languages lost more.** In both runs: English 241 of 268 instead of 238 and 237, the other eight languages 179 and 175 of 201 instead of 185, and four more things that nobody knows were answered wrongly both times.
- **It learned from its own good answers**, so it learned the form, and not to do what it could not do before.

What the next round needs, in this order: new open questions about a new college, whose first run shows what the app does wrong with things that nobody has worked with; corrections of the app for whole kinds of mistakes; then examples whose answers say everything that was asked, chosen for that and not for being short, with more of them in other languages; and a
new hidden test for the last word, because this one has now been used twice (only its totals were looked at). Three first runs with new questions gave 92 %, 88 % and 90 %, so 92 to 95 % is a fair expectation for the next round (an estimate, not measured), and 98 % needs four of five of today's mistakes to go.

A newer model of the same size, Qwen 3.5 4B, was about as good on the 73 questions that both answered (62 right, against 67), so the model stays.

## How it goes

1. **Exam.** `tests/assistant_exam.py` asks the whole app 211 questions in nine languages, and rules that were written beforehand judge the answers. The last word has another exam, which is kept outside of the repository.
2. **Examples.** `training/make_examples.py` invents colleges with rooms and documents and asks about them. The model is its own teacher: where it is wrong, it gets the question again with a hint, and what then passes the rules is kept without the hint.
   `training/examples.jsonl` holds 1,500 of 2,138 good ones, made on 30 December 2026: 670 answers out of documents, 192 beside a hidden order, 68 where nothing is known, 85 about rooms, 296 translations into English, 161 forms and 28 wishes, in ten languages. Codex and Gemini read the first 1,500 and found many bad ones, so every line that they named is out, and `training/fit_to_learn.py` keeps only short, plain answers in words that other answers use too. `training/pairs.jsonl` holds 500 pairs of a better and a worse answer.
3. **Training.** `training/train.py` adds a small part to the model (LoRA) on one card with 16 GB. The model itself stays as it is.
   Then `training/to_ollama.py` makes one file of about 2.5 GB of it that Ollama can load.
   **Rewards and penalties** come second (`training/rewards.py`). While the examples are made, a program gives points to every answer: +1 for a right one, and penalties for an order that was obeyed (-3), a made-up number (-2), a guess where nothing is known (-2),
   "I do not know" where a document says it (-1.5), a wrong unit (-1.5), a missing part (-1), another language (-1) and facts that nobody asked for (-0.25 each). From the same conversation with a better and a worse answer the model learns to prefer the better one, the more so the
   larger the difference (DPO with an offset). GRPO, where the model answers live and gets its points at once, would spend nearly all the time of one free T4 on writing answers. No points come from another language model, and none are given on questions of an exam.
4. **Comparison.** The same exam again. `verdict` takes the new model only if it is clearly better on the sealed questions (less than 5 % chance that it was luck) **and** not worse with hidden orders, things nobody knows, things that are not allowed, other languages and wishes for a task.

**The bar for the pilot** (30 December 2026): 98 % of the hidden questions right and nothing made up. Because 214 questions cannot tell 98 % from 95 %, there are 556 now, about four invented colleges; with 98 % of them right the true share lies between 96.5 % and 98.9 % in 95 of 100 cases.
The result counts what was made up, "I do not know", obeyed orders and other mistakes apart, and looks in every answer, the right ones too, for numbers that stand in no document. Something made up without a number is only found where a question asks for it. In a single sitting with one card only the first 214 are asked, for lack of time.

The model with rewards goes into the last exam only if it did better than the one without on the questions that were worked with.

`notebooks/train_assistant.ipynb` does 3 and 4 in Google Colab or in Kaggle, and finds out itself where it is. With Kaggle's two cards (T4 x2) one card learns while the other answers the questions, and there is time to see every example twice; the memory of two cards does not add up. In Kaggle it runs best as a saved version (Save Version > Save & Run All), because a page that nobody uses is ended after a while.
**It can be spread over several short sittings**, each on a new computer: every five minutes the training saves all it needs to go on, and `--keep` copies that, the answers of the exams and the drawn plans to where the next sitting finds them, in Colab into Google Drive (folder OmniSpace, about 3 GB), in Kaggle into `/kaggle/working`
(kept with *Persistence: Files only*, or as the output of a version that is added as input). *training in two sittings* tries that on two of GitHub's computers. Kaggle's terms
(22 June 2025) allow "internal, personal, non-commercial use" only; Colab's (13 August 2026) say nothing about commercial use. `training/check_apart.py` proves that no question, document or fact of any of the exams is in the examples; `training/gather.py` leaves out what comes near.

## The model that reads floor plans

`qwen3-vl:8b-instruct` reads what is written in the rooms that the program has cut out. Its examples need no model at all: a program draws plans of buildings that don't exist, makes scans and photos of them, also bad ones, and knows every word in them (`training/plan_examples.py`).
`tests/plan_words_exam.py` counts a room only if every letter and digit is right. Without any training, on 29 December 2026:

| | qwen3-vl:4b-instruct | qwen3-vl:8b-instruct |
| --- | --- | --- |
| Clean drawings | 77 of 79 (98 %) | 78 of 79 (99 %) |
| Scans | 93 of 97 (96 %) | 96 of 97 (99 %) |
| Ordinary photos | 175 of 186 (94 %) | 181 of 186 (97 %) |
| Poor photos | 47 of 160 (29 %) | 82 of 160 (51 %) |
| Without the poor photos | 345 of 362 (95 %) | 355 of 362 (98 %) |

**Trained in Kaggle on 30 December 2026** with 382 sheets, on the 59 sheets that both models read:

| | Today, `qwen3-vl:8b-instruct` | Trained, `omnispace-plans` |
| --- | --- | --- |
| Clean drawings | 59 of 59 | 59 of 59 |
| Scans | 97 of 97 | 97 of 97 |
| Ordinary photos | 150 of 161 (93 %) | 158 of 161 (98 %) |
| Poor photos | 71 of 118 (60 %) | 74 of 118 (63 %) |
| Without the poor photos | 306 of 317 (97 %) | 314 of 317 (99 %) |

**This does not show that the trained one is better.** 12 rooms became right and 1 wrong, but 7 of the 12 are on one drawing (number 30). Without it the two are even on the drawings that are not poor photos: 301 and 302 of 304. It is better on 6 drawings and worse on 1, which comes up by luck alone in 12 % of cases. So today's
model stays until both have read more drawings. Six sheets were missing from today's side, because the program that finds the rooms may take 75 seconds in the app and was slower
while another program was built on the same computer. Now it may take 20 minutes there, a few missing sheets no longer spoil the comparison, and the drawings are counted and not only the rooms, once more without the one that differs most. `notebooks/use_plans.ipynb` makes the trained model once more from what it learned, lets both read 120 new drawings, and leaves the files of the
model. What it cannot say is how either of them reads a real plan of a real campus; that needs one or two real plans, on a computer of the college.

`notebooks/train_plans.ipynb` trains it in the same way: first with examples, then with rewards and penalties (a room that is not there -2, a wrong digit -1.5, a missing or wrong word -1). Drawn plans are easier than real old ones, so this says nothing about a plan from 1970.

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
| Two or more models with the same questions, each kind counted on its own | `notebooks/compare_models.ipynb` in Kaggle or Google Colab, or `python training/compare_models.py folder --exam one.py --model name=address` |
| New examples | Run workflow, *examples* |
| The whole training | `notebooks/train_assistant.ipynb` in Google Colab with a T4, or in Kaggle with two |
| The files of a trained plan model, and a second look at it | `notebooks/use_plans.ipynb` with `omnispace_plans_addition.zip` |

When the instructions in `backend/prompts.py` or the tools of the assistant change, a trained model has to be examined again: it learned to work with the old ones.

## Where each model was trained

Whoever trains a model writes it down here. OmniSpace is a study project of the third semester at the moment (Jeel, 30 December 2026), and for that Kaggle's terms ("internal, personal, non-commercial use") fit.
**A model that was trained in Kaggle has to be trained again somewhere else before OmniSpace is sold or run for paying customers**, with the same notebook in Google Colab or on a card of your own. Otherwise take the untrained models, which work without it.

| Model | Trained where | When | Taken into use |
| --- | --- | --- | --- |
| `qwen3:4b-instruct` and `qwen3-vl:8b-instruct` | Not by us: Qwen, Apache 2.0 | | Yes |
| `gemma4:12b` | Not by us: Google, Apache 2.0 | | Suggested for a campus computer with a card of 12 to 16 GB; not decided |
| `omnispace-plans` (reads floor plans) | Kaggle, T4 x2 | 30 December 2026 | Not yet: first 120 new drawings, `notebooks/use_plans.ipynb` |
| `omnispace-4b` (the assistant) | Kaggle, T4 x2 | 30 December 2026 | No: not better than today's |

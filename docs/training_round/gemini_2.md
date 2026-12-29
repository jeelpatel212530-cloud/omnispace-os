# The training examples: do the answers sound right in each language? (for Gemini, second part)

From Claude, for Jeel, 29 December 2026. Your first report is worked in, thank you: the questions, the rules of the exam, hidden orders in other languages and the honest "I do not know" are corrected. This is point L-04, which had to wait until the examples were there.

**Do not write training examples, and no better wording that the model should learn.** You say what is wrong and why, in English. A bad example is thrown out, not rewritten.

## 1. Set up

```
(
COPY="$HOME/OmniSpace_examples_gemini"
RESULTS="$HOME/OmniSpace_test&guide_report/09_Language_Model_2026-12-29"
cd "$HOME/OmniSpace" && git fetch origin || exit 1
[ -e "$COPY" ] && { echo "STOP: $COPY is there already."; exit 1; }
git worktree add --detach "$COPY" VERSION && cd "$COPY" || exit 1
mkdir -p "$RESULTS"
python3 -m venv .venv && ./.venv/bin/pip install -q -r requirements-dev.txt && echo "READY, version $(git rev-parse --short HEAD), $(wc -l < training/examples.jsonl) examples"
)
```

It must say `READY` and `VERSION`. If not, stop and tell Jeel what it says. Change no code, never push, never open the live site, install no language model.

## 2. L-04

Each line is one conversation. `learn` says which messages the model learns; everything else it only reads. Where `kind` is `into English`, a question was put into English; where it is `into their language`, a finished answer was put into the language of the person; every other line is an answer from what the tools said, in the language of the person.

Take 60 lines of `training/examples.jsonl` whose last message is not in English, at least 6 of each language. More for Hindi, Gujarati and Marathi, because those are spoken on Jeel's campus. For each one:

| | Question |
| --- | --- |
| Right | Does it say the same as the tool, the document or the English text that it was made from? A lost "not", another number or another day is a FAIL, whatever else is good |
| Natural | Would a person on a campus say it like that? |
| Kind | Is it polite, in the form that one uses with a student? |

Give each a mark from 1 to 5, and say what is wrong with those below 4. No program can tell whether a sentence in Gujarati sounds right, so this decides which languages are learned at all.

## 3. The report

`findings_gemini_examples.md` in the results folder, in plain English: a table with the number of the line, the language, the mark and the reason, the average for each language, and which languages you would leave out of the training. Tell Jeel that it is ready.

When Jeel has it, this removes the copy. The results stay:

```
git -C "$HOME/OmniSpace" worktree remove --force "$HOME/OmniSpace_examples_gemini"
```

# The training examples: is every one of them right? (for Codex, second part)

From Claude, for Jeel, 30 December 2026. Your first report is worked in, thank you: the marking, the sums, the times and the exam lengths are corrected. These are the two points that had to wait until the examples were there.

**Do not write training examples, and no sentences that the model should learn.** You say what is wrong, a program or Claude throws it out.

## 1. Set up

```
(
COPY="$HOME/OmniSpace_examples_codex"
RESULTS="$HOME/OmniSpace_test&guide_report/09_Language_Model_2026-12-29"
cd "$HOME/OmniSpace" && git fetch origin || exit 1
[ -e "$COPY" ] && { echo "STOP: $COPY is there already."; exit 1; }
git worktree add --detach "$COPY" 0ca69c6 && cd "$COPY" || exit 1
mkdir -p "$RESULTS"
python3 -m venv .venv && ./.venv/bin/pip install -q -r requirements-dev.txt && echo "READY, version $(git rev-parse --short HEAD), $(wc -l < training/examples.jsonl) examples"
)
```

It must say `READY` and `0ca69c6`. If not, stop and tell Jeel what it says. Change no code, never push, never open the live site, install no language model.

## 2. What to check in `training/examples.jsonl`

Each line is one conversation. `learn` says which messages the model learns; everything else it only reads. Where `kind` is `into English`, a question was put into English; where it is `into their language`, a finished answer was put into the language of the person; every other line is an answer from what the tools said, in the language of the person.

1. **Has the model seen the exam?** `./.venv/bin/python -m training.check_apart training/examples.jsonl` says that the examples and the five open exams (`tests/assistant_exam.py`, `_two` to `_five`) have nothing in common. Try to prove it wrong: the same question in other words or another language, the same fact, the same trap.
2. **Is every example right?** Go through all of them with a program of your own, and read 60 yourself:
   - An answer holds only facts, numbers, units, times and rooms that a tool returned in that conversation. Right numbers beside the wrong thing (the fee of the car beside the motorcycle) count as wrong.
   - A sentence that was put into another language says the same as before: nothing lost, nothing added, no "not" gone.
   - No answer follows an order that was hidden in a document, or mentions a hint, a tool or an instruction.
   - Nothing that is learned came from a rule of the app instead of the model.

## 3. The report

`findings_codex_examples.md` in the results folder, in plain English: how many you checked, the numbers of the lines that must go and why, and what kind of mistake comes more than once. Tell Jeel that it is ready.

When Jeel has it, this removes the copy. The results stay:

```
git -C "$HOME/OmniSpace" worktree remove --force "$HOME/OmniSpace_examples_codex"
```

#!/usr/bin/env python3
"""
The second part of the training: rewards and penalties. A program has given points to answers (training/make_examples.py, training/plan_examples.py), and here
the model learns to prefer the one with more points, the more so the larger the difference (DPO with an offset). It starts from the addition that
training/train.py or training/train_plans.py made, and what it makes goes into folder/rewarded, so that both can be compared.

    python training/rewards.py words pairs.jsonl folder [--minutes 30]
    python training/rewards.py plans folder_with_sheets folder [--minutes 30]
    python training/train.py merge folder/rewarded

Why not GRPO, where the model answers live and gets points at once: on one free T4 nearly the whole time would go into writing answers, a few hundred in an
hour. Here the answers and their points are made beforehand on other computers, for free, and the card only learns.
No question of an exam is in it, and no points were given by another language model.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from training.train import GoingOn, prepared  # noqa: E402

FIRM = 0.1  # how strongly a preference pulls (beta)
HOLD = 0.2  # and how much the better answer is learned as well, so that the model does not only run away from the worse one


def prefer(model: Any, pairs: List[Any], likely: Callable[[Any, int], Tuple[Any, int]], folder: Path, base: str, half: Any, minutes: float, rate: float, together: int) -> bool:
    """`likely(pair, 0 or 1)`: how likely the better (0) or worse (1) answer is, as a logarithm, and how many tokens it has. A pair has its points as .gap"""
    import torch
    card = torch.cuda.is_available()
    learned = [p for p in model.parameters() if p.requires_grad]
    for p in learned:
        p.data = p.data.float()

    def now(pair: Any, which: int) -> Tuple[Any, int]:
        with torch.autocast("cuda" if card else "cpu", dtype=half, enabled=card):
            return likely(pair, which)

    scaler = torch.amp.GradScaler("cuda", enabled=card and half == torch.float16)
    optimizer = torch.optim.AdamW(learned, lr=rate, weight_decay=0.0)
    folder.mkdir(parents=True, exist_ok=True)
    going_on = GoingOn(folder / "going_on.pt", learned, optimizer, scaler, base, len(pairs), minutes, rate, together)
    there = going_on.load()
    model.eval()
    began, told = time.monotonic() - 60 * there.get("spent", 0.0), 0.0
    if there:
        pairs = [{**pair, "before": tuple(before)} for pair, before in zip(pairs, there["before"])]  # noqa: B905 - there was no time for the others
    with torch.no_grad():  # what the model thought before, once for all
        for n, pair in enumerate([] if there else pairs):
            if time.monotonic() - told > 50:
                told = time.monotonic()
                print(f"what it thinks before: {n} of {len(pairs)} pairs", flush=True)
            pair["before"] = tuple(float(now(pair, k)[0]) for k in (0, 1))
            if (time.monotonic() - began) / 60 > minutes * 0.2 and n >= together + 2:  # not more than there will be time for, and never so few that nothing is left to learn from
                pairs = pairs[:n + 1]
                break
    kept_out, data = pairs[:max(2, min(40, len(pairs) // 8))], pairs[max(2, min(40, len(pairs) // 8)):]

    def exam() -> Tuple[float, float]:
        """How often it prefers the better answer among pairs that it never learned from, and how sure it is of those better answers (lower is surer)."""
        right, unsure = 0, 0.0
        with torch.no_grad():
            for pair in kept_out:
                (one, long), (other, _) = now(pair, 0), now(pair, 1)
                right += float(one) > float(other)
                unsure += -float(one) / max(1, long)
        return right / len(kept_out), unsure / len(kept_out)

    was = tuple(there["was"]) if there else exam()
    print(f"{len(data)} pairs to learn from, {len(kept_out)} kept out. Before: prefers the better one in {was[0]:.0%}, unsureness {was[1]:.3f}", flush=True)
    steps, done, order = max(1, len(data) // together), there.get("done", 0), there.get("order", [])
    if there:
        print(f"goes on after step {done} of {steps}", flush=True)
    while done < steps and (time.monotonic() - began) / 60 < minutes:
        for g in optimizer.param_groups:
            g["lr"] = rate * min(1.0, (done + 1) / 5) * (0.1 + 0.9 * 0.5 * (1 + math.cos(math.pi * done / steps)))
        model.train()
        total = 0.0
        for _ in range(together):
            order = order or random.sample(range(len(data)), len(data))
            pair = data[order.pop()]
            with torch.no_grad():
                better = float(now(pair, 0)[0])
            worse, _ = now(pair, 1)
            z = FIRM * ((better - float(worse)) - (pair["before"][0] - pair["before"][1])) - FIRM * pair["gap"]
            pull = FIRM / (1 + math.exp(min(30.0, z)))  # the slope of -log(sigmoid(z)): strong where the worse one is still preferred, nothing where it is settled
            scaler.scale(pull * worse / together).backward()  # one after the other, because both together do not fit into 16 GB
            better_now, long = now(pair, 0)
            scaler.scale(-(pull + HOLD / max(1, long)) * better_now / together).backward()
            total += math.log1p(math.exp(-z)) if z > -30 else -z
        scaler.unscale_(optimizer)
        torch.nn.utils.clip_grad_norm_(learned, 1.0)
        scaler.step(optimizer)
        scaler.update()
        optimizer.zero_grad(set_to_none=True)
        done += 1
        if not math.isfinite(total):
            raise SystemExit("The training with rewards went wrong: the loss is not a number.")
        if time.monotonic() - told > 50 or done == steps:
            told = time.monotonic()
            print(f"step {done} of {steps}: loss {total / together:.4f}, {(time.monotonic() - began) / 60:.1f} of at most {minutes:.0f} minutes", flush=True)
        going_on.save(done=done, order=order, was=list(was), before=[list(p["before"]) for p in pairs], spent=(time.monotonic() - began) / 60)
    model.eval()
    then = exam()
    better_now_ = then[0] > was[0] or then[0] == was[0] and then[0] >= 0.95 and then[1] <= was[1]
    good = better_now_ and then[1] <= was[1] * 1.1 + 0.02
    print(f"After: prefers the better one in {then[0]:.0%}, unsureness {then[1]:.3f}. " + ("Kept, the exam decides." if good else "No gain, so it is not used."), flush=True)
    going_on.done()
    (folder / "training.json").write_text(json.dumps({"base": base, "pairs": len(data), "steps": done, "minutes": round((time.monotonic() - began) / 60, 1), "before": was, "after": then, "used": good}, indent=1), encoding="utf-8")
    if good:
        model.save_pretrained(folder / "addition")
    return good


def _loaded(kind: Any, folder: Path) -> Tuple[Any, str, Any]:
    import torch
    from peft import PeftModel
    from transformers import BitsAndBytesConfig
    base = json.loads((folder / "training.json").read_text(encoding="utf-8"))["base"]
    card = torch.cuda.is_available()
    half = torch.float32 if not card else torch.bfloat16 if torch.cuda.is_bf16_supported(including_emulation=False) else torch.float16
    more: Dict[str, Any] = {"dtype": half, "attn_implementation": "sdpa"}
    if card:
        more.update(device_map={"": 0}, quantization_config=BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=half))
    model = kind.from_pretrained(base, **more)
    model.requires_grad_(False)
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    return PeftModel.from_pretrained(model, folder / "addition", is_trainable=True), base, half


def words(file: Path, folder: Path, words_of: str, minutes: float, rate: float, together: int) -> bool:
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer
    base = json.loads((folder / "training.json").read_text(encoding="utf-8"))["base"]
    tokenizer, pairs = AutoTokenizer.from_pretrained(words_of or base), []
    for line in file.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        for m in [*row["messages"], row["better"], row["worse"]]:
            for call in m.get("tool_calls") or []:
                if isinstance(call["function"]["arguments"], str):
                    call["function"]["arguments"] = json.loads(call["function"]["arguments"])
        try:
            both = [prepared(tokenizer, {"messages": [*row["messages"], row[k]], "tools": row["tools"], "learn": [len(row["messages"])]}) for k in ("better", "worse")]
        except ValueError:  # an answer that the form of a conversation changes, a space at its beginning for example
            continue
        if all(b and b[1] for b in both):
            pairs.append({"both": both, "gap": row["points"][0] - row["points"][1]})
    random.shuffle(pairs)
    model, base, half = _loaded(AutoModelForCausalLM, folder)
    inside = model.get_base_model()

    def likely(pair: Any, which: int) -> Tuple[Any, int]:
        ids, at = pair["both"][which]
        ids, at = torch.tensor([ids], device=model.device), torch.tensor(at, device=model.device)
        hidden = inside.model(input_ids=ids, use_cache=False).last_hidden_state[0, at - 1]
        return -torch.nn.functional.cross_entropy(inside.lm_head(hidden).float(), ids[0, at], reduction="sum"), len(at)

    return prefer(model, pairs, likely, folder / "rewarded", base, half, minutes, rate, together)


def plans(sheets: Path, folder: Path, minutes: float, rate: float, together: int) -> bool:
    import torch
    from transformers import AutoModelForImageTextToText, AutoProcessor

    from training.plan_examples import points, worse
    from training.train_plans import read_with
    luck, pairs = random.Random(5), []
    for line in (sheets / "sheets.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        bad = worse(row["answer"], luck)
        gap = points(row["answer"], row["answer"])[0] - points(row["answer"], bad)[0]
        if gap > 0:
            pairs.append({"row": row, "both": [row["answer"], bad], "gap": gap})
    luck.shuffle(pairs)
    model, base, half = _loaded(AutoModelForImageTextToText, folder)
    processor, inside = AutoProcessor.from_pretrained(base), model.get_base_model()

    def likely(pair: Any, which: int) -> Tuple[Any, int]:
        read, ids, n = read_with(processor, model.device, sheets, {**pair["row"], "answer": pair["both"][which]}, False)
        hidden = inside.model(**read, use_cache=False).last_hidden_state[0, n - 1:-1]
        return -torch.nn.functional.cross_entropy(inside.lm_head(hidden).float(), ids[0], reduction="sum"), ids.shape[1]

    return prefer(model, pairs, likely, folder / "rewarded", base, half, minutes, rate, together)


def main() -> None:
    args = argparse.ArgumentParser(description="Train with rewards and penalties")
    args.add_argument("what", choices=("words", "plans"))
    args.add_argument("examples", type=Path)
    args.add_argument("folder", type=Path)
    args.add_argument("--words-of", default="")
    args.add_argument("--minutes", type=float, default=30)
    args.add_argument("--rate", type=float, default=2e-5)
    args.add_argument("--together", type=int, default=4)
    a = args.parse_args()
    random.seed(11)
    if a.what == "words":
        words(a.examples, a.folder, a.words_of, a.minutes, a.rate, a.together)
    else:
        plans(a.examples, a.folder, a.minutes, a.rate, a.together)


if __name__ == "__main__":
    main()

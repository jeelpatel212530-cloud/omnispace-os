#!/usr/bin/env python3
"""
Trains a small addition (LoRA) to the assistant's language model with the examples of training/make_examples.py.

    python training/train.py tune  examples.jsonl folder [--base Qwen/Qwen3-4B-Instruct-2507] [--minutes 80]
    python training/train.py merge folder            (the model and its addition become one, in folder/merged)

Runs on one graphics card with 16 GB, also the free one of Google Colab (Tesla T4), in 4 bits. Without a card it runs too, for a try with a
tiny model. Only what the model itself said is learned: the instructions, the questions and what the tools returned are read, never learned.
Needs torch, transformers, peft, accelerate, safetensors, huggingface_hub and, on a card, bitsandbytes.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BASE = "Qwen/Qwen3-4B-Instruct-2507"  # what Ollama calls qwen3:4b-instruct. Apache 2.0
LONGEST = 3_000  # tokens of one example
SAVE_EVERY = 5.0  # minutes; a stop costs no more than that


def spans(render: Any, example: Dict[str, Any]) -> Tuple[str, List[Tuple[int, int]]]:
    """The whole conversation as the model reads it, and where in it are the parts that are learned."""
    messages, tools, learn = example["messages"], example.get("tools"), example["learn"]
    text = render(messages, tools=tools, tokenize=False)
    found = []
    for n in learn:
        m = messages[n]
        if m["role"] != "assistant" or any(str(call.get("id", "")).startswith("ready-") for call in m.get("tool_calls") or []):
            raise ValueError(f"message {n} was not said by the model")
        if m.get("content") and m["content"] != m["content"].lstrip():
            raise ValueError(f"message {n} begins with a space or a new line, which the tokens would mix with what comes before")
        start = render(messages[:n], tools=tools, tokenize=False, add_generation_prompt=True)
        end = render(messages[:n + 1], tools=tools, tokenize=False).rstrip("\n")
        if not text.startswith(end) or not end.startswith(start):
            raise ValueError(f"message {n} cannot be found again in the conversation")
        found.append((len(start), len(end)))
    return text, found


def prepared(tokenizer: Any, example: Dict[str, Any]) -> Optional[Tuple[List[int], List[int]]]:
    """Tokens, and the places of those that are learned. None: too long."""
    text, found = spans(tokenizer.apply_chat_template, example)
    read = tokenizer(text, return_offsets_mapping=True, add_special_tokens=False)
    ids = list(read["input_ids"])
    if len(ids) > LONGEST:
        return None
    return ids, [n for n, (a, b) in enumerate(read["offset_mapping"]) if any(start <= a and b <= end for start, end in found) and n > 0]


def tune(examples: Path, folder: Path, base: str, words: str, minutes: float, rate: float, rank: int, passes: float, seed: int, together: int, four_bit: bool) -> None:
    import torch
    from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

    random.seed(seed)
    torch.manual_seed(seed)
    folder.mkdir(parents=True, exist_ok=True)
    card = torch.cuda.is_available()
    half = torch.float32 if not card else torch.bfloat16 if torch.cuda.is_bf16_supported(including_emulation=False) else torch.float16
    tokenizer = AutoTokenizer.from_pretrained(words or base)
    rows = [json.loads(line) for line in examples.read_text(encoding="utf-8").splitlines() if line.strip()]
    data = [p for p in (prepared(tokenizer, r) for r in rows) if p and p[1]]
    random.shuffle(data)
    kept_out = data[:max(4, min(60, len(data) // 15))]
    data = data[len(kept_out):]
    print(f"{len(data)} examples to learn from, {len(kept_out)} kept out, {len(rows) - len(data) - len(kept_out)} too long. {sum(len(d[0]) for d in data) / len(data):.0f} tokens each, {sum(len(d[1]) for d in data) / len(data):.0f} of them learned.", flush=True)

    settings: Dict[str, Any] = {"dtype": half, "attn_implementation": "sdpa"}
    if card or four_bit:
        settings.update(device_map={"": 0 if card else "cpu"}, quantization_config=BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=half))
    model = AutoModelForCausalLM.from_pretrained(base, **settings)
    model.config.use_cache = False
    if card or four_bit:
        model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=True, gradient_checkpointing_kwargs={"use_reentrant": False})
    else:  # a long example took 13 GB without it, and GitHub's computers have 16 for everything: they were lost in the middle
        model.requires_grad_(False)
        model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    model = get_peft_model(model, LoraConfig(r=rank, lora_alpha=rank, lora_dropout=0.05, bias="none", task_type="CAUSAL_LM",
                                             target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]))
    inside = model.get_base_model()

    def loss_of(example: Tuple[List[int], List[int]]) -> Any:
        ids = torch.tensor([example[0]], device=model.device)
        at = torch.tensor(example[1], device=model.device)
        hidden = inside.model(input_ids=ids, use_cache=False).last_hidden_state[0, at - 1]  # only where something is learned: saves memory
        return torch.nn.functional.cross_entropy(inside.lm_head(hidden).float(), ids[0, at])

    learn(model, data, kept_out, loss_of, folder, base, half, minutes, rate, rank, passes, together)


class GoingOn:
    """Everything that a training needs to go on after a stop, in one file: what was learned so far, the state of the optimizer, and the numbers of the loop."""

    def __init__(self, file: Path, learned: List[Any], optimizer: Any, scaler: Any, *same: Any) -> None:
        self.file, self.learned, self.optimizer, self.scaler, self.same, self.saved_at = file, learned, optimizer, scaler, json.dumps(same), time.monotonic()

    def load(self) -> Dict[str, Any]:
        """The numbers of the loop, or nothing: never stopped, or the file belongs to another training."""
        import torch
        if not self.file.exists():
            return {}
        try:
            there = torch.load(self.file, map_location="cpu", weights_only=True)
            if there["same"] != self.same or [p.shape for p in there["learned"]] != [p.shape for p in self.learned]:
                return {}
        except Exception as problem:  # noqa: BLE001 - cut off in the middle: then it begins again
            print(f"what was saved cannot be read ({type(problem).__name__}), so it begins again", flush=True)
            return {}
        for p, was in zip(self.learned, there["learned"], strict=True):
            p.data.copy_(was)
        self.optimizer.load_state_dict(there["optimizer"])
        self.scaler.load_state_dict(there["scaler"])
        state, words, gauss = there["luck"]
        random.setstate((state, tuple(words), gauss))
        torch.set_rng_state(there["torch_luck"])
        return dict(there["loop"])

    def save(self, minutes: float = SAVE_EVERY, **loop: Any) -> None:
        """At most every few minutes. First a new file and then the old name, so that a stop while it writes costs nothing."""
        import torch
        if (time.monotonic() - self.saved_at) / 60 < minutes:
            return
        state, words, gauss = random.getstate()
        new = self.file.with_suffix(".new")
        self.saved_at = time.monotonic()
        try:
            torch.save({"same": self.same, "learned": [p.detach().cpu() for p in self.learned], "optimizer": self.optimizer.state_dict(), "scaler": self.scaler.state_dict(),
                        "luck": [state, list(words), gauss], "torch_luck": torch.get_rng_state(), "loop": loop}, new)
            new.replace(self.file)
        except (OSError, RuntimeError) as problem:  # a full disk: the training itself goes on
            print(f"  could not be saved for a stop: {str(problem)[:200]}", flush=True)

    def done(self) -> None:
        self.file.unlink(missing_ok=True)


def learn(model: Any, data: List[Any], kept_out: List[Any], loss_of: Any, folder: Path, base: str, half: Any, minutes: float, rate: float, rank: int, passes: float, together: int) -> None:
    """The steps of the training. What did best on the examples that were kept out is saved."""
    import torch
    card = torch.cuda.is_available()
    learned = [p for p in model.parameters() if p.requires_grad]
    for p in learned:
        p.data = p.data.float()  # the small part is kept exact, the large one stays as it is
    scaler = torch.amp.GradScaler("cuda", enabled=card and half == torch.float16)
    optimizer = torch.optim.AdamW(learned, lr=rate, weight_decay=0.01)

    def loss_on(example: Any) -> Any:
        with torch.autocast("cuda" if card else "cpu", dtype=half, enabled=card):
            return loss_of(example)

    def exam() -> float:
        model.eval()
        with torch.no_grad():
            said = sum(float(loss_on(e)) for e in kept_out) / len(kept_out)
        model.train()
        return said

    steps = max(1, math.ceil(len(data) * passes / together))
    going_on = GoingOn(folder / "going_on.pt", learned, optimizer, scaler, base, len(data), len(kept_out), steps, minutes, rate, rank, together)
    order: List[int] = []
    if there := going_on.load():
        best, history, order, done, steps, planned = (there[k] for k in ("best", "history", "order", "done", "steps", "planned"))
        began = time.monotonic() - 60 * there["spent"]
        print(f"goes on after step {done} of {steps}", flush=True)
    else:
        best = exam()
        history = [{"step": 0, "kept_out": round(best, 4)}]
        print(f"before: loss {best:.4f} on the ones kept out", flush=True)
        began, done, planned = time.monotonic(), 0, steps
    told = 0.0
    while done < steps:
        for g in optimizer.param_groups:  # slowly up, then slowly down
            g["lr"] = rate * min(1.0, (done + 1) / max(1, min(10, planned // 5))) * (0.05 + 0.95 * 0.5 * (1 + math.cos(math.pi * done / planned)))
        total = 0.0
        for _ in range(together):
            if not order:
                order = random.sample(range(len(data)), len(data))
            loss = loss_on(data[order.pop()]) / together
            scaler.scale(loss).backward()
            total += loss.item()
        scaler.unscale_(optimizer)
        torch.nn.utils.clip_grad_norm_(learned, 1.0)
        scaler.step(optimizer)
        scaler.update()
        optimizer.zero_grad(set_to_none=True)
        done += 1
        spent = (time.monotonic() - began) / 60
        if done == 5 and spent / 5 * steps > minutes:  # this computer is too slow for all of it: fewer steps, planned from here
            steps = planned = max(5, int(minutes / (spent / 5)))
        if not math.isfinite(total):
            raise SystemExit("The training went wrong: the loss is not a number.")
        if time.monotonic() - told > 50 or done == steps:  # a line a minute, so that nobody takes it for frozen
            told = time.monotonic()
            print(f"step {done} of {steps}: loss {total:.4f}, {spent:.1f} minutes, about {spent / done * (steps - done):.0f} left" + (f", {torch.cuda.max_memory_allocated() / 1e9:.1f} GB at most" if card else ""), flush=True)
        if done % max(10, steps // 5) == 0 or done == steps:
            print("  now the ones kept out", flush=True)
            now = exam()
            history.append({"step": done, "kept_out": round(now, 4)})
            print(f"  loss {now:.4f} on the ones kept out", flush=True)
            if now <= best:
                best = now
                model.save_pretrained(folder / "addition")
        going_on.save(best=best, history=history, order=order, done=done, steps=steps, planned=planned, spent=(time.monotonic() - began) / 60)
    if not (folder / "addition").exists():
        raise SystemExit("The training made nothing better on the examples that were kept out, so there is no new model.")
    (folder / "training.json").write_text(json.dumps({
        "base": base, "examples": len(data), "kept_out": len(kept_out), "steps": done, "minutes": round((time.monotonic() - began) / 60, 1), "rank": rank, "rate": rate,
        "card": torch.cuda.get_device_name(0) if card else "none", "history": history}, indent=1), encoding="utf-8")
    going_on.done()


def merge(folder: Path, tidy: bool = False) -> None:
    """The model and its addition become one, file by file: also a model that is larger than the memory of this computer."""
    import shutil

    import torch
    from huggingface_hub import snapshot_download
    from safetensors import safe_open
    from safetensors.torch import load_file, save_file

    base = json.loads((folder / "training.json").read_text(encoding="utf-8"))["base"]
    said = json.loads((folder / "addition" / "adapter_config.json").read_text(encoding="utf-8"))
    much, small = said["lora_alpha"] / said["r"], load_file(folder / "addition" / "adapter_model.safetensors")
    pairs = {k.removeprefix("base_model.model.").removesuffix(".lora_A.weight"): (v, small[k.replace(".lora_A.", ".lora_B.")]) for k, v in small.items() if ".lora_A." in k}
    there, out, card = Path(snapshot_download(base, allow_patterns=["*.json", "*.safetensors", "*.txt", "*.jinja"])), folder / "merged", "cuda" if torch.cuda.is_available() else "cpu"
    out.mkdir(exist_ok=True)
    config = json.loads((there / "config.json").read_text(encoding="utf-8"))
    tied = config.get("tie_word_embeddings", False)  # then the words that go in and those that come out are one table, and a second one in the files is a left-over that llama.cpp would use
    for file in sorted(there.iterdir()):
        if file.suffix != ".safetensors":
            text = file.read_text(encoding="utf-8")
            if tied and file.name.endswith(".index.json"):
                index = json.loads(text)
                index["weight_map"].pop("lm_head.weight", None)
                text = json.dumps(index)
            (out / file.name).write_text(text, encoding="utf-8")
            continue
        with safe_open(file, "pt") as one:
            tensors = {name: one.get_tensor(name) for name in one.keys() if not (tied and name == "lm_head.weight")}
        for name, tensor in tensors.items():
            if (key := name.removesuffix(".weight")) in pairs:
                a, b = (x.to(card).float() for x in pairs.pop(key))
                tensors[name] = (tensor.to(card).float() + much * (b @ a)).to(tensor.dtype).cpu()
        save_file(tensors, out / file.name, metadata={"format": "pt"})
    if pairs:
        raise SystemExit(f"{len(pairs)} parts of the addition do not belong to this model, {next(iter(pairs))} for example.")
    if tidy:  # the copy of the model as it was downloaded, three folders up: models--name/snapshots/fingerprint
        shutil.rmtree(there.parent.parent)
    print("merged", flush=True)


def main() -> None:
    args = argparse.ArgumentParser(description="Train the assistant's language model")
    ways = args.add_subparsers(dest="way", required=True)
    one = ways.add_parser("tune")
    one.add_argument("examples", type=Path)
    one.add_argument("folder", type=Path)
    one.add_argument("--base", default=BASE)
    one.add_argument("--words-of", default="", help="take the form of a conversation from this model (for a try with a tiny one)")
    one.add_argument("--minutes", type=float, default=80, help="at most so long")
    one.add_argument("--rate", type=float, default=1e-4)
    one.add_argument("--rank", type=int, default=16)
    one.add_argument("--passes", type=float, default=2, help="how often every example is seen")
    one.add_argument("--seed", type=int, default=7)
    one.add_argument("--together", type=int, default=8, help="examples for one step")
    one.add_argument("--four-bit", action="store_true", help="in 4 bits also without a card (for a try)")
    two = ways.add_parser("merge")
    two.add_argument("folder", type=Path)
    two.add_argument("--tidy", action="store_true", help="delete the downloaded model afterwards, when the disk is small")
    a = args.parse_args()
    if a.way == "tune":
        tune(a.examples, a.folder, a.base, a.words_of, a.minutes, a.rate, a.rank, a.passes, a.seed, a.together, a.four_bit)
    else:
        merge(a.folder, a.tidy)


if __name__ == "__main__":
    main()

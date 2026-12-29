#!/usr/bin/env python3
"""
Trains a small addition (LoRA) to the model that reads the words in floor plans, with the sheets of training/plan_examples.py.

    python training/train_plans.py folder_with_sheets folder [--base Qwen/Qwen3-VL-8B-Instruct] [--minutes 75]
    python training/train.py merge folder

Runs on one graphics card with 16 GB in 4 bits, also the free one of Google Colab. Only the part that writes is trained; the part that sees stays as it is.
Only answers that a program wrote are learned, since it drew the plans itself. Needs the same packages as training/train.py, and pillow and torchvision.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from training.train import learn  # noqa: E402

BASE = "Qwen/Qwen3-VL-8B-Instruct"  # what Ollama calls qwen3-vl:8b-instruct. Apache 2.0
PARTS = r".*language_model.*\.(q_proj|k_proj|v_proj|o_proj|gate_proj|up_proj|down_proj)"


def said(row: Dict[str, Any], picture: Any, picture_first: bool) -> List[Dict[str, Any]]:
    both = [{"type": "image", "image": picture}, {"type": "text", "text": row["ask"]}]
    return [{"role": "system", "content": [{"type": "text", "text": row["system"]}]}, {"role": "user", "content": both if picture_first else both[::-1]}]


def answer(row: Dict[str, Any]) -> str:
    return json.dumps({"rooms": row["answer"]}, ensure_ascii=False)


def read_with(processor: Any, device: Any, folder: Path, row: Dict[str, Any], picture_first: bool) -> Tuple[Dict[str, Any], Any, int]:
    """What the model reads, with the answer behind it, the tokens of the answer, and how many tokens come before."""
    import torch
    from PIL import Image
    with Image.open(folder / row["picture"]) as file:
        picture = file.convert("RGB")
    read = processor.apply_chat_template(said(row, picture, picture_first), tokenize=True, add_generation_prompt=True, return_dict=True, return_tensors="pt")
    read = {k: v.to(device) for k, v in read.items()}
    ids = torch.tensor([processor.tokenizer(answer(row), add_special_tokens=False)["input_ids"] + [processor.tokenizer.convert_tokens_to_ids("<|im_end|>")]], device=device)
    n = read["input_ids"].shape[1]
    for key, value in read.items():  # the answer comes behind the question, and nothing in it is a picture
        if value.dim() == 2 and value.shape == (1, n):
            more = {"input_ids": ids, "attention_mask": torch.ones_like(ids)}.get(key, torch.zeros_like(ids))
            read[key] = torch.cat([value, more.to(value.dtype)], 1)
    return read, ids, n


def main() -> None:
    args = argparse.ArgumentParser(description="Train the model that reads floor plans")
    args.add_argument("sheets", type=Path)
    args.add_argument("folder", type=Path)
    args.add_argument("--base", default=BASE)
    args.add_argument("--minutes", type=float, default=75)
    args.add_argument("--rate", type=float, default=1e-4)
    args.add_argument("--rank", type=int, default=16)
    args.add_argument("--passes", type=float, default=1)
    args.add_argument("--together", type=int, default=4)
    args.add_argument("--seed", type=int, default=7)
    a = args.parse_args()

    import torch
    from peft import LoraConfig, get_peft_model
    from transformers import AutoModelForImageTextToText, AutoProcessor, BitsAndBytesConfig

    random.seed(a.seed)
    torch.manual_seed(a.seed)
    a.folder.mkdir(parents=True, exist_ok=True)
    card = torch.cuda.is_available()
    half = torch.float32 if not card else torch.bfloat16 if torch.cuda.is_bf16_supported(including_emulation=False) else torch.float16
    processor = AutoProcessor.from_pretrained(a.base)
    rows = [json.loads(line) for line in (a.sheets / "sheets.jsonl").read_text(encoding="utf-8").splitlines()]
    rows = [r for r in rows if sum(bool(room["text"]) for room in r["answer"].values()) >= 2]  # a sheet with nearly nothing on it teaches nearly nothing
    random.shuffle(rows)
    kept_out = rows[:max(2, min(24, len(rows) // 12))]
    data = rows[len(kept_out):]
    print(f"{len(data)} sheets to learn from, {len(kept_out)} kept out", flush=True)
    settings: Dict[str, Any] = {"dtype": half, "attn_implementation": "sdpa"}
    if card:
        settings.update(device_map={"": 0}, quantization_config=BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=half))
    model = AutoModelForImageTextToText.from_pretrained(a.base, **settings)
    model.requires_grad_(False)
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    model = get_peft_model(model, LoraConfig(r=a.rank, lora_alpha=a.rank, lora_dropout=0.05, bias="none", task_type="CAUSAL_LM", target_modules=PARTS))
    model.train()
    inside = model.get_base_model()

    def loss_of(row: Dict[str, Any]) -> Any:
        read, ids, n = read_with(processor, model.device, a.sheets, row, random.random() < 0.5)
        hidden = inside.model(**read, use_cache=False).last_hidden_state[0, n - 1:-1]
        return torch.nn.functional.cross_entropy(inside.lm_head(hidden).float(), ids[0])

    learn(model, data, kept_out, loss_of, a.folder, a.base, half, a.minutes, a.rate, a.rank, a.passes, a.together)


if __name__ == "__main__":
    main()

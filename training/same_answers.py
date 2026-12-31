#!/usr/bin/env python3
"""
Whether the file for Ollama answers like the model that was trained: nothing was lost or mixed up on the way. Puts the same conversations
before both and compares the beginnings of their answers. Small differences are normal, because the file is four times smaller.

    python training/same_answers.py examples.jsonl folder/merged omnispace-4b [--most 6]
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path


def main() -> None:
    args = argparse.ArgumentParser()
    args.add_argument("examples", type=Path)
    args.add_argument("merged", type=Path)
    args.add_argument("model")
    args.add_argument("--words-of", default="Qwen/Qwen3-4B-Instruct-2507")
    args.add_argument("--most", type=int, default=6)
    a = args.parse_args()
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(a.words_of)
    card = torch.cuda.is_available()
    model = AutoModelForCausalLM.from_pretrained(a.merged, dtype=torch.float16 if card else torch.float32, **({"device_map": {"": 0}} if card else {}))
    rows, alike = [json.loads(line) for line in a.examples.read_text(encoding="utf-8").splitlines()], 0
    rows = rows[::max(1, len(rows) // a.most)][:a.most]
    for row in rows:
        at = row["learn"][-1]
        text = tokenizer.apply_chat_template(row["messages"][:at], tools=row["tools"], tokenize=False, add_generation_prompt=True)
        read = tokenizer(text, return_tensors="pt", add_special_tokens=False).to(model.device)
        with torch.no_grad():
            wrote = model.generate(**read, max_new_tokens=48, do_sample=False)
        ours = tokenizer.decode(wrote[0][read["input_ids"].shape[1]:], skip_special_tokens=True).strip()
        body = {"model": a.model, "prompt": text, "raw": True, "stream": False, "options": {"temperature": 0, "num_predict": 48, "num_ctx": 8192, "repeat_penalty": 1}}
        request = urllib.request.Request("http://127.0.0.1:11434/api/generate", json.dumps(body).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=900) as answer:
            theirs = str(json.load(answer)["response"]).strip()
        same = ours[:16] == theirs[:16]
        alike += same
        print(f"{'same ' if same else 'OTHER'} {row['ask'][:50]!r}: trained {ours[:90]!r}, Ollama {theirs[:90]!r}", flush=True)
    print(f"{alike} of {len(rows)} begin alike")
    sys.exit(alike < min(2, len(rows)))  # in 4 bits a model may begin some sentences in another way, but a file that is broken never begins like it


if __name__ == "__main__":
    main()

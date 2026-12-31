#!/usr/bin/env python3
"""
Whether Ollama puts a conversation before the model in the same words as the training does. If not, the model would learn one thing
and be asked another. Compares the number of tokens of each example, and says by how much they differ.

    python training/same_words.py examples.jsonl [--base Qwen/Qwen3-4B-Instruct-2507] [--model qwen3:4b-instruct] [--most 12]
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
    args.add_argument("--base", default="Qwen/Qwen3-4B-Instruct-2507")
    args.add_argument("--model", default="qwen3:4b-instruct")
    args.add_argument("--most", type=int, default=12)
    a = args.parse_args()
    from transformers import AutoTokenizer

    tokenizer, apart = AutoTokenizer.from_pretrained(a.base), 0
    for line in a.examples.read_text(encoding="utf-8").splitlines()[:a.most]:
        row = json.loads(line)
        messages = row["messages"][:row["learn"][-1]]
        ours = tokenizer.apply_chat_template(messages, tools=row["tools"], tokenize=False, add_generation_prompt=True)
        asked = [{**m, **({"tool_calls": [{**c, "function": {**c["function"], "arguments": json.dumps(c["function"]["arguments"])}} for c in m["tool_calls"]]} if m.get("tool_calls") else {})} for m in messages]
        body = {"model": a.model, "messages": asked, "max_tokens": 1, "temperature": 0, "reasoning_effort": "none", **({"tools": row["tools"]} if row["tools"] else {})}
        request = urllib.request.Request("http://127.0.0.1:11434/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=900) as answer:
            theirs = json.load(answer)["usage"]["prompt_tokens"]
        mine = len(tokenizer(ours, add_special_tokens=False)["input_ids"])
        apart = max(apart, abs(mine - theirs))
        print(f"{row['kind']} {row['language']}: {mine} tokens here, {theirs} in Ollama", flush=True)
    print("the same" if not apart else f"up to {apart} tokens apart")
    sys.exit(apart > 25)


if __name__ == "__main__":
    main()

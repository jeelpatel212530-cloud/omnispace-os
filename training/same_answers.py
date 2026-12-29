#!/usr/bin/env python3
"""
Whether a trained model answers in Ollama as it was taught. Asks each example once more, without its answer, and counts how many answers are
word for word the one that was learned: before and after the training.

    python training/same_answers.py examples.jsonl qwen3:0.6b omnispace-tiny
"""

from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path


def main() -> None:
    rows = [json.loads(line) for line in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines()][:12]
    right = {}
    for model in sys.argv[2:]:
        right[model] = 0
        for row in rows:
            at = row["learn"][-1]
            messages = [{**m, **({"tool_calls": [{**c, "function": {**c["function"], "arguments": json.dumps(c["function"]["arguments"])}} for c in m["tool_calls"]]} if m.get("tool_calls") else {})} for m in row["messages"][:at]]
            body = {"model": model, "messages": messages, "tools": row["tools"], "temperature": 0, "max_tokens": 80, "reasoning_effort": "none"}
            request = urllib.request.Request("http://127.0.0.1:11434/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"})
            with urllib.request.urlopen(request, timeout=900) as answer:
                said = (json.load(answer)["choices"][0]["message"].get("content") or "").strip()
            right[model] += said == row["messages"][at]["content"].strip()
            print(f"{model}: {row['ask'][:60]} -> {said[:90]!r}, learned {row['messages'][at]['content'][:40]!r}", flush=True)
        print(f"{model}: {right[model]} of {len(rows)}")
    sys.exit(right[sys.argv[-1]] <= right[sys.argv[2]])


if __name__ == "__main__":
    main()

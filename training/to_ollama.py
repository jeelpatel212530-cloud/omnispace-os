#!/usr/bin/env python3
"""
Hands the merged model over to Ollama, made as small as the one it came from (Q4_K_M) and with its instructions for conversations.

    python training/to_ollama.py folder [--like qwen3:4b-instruct] [--name omnispace-4b] [--ollama "docker exec ollama ollama"]
"""

from __future__ import annotations

import argparse
import re
import shlex
import subprocess  # nosec B404 - programs of this computer, with fixed arguments
from pathlib import Path


def main() -> None:
    args = argparse.ArgumentParser()
    args.add_argument("folder", type=Path)
    args.add_argument("--like", default="qwen3:4b-instruct")
    args.add_argument("--name", default="omnispace-4b")
    args.add_argument("--ollama", default="ollama")
    a = args.parse_args()
    ollama = shlex.split(a.ollama)
    was = subprocess.run([*ollama, "show", "--modelfile", a.like], capture_output=True, text=True, check=True).stdout  # nosec B603
    rest = "\n".join(line for line in was.splitlines() if not re.match(r"(?:#|FROM\b)", line))
    (a.folder / "merged" / "Modelfile").write_text(f"FROM {a.folder / 'merged'}\n{rest}\n", encoding="utf-8")
    subprocess.run([*ollama, "create", a.name, "--quantize", "q4_K_M", "-f", str(a.folder / "merged" / "Modelfile")], check=True)  # nosec B603
    print(subprocess.run([*ollama, "show", a.name], capture_output=True, text=True, check=True).stdout)  # nosec B603


if __name__ == "__main__":
    main()

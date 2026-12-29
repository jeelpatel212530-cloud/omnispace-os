#!/usr/bin/env python3
"""
Hands what the model learned over to Ollama: the model of Ollama stays as it is, and the small addition is laid on top of it.
So a college loads the ordinary model from Ollama's library, and only the addition (about 100 MB) has to be brought to it.

    python training/to_ollama.py folder [--like qwen3:4b-instruct] [--name omnispace-4b] [--ollama "docker exec ollama ollama"]

The folder has the addition from training/train.py. Needs torch, transformers and the converter of llama.cpp (--converter, a clone of
https://github.com/ggml-org/llama.cpp), which writes it in the form that Ollama reads.
"""

from __future__ import annotations

import argparse
import re
import shlex
import subprocess  # nosec B404 - programs of this computer, with fixed arguments
import sys
from pathlib import Path


def main() -> None:
    args = argparse.ArgumentParser()
    args.add_argument("folder", type=Path)
    args.add_argument("--like", default="qwen3:4b-instruct")
    args.add_argument("--name", default="omnispace-4b")
    args.add_argument("--ollama", default="ollama")
    args.add_argument("--converter", type=Path, default=Path("llama.cpp"))
    a = args.parse_args()
    folder = a.folder.resolve()
    ollama = shlex.split(a.ollama)
    addition = folder / "for_ollama" / "addition.gguf"
    addition.parent.mkdir(exist_ok=True)
    subprocess.run([sys.executable, str(a.converter / "convert_lora_to_gguf.py"), str(folder / "addition"), "--outfile", str(addition), "--outtype", "f16"], check=True)  # nosec B603
    was = subprocess.run([*ollama, "show", "--modelfile", a.like], capture_output=True, text=True, check=True).stdout  # nosec B603
    rest = "\n".join(line for line in was.splitlines() if not re.match(r"(?:#|FROM\b)", line))
    (addition.parent / "Modelfile").write_text(f"FROM {a.like}\nADAPTER {addition}\n{rest}\n", encoding="utf-8")
    (addition.parent / "Modelfile.for_a_college").write_text(f"FROM {a.like}\nADAPTER ./addition.gguf\n{rest}\n", encoding="utf-8")
    subprocess.run([*ollama, "create", a.name, "-f", str(addition.parent / "Modelfile")], check=True)  # nosec B603
    print(subprocess.run([*ollama, "show", a.name], capture_output=True, text=True, check=True).stdout)  # nosec B603
    print(f"the addition: {addition.stat().st_size / 1e6:.0f} MB")


if __name__ == "__main__":
    main()

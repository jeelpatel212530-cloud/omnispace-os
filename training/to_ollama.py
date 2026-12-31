#!/usr/bin/env python3
"""
Hands the trained model over to Ollama as one file, as small as the model it came from (Q4_K_M) and with its instructions for conversations.
Ollama itself neither lays an addition on a model any more nor makes one smaller in this form (tried with 0.40), so llama.cpp does that.

    python training/to_ollama.py folder [--like qwen3:4b-instruct] [--name omnispace-4b] [--llama-cpp llama.cpp] [--ollama "docker exec ollama ollama"]

The folder has the merged model from training/train.py. --llama-cpp is a clone of https://github.com/ggml-org/llama.cpp in which
llama-quantize was built. In the end folder/for_ollama holds what a college needs: the file of the model and the Modelfile.
"""

from __future__ import annotations

import argparse
import re
import shlex
import shutil
import subprocess  # nosec B404 - programs of this computer, with fixed arguments
import sys
from pathlib import Path


def main() -> None:
    args = argparse.ArgumentParser()
    args.add_argument("folder", type=Path)
    args.add_argument("--like", default="qwen3:4b-instruct")
    args.add_argument("--name", default="omnispace-4b")
    args.add_argument("--ollama", default="ollama")
    args.add_argument("--llama-cpp", type=Path, default=Path("llama.cpp"))
    args.add_argument("--sees", action="store_true", help="the model reads pictures: its eyes become a second file")
    args.add_argument("--tidy", action="store_true", help="delete everything on the way that is not needed any more: for a small disk")
    args.add_argument("--stay", action="store_true", help="with --tidy: the file of the model stays all the same, for the computer that is going to use it")
    a = args.parse_args()
    out = a.folder.resolve() / "for_ollama"
    out.mkdir(exist_ok=True)
    ollama, large, small = shlex.split(a.ollama), out / "large.gguf", out / f"{a.name}.gguf"
    subprocess.run([sys.executable, str(a.llama_cpp / "convert_hf_to_gguf.py"), str(a.folder / "merged"), "--outfile", str(large), "--outtype", "f16"], check=True)  # nosec B603
    eyes = out / f"{a.name}-sees.gguf"
    if a.sees:
        subprocess.run([sys.executable, str(a.llama_cpp / "convert_hf_to_gguf.py"), str(a.folder / "merged"), "--mmproj", "--outfile", str(eyes), "--outtype", "f16"], check=True)  # nosec B603
    if a.tidy:
        shutil.rmtree(a.folder / "merged")
    subprocess.run([str(a.llama_cpp / "build" / "bin" / "llama-quantize"), str(large), str(small), "Q4_K_M"], check=True)  # nosec B603
    large.unlink()
    was = subprocess.run([*ollama, "show", "--modelfile", a.like], capture_output=True, text=True, check=True).stdout  # nosec B603
    rest = "\n".join(line for line in was.splitlines() if not re.match(r"(?:#|FROM\b)", line))
    (out / "Modelfile").write_text(f"FROM ./{small.name}\n" + (f"FROM ./{eyes.name}\n" if a.sees else "") + f"{rest}\n", encoding="utf-8")
    subprocess.run([*ollama, "create", a.name, "-f", str(out / "Modelfile")], check=True)  # nosec B603
    print(subprocess.run([*ollama, "show", a.name], capture_output=True, text=True, check=True).stdout)  # nosec B603
    print(f"{small.name}: {small.stat().st_size / 1e6:.0f} MB")
    if a.tidy and not a.stay:  # Ollama has a copy of its own
        small.unlink()
        eyes.unlink(missing_ok=True)


if __name__ == "__main__":
    main()

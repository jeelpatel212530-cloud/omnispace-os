#!/usr/bin/env python3
"""
OmniSpace Stage 5.4 — Merge QLoRA Adapter & Print vLLM / Ollama Serving Commands

Merges a LoRA adapter produced by `scripts/train_omnispace_spatial_7b.py` into its base
Qwen2.5-VL-7B-Instruct weights so it can be served offline with vLLM or Ollama.

Examples:
  # Validate paths & preview commands without a GPU:
  python3 scripts/merge_and_serve_spatial_7b.py \
    --adapter-dir ./checkpoints/omnispace-spatial-7b-lora \
    --output-dir ./checkpoints/omnispace-spatial-7b-merged \
    --dry-run

  # Merge on your CUDA GPU machine:
  python3 scripts/merge_and_serve_spatial_7b.py \
    --adapter-dir ./checkpoints/omnispace-spatial-7b-lora \
    --output-dir ./checkpoints/omnispace-spatial-7b-merged
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def print_serving_commands(output_dir: Path, model_name: str, port: int) -> None:
    print("\n=== Ready-to-Run Stage 5.4 Serving Commands ===")
    print("\n1) Serve directly with vLLM (recommended on Linux + NVIDIA CUDA):")
    print(
        f"   vllm serve {output_dir} \\\n"
        f"     --host 0.0.0.0 --port {port} \\\n"
        f"     --served-model-name {model_name} \\\n"
        f"     --max-model-len 4096 --gpu-memory-utilization 0.90"
    )
    print("\n2) Or start inside OmniSpace On-Premise Docker Compose:")
    print(
        f"   SPATIAL_7B_MODEL_DIR={output_dir} \\\n"
        f"   docker compose -f docker-compose.onprem.yml --env-file deploy/onprem/.env.onprem --profile gpu up -d"
    )
    print("\n3) Point OmniSpace to your live Stage 5.4 GPU endpoint:")
    print(f'   export LOCAL_SPATIAL_LLM_URL="http://localhost:{port}/v1/chat/completions"')
    print(f'   export LOCAL_SPATIAL_MODEL_NAME="{model_name}"')


def merge_adapter(args: argparse.Namespace) -> None:
    adapter_dir = Path(args.adapter_dir)
    output_dir = Path(args.output_dir)

    summary = {
        "base_model": args.base_model,
        "adapter_dir": str(adapter_dir),
        "adapter_exists": adapter_dir.exists(),
        "output_dir": str(output_dir),
        "served_model_name": args.model_name,
        "port": args.port,
        "dry_run": args.dry_run,
    }
    print(f"[OmniSpace-Spatial-7B] Merge plan: {json.dumps(summary, indent=2)}")

    if args.dry_run:
        print("[OmniSpace-Spatial-7B] Dry-run complete (no GPU/weights loaded).")
        print_serving_commands(output_dir, args.model_name, args.port)
        return

    if not adapter_dir.exists():
        raise SystemExit(
            f"Adapter directory not found: {adapter_dir}. "
            "Run scripts/train_omnispace_spatial_7b.py first."
        )

    import torch  # type: ignore
    from peft import PeftModel  # type: ignore
    from transformers import AutoProcessor, Qwen2_5_VLForConditionalGeneration  # type: ignore

    dtype = torch.bfloat16 if torch.cuda.is_available() and torch.cuda.is_bf16_supported() else torch.float16
    print(f"[OmniSpace-Spatial-7B] Loading base model {args.base_model} ({dtype})...")
    base = Qwen2_5_VLForConditionalGeneration.from_pretrained(
        args.base_model,
        torch_dtype=dtype,
        device_map="auto",
    )
    processor = AutoProcessor.from_pretrained(args.base_model)

    print(f"[OmniSpace-Spatial-7B] Applying & merging LoRA adapter from {adapter_dir}...")
    merged = PeftModel.from_pretrained(base, str(adapter_dir)).merge_and_unload()

    output_dir.mkdir(parents=True, exist_ok=True)
    merged.save_pretrained(output_dir, safe_serialization=True)
    processor.save_pretrained(output_dir)
    print(f"[OmniSpace-Spatial-7B] Merged standalone checkpoint saved to {output_dir}")
    print_serving_commands(output_dir, args.model_name, args.port)


def main() -> None:
    parser = argparse.ArgumentParser(description="Merge Stage 5.4 QLoRA adapter for vLLM/Ollama serving")
    parser.add_argument("--base-model", default="Qwen/Qwen2.5-VL-7B-Instruct")
    parser.add_argument("--adapter-dir", default="./checkpoints/omnispace-spatial-7b-lora")
    parser.add_argument("--output-dir", default="./checkpoints/omnispace-spatial-7b-merged")
    parser.add_argument("--model-name", default="omnispace-spatial-7b")
    parser.add_argument("--port", type=int, default=8001)
    parser.add_argument("--dry-run", action="store_true", help="Validate plan and print serving commands without GPU")
    args = parser.parse_args()
    merge_adapter(args)


if __name__ == "__main__":
    main()

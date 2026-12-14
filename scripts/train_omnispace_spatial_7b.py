#!/usr/bin/env python3
"""
OmniSpace Stage 5.4 — QLoRA Fine-Tuning Script for `OmniSpace-Spatial-7B`
Base model: Qwen/Qwen2.5-VL-7B-Instruct
Target hardware: Single 16GB–24GB VRAM NVIDIA CUDA GPU (e.g., RTX 4060 Ti 16GB, RTX 3090, RTX 4090, L4).

Usage:
  1. Export your verified zero-PII training pairs from OmniSpace:
       GET /api/v1/spatial/training-dataset.jsonl  -> save as data/spatial_training.jsonl
  2. Install Tier 3 GPU dependencies on your CUDA machine:
       pip install torch transformers peft bitsandbytes accelerate datasets trl qwen-vl-utils
  3. Run QLoRA fine-tuning:
       python3 scripts/train_omnispace_spatial_7b.py \
         --dataset data/spatial_training.jsonl \
         --output-dir ./checkpoints/omnispace-spatial-7b-lora
  4. Serve offline with vLLM or Ollama and point OmniSpace at it:
       export LOCAL_SPATIAL_LLM_URL="http://localhost:8001"
       export LOCAL_SPATIAL_MODEL_NAME="omnispace-spatial-7b"
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List


REQUIRED_TOP_KEYS = {"building", "rooms"}


def validate_dataset_jsonl(dataset_path: Path) -> Dict[str, Any]:
    """Validate exported JSONL rows before launching GPU training."""
    if not dataset_path.exists():
        raise FileNotFoundError(f"Dataset file not found: {dataset_path}")
    valid = 0
    invalid = 0
    for line_no, raw in enumerate(dataset_path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
            msgs = row.get("messages", [])
            assistant_msg = next((m["content"] for m in msgs if m.get("role") == "assistant"), "")
            parsed_json = json.loads(assistant_msg)
            if REQUIRED_TOP_KEYS.issubset(parsed_json.keys()) and isinstance(parsed_json["rooms"], list):
                valid += 1
            else:
                invalid += 1
        except Exception:
            invalid += 1
    return {"dataset": str(dataset_path), "valid_examples": valid, "invalid_examples": invalid}


def run_qlora_training(args: argparse.Namespace) -> None:
    stats = validate_dataset_jsonl(Path(args.dataset))
    print(f"[OmniSpace-Spatial-7B] Dataset validation: {json.dumps(stats)}")
    if stats["valid_examples"] == 0:
        raise SystemExit("No valid training examples found. Export verified pairs from OmniSpace first.")
    if args.dry_run:
        print("[OmniSpace-Spatial-7B] Dry-run validation complete. Ready for CUDA QLoRA training.")
        return

    import torch  # type: ignore
    from datasets import load_dataset  # type: ignore
    from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training  # type: ignore
    from transformers import (  # type: ignore
        AutoProcessor,
        BitsAndBytesConfig,
        Qwen2_5_VLForConditionalGeneration,
        TrainingArguments,
        Trainer,
    )

    bnb_config = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_use_double_quant=True,
        bnb_4bit_compute_dtype=torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16,
    )

    print(f"[OmniSpace-Spatial-7B] Loading {args.base_model} in 4-bit NF4...")
    model = Qwen2_5_VLForConditionalGeneration.from_pretrained(
        args.base_model,
        quantization_config=bnb_config,
        device_map="auto",
    )
    processor = AutoProcessor.from_pretrained(args.base_model)
    model = prepare_model_for_kbit_training(model)

    lora_config = LoraConfig(
        r=args.lora_r,
        lora_alpha=args.lora_alpha,
        lora_dropout=0.05,
        bias="none",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
        task_type="CAUSAL_LM",
    )
    model = get_peft_model(model, lora_config)
    model.print_trainable_parameters()

    ds = load_dataset("json", data_files=args.dataset, split="train")

    def format_sample(example: Dict[str, Any]) -> Dict[str, Any]:
        text = processor.apply_chat_template(example["messages"], tokenize=False, add_generation_prompt=False)
        enc = processor.tokenizer(text, truncation=True, max_length=args.max_seq_len)
        enc["labels"] = list(enc["input_ids"])
        return enc

    tokenized = ds.map(format_sample, remove_columns=ds.column_names)

    train_args = TrainingArguments(
        output_dir=args.output_dir,
        num_train_epochs=args.epochs,
        per_device_train_batch_size=args.batch_size,
        gradient_accumulation_steps=args.grad_accum,
        learning_rate=args.lr,
        bf16=torch.cuda.is_bf16_supported(),
        fp16=not torch.cuda.is_bf16_supported(),
        logging_steps=5,
        save_strategy="epoch",
        optim="paged_adamw_8bit",
        report_to="none",
    )

    trainer = Trainer(model=model, args=train_args, train_dataset=tokenized)
    trainer.train()
    model.save_pretrained(args.output_dir)
    processor.save_pretrained(args.output_dir)
    print(f"[OmniSpace-Spatial-7B] LoRA adapter saved to {args.output_dir}")


def main() -> None:
    parser = argparse.ArgumentParser(description="QLoRA fine-tuning for OmniSpace-Spatial-7B")
    parser.add_argument("--base-model", default="Qwen/Qwen2.5-VL-7B-Instruct")
    parser.add_argument("--dataset", required=True, help="Path to exported training-dataset.jsonl")
    parser.add_argument("--output-dir", default="./checkpoints/omnispace-spatial-7b-lora")
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--batch-size", type=int, default=1)
    parser.add_argument("--grad-accum", type=int, default=8)
    parser.add_argument("--lr", type=float, default=2e-4)
    parser.add_argument("--lora-r", type=int, default=16)
    parser.add_argument("--lora-alpha", type=int, default=32)
    parser.add_argument("--max-seq-len", type=int, default=2048)
    parser.add_argument("--dry-run", action="store_true", help="Validate JSONL dataset without GPU")
    args = parser.parse_args()
    run_qlora_training(args)


if __name__ == "__main__":
    main()

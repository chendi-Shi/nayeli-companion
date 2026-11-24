#!/usr/bin/env python3
"""Merge v13 SFT LoRA adapter into a standalone HF directory."""
from __future__ import annotations

import shutil
from pathlib import Path

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer

BASE = Path("/home/bysx/chat-llm/outputs/en-sft-intimate-v12-distilled-dpo-sweet-merged")
OUT_SFT = Path("/home/bysx/chat-llm/outputs/en-sft-intimate-v13-memory")
OUT = Path("/home/bysx/chat-llm/outputs/en-sft-intimate-v13-memory-merged")


def main() -> None:
    adapter = OUT_SFT / "adapter"
    if not adapter.is_dir():
        adapter = OUT_SFT / "final"
    if not adapter.is_dir():
        raise SystemExit(f"missing adapter at {adapter}")
    if OUT.exists():
        shutil.rmtree(OUT)
    tok = AutoTokenizer.from_pretrained(str(BASE), trust_remote_code=True)
    model = AutoModelForCausalLM.from_pretrained(str(BASE), dtype=torch.bfloat16, trust_remote_code=True)
    model = PeftModel.from_pretrained(model, str(adapter))
    merged = model.merge_and_unload()
    OUT.mkdir(parents=True)
    merged.save_pretrained(str(OUT))
    tok.save_pretrained(str(OUT))
    for p in list(BASE.glob("*.py")) + list(BASE.glob("persona_*.txt")) + list(BASE.glob("chat_template.jinja")):
        shutil.copy2(p, OUT / p.name)
    print("merged", OUT)


if __name__ == "__main__":
    main()

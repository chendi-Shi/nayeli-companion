#!/usr/bin/env python3
"""HuggingFace PEFT LoRA SFT：messages JSONL + MiniCPM chat_template + assistant-only loss。

数据格式（每行）：
  {"messages":[{"role":"system",...},{"role":"user",...},{"role":"assistant",...}]}

system 必须在 messages 里；用 apply_chat_template 拼接；labels 仅 assistant 可训。

用法（4090）：
  /home/bysx/chat-llm/.venv/bin/python train/run_hf_lora.py \\
    --data train/data/intimate_v4.jsonl \\
    --base /home/bysx/chat-llm/outputs/en-sft-v1b-merged \\
    --out /home/bysx/chat-llm/outputs/en-sft-intimate-v4-hf \\
    --epochs 2 --lr 1e-4 --bs 2 --gas 8 --max-len 1536 --r 16 --alpha 32

训前自检：
  python3 train/verify_sft_mask.py --base $BASE --data $DATA --n 2
"""
from __future__ import annotations

import argparse
import json
import math
import shutil
import sys
from pathlib import Path

import torch
from peft import LoraConfig, TaskType, get_peft_model
from torch.utils.data import Dataset
from transformers import (
    AutoModelForCausalLM,
    AutoTokenizer,
    Trainer,
    TrainingArguments,
)

_TRAIN = Path(__file__).resolve().parent
if str(_TRAIN) not in sys.path:
    sys.path.insert(0, str(_TRAIN))
from chat_sft_encode import encode_messages  # noqa: E402


class JsonlSFT(Dataset):
    def __init__(self, path: Path, tokenizer, max_len: int):
        self.rows = []
        skipped = 0
        no_system = 0
        for line in path.open(encoding="utf-8"):
            if not line.strip():
                continue
            rec = json.loads(line)
            msgs = rec.get("messages") or []
            if not any(m.get("role") == "system" for m in msgs):
                no_system += 1
            enc = encode_messages(tokenizer, msgs, max_len=max_len)
            if enc is None:
                skipped += 1
                continue
            self.rows.append({"input_ids": enc["input_ids"], "labels": enc["labels"]})
        print(
            f"[encode] kept={len(self.rows)} skipped={skipped} "
            f"no_system_rows={no_system} max_len={max_len} "
            f"(assistant-only via chat_template)",
            flush=True,
        )
        if not self.rows:
            raise RuntimeError("编码后 0 条可训练样本（检查 system 是否在 messages / chat template）")

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, i):
        return self.rows[i]


def collate(features, pad_id: int):
    max_len = max(len(f["input_ids"]) for f in features)
    input_ids, labels, attn = [], [], []
    for f in features:
        n = len(f["input_ids"])
        pad = max_len - n
        input_ids.append(f["input_ids"] + [pad_id] * pad)
        labels.append(f["labels"] + [-100] * pad)
        attn.append([1] * n + [0] * pad)
    return {
        "input_ids": torch.tensor(input_ids, dtype=torch.long),
        "attention_mask": torch.tensor(attn, dtype=torch.long),
        "labels": torch.tensor(labels, dtype=torch.long),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True, type=Path)
    ap.add_argument("--base", required=True)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--epochs", type=int, default=2)
    ap.add_argument("--lr", type=float, default=1e-4)
    ap.add_argument("--bs", type=int, default=2)
    ap.add_argument("--gas", type=int, default=8)
    ap.add_argument("--max-len", type=int, default=1536)
    ap.add_argument("--r", type=int, default=16)
    ap.add_argument("--alpha", type=int, default=32)
    ap.add_argument("--dropout", type=float, default=0.05)
    ap.add_argument("--warmup-ratio", type=float, default=0.03)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--log-every", type=int, default=10)
    a = ap.parse_args()

    if not a.data.is_file():
        raise SystemExit(f"数据不存在: {a.data}")
    if not Path(a.base).exists():
        raise SystemExit(f"基座不存在: {a.base}")

    out = a.out.expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    adapter = out / "adapter"
    adapter.mkdir(parents=True, exist_ok=True)

    tok = AutoTokenizer.from_pretrained(a.base, trust_remote_code=True)
    if tok.pad_token_id is None:
        tok.pad_token = tok.eos_token
    ds = JsonlSFT(a.data, tok, a.max_len)
    steps = max(1, math.ceil(len(ds) / (a.bs * a.gas)) * a.epochs)
    print(
        f"[run-hf] data={a.data} n={len(ds)} base={a.base}\n"
        f"[run-hf] out={out} steps≈{steps} bs={a.bs} gas={a.gas} lr={a.lr} r={a.r}/{a.alpha}",
        flush=True,
    )

    model = AutoModelForCausalLM.from_pretrained(
        a.base,
        trust_remote_code=True,
        torch_dtype=torch.bfloat16,
        device_map="auto",
    )
    model.config.use_cache = False
    if hasattr(model, "enable_input_require_grads"):
        model.enable_input_require_grads()

    targets = ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]
    # MiniCPM 等可能用不同名字；取交集
    named = {n.split(".")[-1] for n, _ in model.named_modules()}
    target_modules = [t for t in targets if t in named] or None
    lora = LoraConfig(
        task_type=TaskType.CAUSAL_LM,
        r=a.r,
        lora_alpha=a.alpha,
        lora_dropout=a.dropout,
        target_modules=target_modules,
        bias="none",
    )
    model = get_peft_model(model, lora)
    model.print_trainable_parameters()

    warmup_steps = max(10, int(round(steps * a.warmup_ratio)))
    # 兼容旧版 transformers：有的没有 warmup_ratio
    ta_kwargs = dict(
        output_dir=str(out / "hf_run"),
        num_train_epochs=a.epochs,
        per_device_train_batch_size=a.bs,
        gradient_accumulation_steps=a.gas,
        learning_rate=a.lr,
        logging_steps=a.log_every,
        save_strategy="epoch",
        bf16=True,
        fp16=False,
        optim="adamw_torch",
        lr_scheduler_type="cosine",
        report_to=[],
        seed=a.seed,
        remove_unused_columns=False,
        dataloader_pin_memory=True,
        gradient_checkpointing=True,
        warmup_steps=warmup_steps,
    )
    try:
        args = TrainingArguments(**ta_kwargs)
    except TypeError:
        ta_kwargs.pop("bf16", None)
        ta_kwargs.pop("optim", None)
        args = TrainingArguments(**ta_kwargs)

    trainer = Trainer(
        model=model,
        args=args,
        train_dataset=ds,
        data_collator=lambda feats: collate(feats, tok.pad_token_id),
    )
    trainer.train()
    model.save_pretrained(str(adapter))
    tok.save_pretrained(str(adapter))

    final = out / "final"
    if final.exists() or final.is_symlink():
        if final.is_dir() and not final.is_symlink():
            shutil.rmtree(final)
        else:
            final.unlink()
    try:
        final.symlink_to(adapter)
    except OSError:
        shutil.copytree(adapter, final)

    (out / "run_config.json").write_text(
        json.dumps(
            {
                "kind": "hf_peft_lora",
                "data": str(a.data.resolve()),
                "base": a.base,
                "n": len(ds),
                "epochs": a.epochs,
                "lr": a.lr,
                "bs": a.bs,
                "gas": a.gas,
                "max_len": a.max_len,
                "r": a.r,
                "alpha": a.alpha,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"[done-hf] adapter={adapter}", flush=True)


if __name__ == "__main__":
    main()

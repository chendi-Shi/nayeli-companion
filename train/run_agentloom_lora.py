#!/usr/bin/env python3
"""用 agentloom 的真实 LoRA SFT（training.lora.train_lora）训一个 adapter。

直接吃 prep_sft_mix.py 产出的 messages JSONL，不走 agentloom 的 Agent 协议 ingest
（那套 prompt 模板会毁掉伴侣人设 system）。

MiniCPM 需要 trust_remote_code，这里对 transformers 做一次 monkeypatch。

用法（4090）：
  export AGENTLOOM_ROOT=/home/bysx/agentloom
  python3 train/run_agentloom_lora.py \\
    --data train/data/intimate_v2.jsonl \\
    --base /home/bysx/chat-llm/outputs/en-sft-v1b-merged \\
    --out /home/bysx/chat-llm/outputs/en-sft-intimate-v2 \\
    --epochs 2 --lr 1e-4 --bs 2 --gas 8 --max-len 1024 --r 16 --alpha 32
"""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import sys
from pathlib import Path


def _ensure_agentloom(root: str | None) -> None:
    if root:
        src = Path(root).expanduser().resolve() / "src"
        if src.is_dir() and str(src) not in sys.path:
            sys.path.insert(0, str(src))
    try:
        import agentloom.training.lora  # noqa: F401
    except ImportError as exc:
        raise SystemExit(
            "找不到 agentloom。请先：\n"
            "  git clone git@github.com:chendi-Shi/agentloom.git /home/bysx/agentloom\n"
            "  pip install -e /home/bysx/agentloom\n"
            "  pip install -r /home/bysx/agentloom/requirements-train.txt\n"
            f"原始错误: {exc}"
        ) from exc


def _patch_trust_remote_code() -> None:
    """MiniCPM / 自定义 chat template 基座需要 trust_remote_code=True。"""
    from transformers import AutoModelForCausalLM, AutoTokenizer

    def _wrap(cls) -> None:
        orig = cls.from_pretrained.__func__

        @classmethod
        def from_pretrained(cls, *args, **kwargs):
            kwargs.setdefault("trust_remote_code", True)
            return orig(cls, *args, **kwargs)

        cls.from_pretrained = from_pretrained

    _wrap(AutoModelForCausalLM)
    _wrap(AutoTokenizer)


def _patch_encode_records() -> None:
    """用 chat_sft_encode：apply_chat_template + 多轮 assistant-only labels。

    MiniCPM 模板无 {% generation %}，不能依赖 TRL assistant_only_loss。
    """
    import agentloom.training.lora as lora_mod
    from pathlib import Path
    import sys as _sys

    _train = Path(__file__).resolve().parent
    if str(_train) not in _sys.path:
        _sys.path.insert(0, str(_train))
    from chat_sft_encode import encode_messages

    def encode_records(tokenizer, records, *, max_len: int = 1536):
        encoded = []
        skipped = 0
        for rec in records:
            messages = rec.get("messages") or []
            enc = encode_messages(tokenizer, messages, max_len=max_len)
            if enc is None:
                skipped += 1
                continue
            encoded.append(
                {
                    "input_ids": enc["input_ids"],
                    "labels": enc["labels"],
                    "uid": (rec.get("meta") or {}).get("uid"),
                }
            )
        print(
            f"[encode] kept={len(encoded)} skipped={skipped} max_len={max_len} "
            f"(chat_template assistant-only, multi-turn)",
            flush=True,
        )
        if not encoded:
            raise RuntimeError(
                f"编码后 0 条可训练样本（跳过 {skipped}）。"
                "检查 messages 是否含 system+assistant，以及 chat template。"
            )
        return encoded

    lora_mod.encode_records = encode_records


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True, type=Path)
    ap.add_argument("--base", required=True, help="基座模型目录（同源 en-sft-v1b-merged）")
    ap.add_argument("--out", required=True, type=Path, help="输出目录；adapter 写在 out/adapter")
    ap.add_argument("--agentloom-root", default=os.environ.get("AGENTLOOM_ROOT", ""))
    ap.add_argument("--epochs", type=int, default=2)
    ap.add_argument("--lr", type=float, default=1e-4)
    ap.add_argument("--bs", type=int, default=2)
    ap.add_argument("--gas", type=int, default=8)
    ap.add_argument("--max-len", type=int, default=1536)
    ap.add_argument("--r", type=int, default=16)
    ap.add_argument("--alpha", type=int, default=32)
    ap.add_argument("--dropout", type=float, default=0.05)
    ap.add_argument("--warmup-ratio", type=float, default=0.03)
    ap.add_argument("--max-steps", type=int, default=0)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--log-every", type=int, default=10)
    ap.add_argument("--load-in-4bit", action="store_true")
    ap.add_argument("--device", default="", help="强制设备，如 cuda / cpu（默认自动）")
    a = ap.parse_args()

    if not a.data.is_file():
        raise SystemExit(f"数据不存在: {a.data}")
    if not Path(a.base).exists():
        raise SystemExit(f"基座不存在: {a.base}")

    _ensure_agentloom(a.agentloom_root or None)
    if a.device:
        os.environ["AGENTLOOM_DEVICE"] = a.device

    n_lines = sum(1 for line in a.data.open(encoding="utf-8") if line.strip())
    steps_per_epoch = max(1, math.ceil(n_lines / (a.bs * a.gas)))
    total_steps = steps_per_epoch * a.epochs
    if a.max_steps:
        total_steps = min(total_steps, a.max_steps)
    warmup = max(10, int(round(total_steps * a.warmup_ratio)))

    out = a.out.expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    # 方便下游：把最终 adapter 也链到 out/final（与旧 train_gf_lora 习惯对齐）
    cfg = {
        "epochs": a.epochs,
        "lr": a.lr,
        "batch_size": a.bs,
        "grad_accum": a.gas,
        "max_len": a.max_len,
        "lora_r": a.r,
        "lora_alpha": a.alpha,
        "lora_dropout": a.dropout,
        "warmup": warmup,
        "max_steps": a.max_steps,
        "load_in_4bit": a.load_in_4bit,
        "seed": a.seed,
        "log_every": a.log_every,
    }
    (out / "run_config.json").write_text(
        json.dumps(
            {
                "data": str(a.data.resolve()),
                "base": a.base,
                "n_lines": n_lines,
                "est_steps": total_steps,
                "config": cfg,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(
        f"[run] data={a.data} n={n_lines} base={a.base}\n"
        f"[run] out={out} steps≈{total_steps} warmup={warmup} "
        f"bs={a.bs} gas={a.gas} lr={a.lr} r={a.r}/{a.alpha}",
        flush=True,
    )

    _patch_trust_remote_code()
    _patch_encode_records()
    from agentloom.training.lora import train_lora

    log_path = out / "train.log"

    def log(line: str) -> None:
        print(line, flush=True)
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(line.rstrip() + "\n")

    meta = train_lora(
        base_model=a.base,
        data_path=a.data,
        out_dir=out,
        config=cfg,
        log=log,
    )

    adapter = out / "adapter"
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

    print(
        f"[done] steps={meta.get('steps')} last_loss={meta.get('last_loss')} "
        f"seconds={meta.get('seconds')} adapter={adapter}",
        flush=True,
    )


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Add trainable_params to finish_external_job + CLI; backfill empty ckpt meta."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

ROOT = Path("/home/bysx/agentloom/src/agentloom")


def patch_jobs() -> None:
    path = ROOT / "training" / "jobs.py"
    text = path.read_text(encoding="utf-8")
    if "trainable_params: int = 0" in text and "int(trainable_params)" in text:
        print("jobs.py already accepts trainable_params")
        return

    old_sig = """    train_samples: int = 0,
    train_hash: str = "",
    note: str = "",
    metrics: dict[str, Any] | None = None,
    fail: bool = False,
    error: str = "",
) -> dict[str, Any]:
    \"\"\"外部训练完成：注册 checkpoint（或标记失败），不跑平台训练线程。\"\"\"
"""
    new_sig = """    train_samples: int = 0,
    trainable_params: int = 0,
    train_hash: str = "",
    note: str = "",
    metrics: dict[str, Any] | None = None,
    fail: bool = False,
    error: str = "",
) -> dict[str, Any]:
    \"\"\"外部训练完成：注册 checkpoint（或标记失败），不跑平台训练线程。\"\"\"
"""
    if old_sig not in text:
        raise SystemExit("jobs.py signature block not found")
    text = text.replace(old_sig, new_sig, 1)

    old_meta = """    meta: dict[str, Any] = {
        "steps": int(steps),
        "last_loss": loss,
        "first_loss": loss,
        "mean_last10": loss,
        "adapter_bytes": size,
        "external": True,
        **(metrics or {}),
    }
    cfg = job.get("config") or {}
    note_text = note or f"external LoRA steps={steps} loss={loss}"
    conn.execute(
        "INSERT INTO checkpoints (id, job_id, base_model, adapter_path, params, train_samples, train_hash,"
        " sha256, metrics, note, created_at, adapter_uri, project_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            ckpt_id,
            job_id,
            job["base_model"],
            str(adapter_path),
            int(meta.get("trainable_params") or 0),
            int(train_samples),
"""
    new_meta = """    meta: dict[str, Any] = {
        "steps": int(steps),
        "last_loss": loss,
        "first_loss": loss,
        "mean_last10": loss,
        "adapter_bytes": size,
        "external": True,
        "trainable_params": int(trainable_params or 0),
        **(metrics or {}),
    }
    # metrics 里若带了更大的 trainable_params，以显式参数优先，其次 metrics
    if not meta.get("trainable_params") and metrics and metrics.get("trainable_params"):
        meta["trainable_params"] = int(metrics["trainable_params"])
    if trainable_params:
        meta["trainable_params"] = int(trainable_params)
    cfg = job.get("config") or {}
    note_text = note or f"external LoRA steps={steps} loss={loss}"
    conn.execute(
        "INSERT INTO checkpoints (id, job_id, base_model, adapter_path, params, train_samples, train_hash,"
        " sha256, metrics, note, created_at, adapter_uri, project_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            ckpt_id,
            job_id,
            job["base_model"],
            str(adapter_path),
            int(meta.get("trainable_params") or trainable_params or 0),
            int(train_samples),
"""
    if old_meta not in text:
        raise SystemExit("jobs.py meta/insert block not found")
    text = text.replace(old_meta, new_meta, 1)
    path.write_text(text, encoding="utf-8")
    print("patched jobs.py")


def patch_cli() -> None:
    path = ROOT / "cli.py"
    text = path.read_text(encoding="utf-8")
    changed = False

    if "trainable_params=int(getattr(args, \"trainable_params\", 0) or 0)," not in text:
        old = """            train_samples=int(args.train_samples or 0),
            train_hash=args.train_hash or "",
"""
        new = """            train_samples=int(args.train_samples or 0),
            trainable_params=int(getattr(args, "trainable_params", 0) or 0),
            train_hash=args.train_hash or "",
"""
        if old not in text:
            raise SystemExit("cli.py finish call block not found")
        text = text.replace(old, new, 1)
        changed = True

    if 'p_tfin.add_argument("--trainable-params"' not in text:
        old = """    p_tfin.add_argument("--train-samples", type=int, default=0)
    p_tfin.add_argument("--train-hash", default="")
"""
        new = """    p_tfin.add_argument("--train-samples", type=int, default=0)
    p_tfin.add_argument("--trainable-params", type=int, default=0, help="可训练参数量，写入 checkpoint.params")
    p_tfin.add_argument("--train-hash", default="")
"""
        if old not in text:
            raise SystemExit("cli.py finish args block not found")
        text = text.replace(old, new, 1)
        changed = True

    if changed:
        path.write_text(text, encoding="utf-8")
        print("patched cli.py")
    else:
        print("cli.py already has trainable_params")


def backfill() -> None:
    os.environ.setdefault(
        "AGENTLOOM_DB",
        "postgresql://agentloom:agentloom_pg_2026@127.0.0.1:5432/agentloom_prod",
    )
    # load user env if present
    env_path = Path.home() / ".agentloom.env"
    if env_path.is_file():
        for line in env_path.read_text().splitlines():
            if line.startswith("AGENTLOOM_DB="):
                os.environ["AGENTLOOM_DB"] = line.split("=", 1)[1].strip().strip('"').strip("'")

    meta_path = Path("/home/bysx/chat-llm/outputs/en-sft-intimate-v4-agentloom/train_meta.json")
    meta = json.loads(meta_path.read_text()) if meta_path.is_file() else {}
    trainable = int(meta.get("trainable_params") or meta.get("params") or 0)
    samples = int(meta.get("samples") or 0)
    if not samples:
        data = Path("/home/bysx/nayeli-work/train/data/intimate_v4.jsonl")
        if data.is_file():
            samples = sum(1 for line in data.open() if line.strip())
    print(f"from train_meta: trainable={trainable} samples={samples} meta_keys={list(meta)[:20]}")

    # fallback: count from known BFCL-ish adapters if needed
    if not trainable:
        # peek adapter_config / estimate from other completed ckpts of same base? use 0 then try peft
        try:
            from peft import PeftModel
            from transformers import AutoModelForCausalLM
            import torch

            base = "/home/bysx/chat-llm/outputs/en-sft-v1b-merged"
            adapter = "/home/bysx/chat-llm/outputs/en-sft-intimate-v4-agentloom/final"
            # too heavy — skip; read lora_state or README
        except Exception:
            pass
        # from earlier BFCL job same r=16 on 1.5B-ish: 2179072; for intimate base may differ
        # try train.log
        log = Path("/home/bysx/chat-llm/outputs/en-sft-intimate-v4-agentloom/train.log")
        if log.is_file():
            m = re.search(r"trainable[^\d]*([\d,]+)", log.read_text(), re.I)
            if m:
                trainable = int(m.group(1).replace(",", ""))
                print(f"from train.log trainable={trainable}")

    from agentloom import db

    conn = db.open_db()
    updates = [
        # real intimate v4
        ("ckpt_9a7086dcd018", trainable, samples),
        # fake verify: keep samples=100, still need params if we know; leave 0 or set tiny
        ("ckpt_030ec755fbb7", 0, 100),
    ]
    for ckpt_id, params, n in updates:
        row = conn.execute("SELECT * FROM checkpoints WHERE id = ?", (ckpt_id,)).fetchone()
        if not row:
            print(f"missing {ckpt_id}")
            continue
        item = dict(row)
        metrics = db.loads(item.get("metrics"), {})
        if params:
            metrics["trainable_params"] = params
        if n:
            metrics.setdefault("train_samples", n)
        conn.execute(
            "UPDATE checkpoints SET params = ?, train_samples = ?, metrics = ? WHERE id = ?",
            (int(params or item.get("params") or 0), int(n or item.get("train_samples") or 0), db.dumps(metrics), ckpt_id),
        )
        print(f"updated {ckpt_id} params={params} samples={n}")
    conn.commit()
    # show
    for ckpt_id, _, _ in updates:
        row = conn.execute("SELECT id, params, train_samples FROM checkpoints WHERE id = ?", (ckpt_id,)).fetchone()
        if row:
            print("verify", dict(row))
    conn.close()


def main() -> None:
    patch_jobs()
    patch_cli()
    backfill()
    print("DONE")


if __name__ == "__main__":
    main()

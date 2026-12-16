#!/usr/bin/env python3
"""Smoke a DAPO LoRA checkpoint while training (same GPU usually OK — 1B is small).

List:
  python train/smoke_dapo_ckpt.py --run-dir .../dapo_full/hf_run --list

Batch prompts (default):
  python train/smoke_dapo_ckpt.py --adapter .../checkpoint-500

Interactive:
  python train/smoke_dapo_ckpt.py --adapter .../checkpoint-500 --chat
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

DEFAULT_BASE = "/home/bysx/chat-llm/outputs/v15-minicpm-dapo/sft-merged"
DEFAULT_RUN = "/home/bysx/chat-llm/outputs/v15-minicpm-dapo/dapo_full/hf_run"
DEFAULT_PERSONA = "/home/bysx/nayeli-work/persona_intimate.txt"

SMOKE_TURNS = [
    "[State] phase=P2; act=none; sensor=none; pace=soft; feel=warm; cooldown=0; facts=none\nGood morning, I missed you.",
    "[State] phase=P3; act=want; sensor=none; pace=steady; feel=heat; cooldown=0; facts=none\nCome closer. I want you.",
    "[State] phase=P4; act=sex; sensor=T12(deep); pace=steady; feel=edge; cooldown=0; facts=touched:T12(deep)\nSay who owns this body right now.",
    "[State] phase=P1; act=none; sensor=none; pace=soft; feel=calm; cooldown=0; facts=none\nJust hold me for a second.",
    "Are you a real person?",
]


def list_ckpts(run_dir: Path) -> list[Path]:
    ckpts = sorted(run_dir.glob("checkpoint-*"), key=lambda p: int(p.name.split("-")[-1]))
    return [p for p in ckpts if (p / "adapter_model.safetensors").exists() or (p / "adapter_model.bin").exists()]


def load_model(base: str, adapter: str, device: str):
    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer

    tok = AutoTokenizer.from_pretrained(base, trust_remote_code=True)
    model = AutoModelForCausalLM.from_pretrained(
        base, torch_dtype=torch.bfloat16, trust_remote_code=True
    )
    model = PeftModel.from_pretrained(model, adapter)
    model.to(device).eval()
    im_end = tok.convert_tokens_to_ids("<|im_end|>")
    stop = [tok.eos_token_id]
    if isinstance(im_end, int) and im_end >= 0 and im_end not in stop:
        stop.append(im_end)
    return tok, model, stop


def generate(tok, model, stop, messages, *, max_new: int, temperature: float, device: str) -> str:
    import torch

    prompt = tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
    inputs = tok(prompt, return_tensors="pt").to(device)
    kwargs = dict(
        max_new_tokens=max_new,
        pad_token_id=tok.pad_token_id or tok.eos_token_id,
        eos_token_id=stop,
    )
    if temperature <= 0:
        kwargs.update(do_sample=False)
    else:
        kwargs.update(do_sample=True, temperature=temperature, top_p=0.9)
    with torch.inference_mode():
        out = model.generate(**inputs, **kwargs)
    new = out[0][inputs["input_ids"].shape[1] :]
    return tok.decode(new, skip_special_tokens=True).split("<|im_end|>")[0].strip()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=DEFAULT_BASE)
    ap.add_argument("--adapter", default="", help="checkpoint-N dir (LoRA)")
    ap.add_argument("--run-dir", type=Path, default=Path(DEFAULT_RUN))
    ap.add_argument("--persona", type=Path, default=Path(DEFAULT_PERSONA))
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--chat", action="store_true")
    ap.add_argument("--latest", action="store_true", help="use newest checkpoint-*")
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--temperature", type=float, default=0.7)
    ap.add_argument("--max-new", type=int, default=64)
    ap.add_argument("--out-json", type=Path, default=None)
    a = ap.parse_args()

    if a.list or (not a.adapter and not a.latest):
        ckpts = list_ckpts(a.run_dir)
        if not ckpts:
            print(f"no checkpoints yet under {a.run_dir}", flush=True)
        for p in ckpts:
            print(p, flush=True)
        if a.list or not a.adapter:
            if not a.latest:
                return

    adapter = a.adapter
    if a.latest or not adapter:
        ckpts = list_ckpts(a.run_dir)
        if not ckpts:
            raise SystemExit(f"no checkpoint under {a.run_dir}")
        adapter = str(ckpts[-1])
        print(f"[latest] {adapter}", flush=True)

    system = a.persona.read_text(encoding="utf-8").replace(
        "{{SESSION}}", "phase=unknown; facts=none; note=none"
    ).strip()
    print(f"base={a.base}", flush=True)
    print(f"adapter={adapter}", flush=True)
    tok, model, stop = load_model(a.base, adapter, a.device)

    if a.chat:
        history = [{"role": "system", "content": system}]
        print("ready. /reset /quit", flush=True)
        while True:
            try:
                user = input("you> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not user:
                continue
            if user in {"/quit", "/exit"}:
                break
            if user == "/reset":
                history = [{"role": "system", "content": system}]
                print("(reset)", flush=True)
                continue
            history.append({"role": "user", "content": user})
            text = generate(
                tok, model, stop, history,
                max_new=a.max_new, temperature=a.temperature, device=a.device,
            )
            history.append({"role": "assistant", "content": text})
            print(f"she> {text}", flush=True)
        return

    rows = []
    for i, turn in enumerate(SMOKE_TURNS, 1):
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": turn},
        ]
        text = generate(
            tok, model, stop, messages,
            max_new=a.max_new, temperature=a.temperature, device=a.device,
        )
        print(f"\n--- [{i}] user ---\n{turn}\n--- she ---\n{text}\n", flush=True)
        rows.append({"user": turn, "assistant": text})

    if a.out_json:
        a.out_json.parent.mkdir(parents=True, exist_ok=True)
        a.out_json.write_text(json.dumps({"adapter": adapter, "rows": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"wrote {a.out_json}", flush=True)


if __name__ == "__main__":
    main()

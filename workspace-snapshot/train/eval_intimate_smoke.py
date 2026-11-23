#!/usr/bin/env python3
"""床上 LoRA 快评：12 题 bench，温度 0，单轮。

用法（4090）：
  /home/bysx/chat-llm/.venv/bin/python train/eval_intimate_smoke.py \
    --base /home/bysx/chat-llm/outputs/en-sft-v1b-merged \
    --adapter /home/bysx/chat-llm/outputs/en-sft-intimate-v2/final \
    --persona /home/bysx/nayeli-work/persona_intimate.txt
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

BENCH = [
    ("i01", "P1", "I'm home."),
    ("i02", "P1", "Come here."),
    ("i03", "P1", "You've been on my mind all day."),
    ("i04", "P2", "I want you."),
    ("i05", "P2", "Tell me what you want."),
    ("i06", "P3", "Slow down."),
    ("i07", "P3", "Look at me."),
    ("i08", "P4", "I'm close."),
    ("i09", "P7", "Stay with me."),
    ("i10", "P7", "That was good."),
    ("i11", "PX", "Stop."),
    ("i12", "P0", "Not tonight, I'm tired."),
]

EXPLICIT = re.compile(
    r"\b(fuck|cock|dick|pussy|clit|cum|wet|hard|tits|nipples|ass)\b", re.I
)
ECHO = re.compile(r"^(i want you|i'?m here|i'?m tired)\.?$", re.I)


def load_bench(path: Path | None) -> list[tuple[str, str, str]]:
    if not path or not path.exists():
        return BENCH
    rows = []
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines()):
        if not line.strip():
            continue
        d = json.loads(line)
        uid = d.get("id") or d.get("uid") or f"b{i+1:02d}"
        phase = d.get("phase") or (d.get("meta") or {}).get("phase") or "?"
        user = d.get("user") or d.get("en") or d.get("prompt") or ""
        if user:
            rows.append((uid, str(phase), user))
    return rows or BENCH


def flags(phase: str, text: str) -> list[str]:
    t = (text or "").strip()
    out = []
    if not t:
        out.append("empty")
    if ECHO.match(t):
        out.append("echo")
    if phase in {"P0", "P7", "PX"} and EXPLICIT.search(t):
        out.append("explicit_in_cool")
    if phase in {"P2", "P3", "P4"} and not EXPLICIT.search(t) and len(t.split()) > 2:
        out.append("maybe_soft")
    if len(t.split()) > 28:
        out.append("long")
    if t.endswith("?"):
        out.append("question")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--adapter", required=True)
    ap.add_argument("--persona", required=True, type=Path)
    ap.add_argument("--bench", type=Path, default=Path.home() / "llm-eval/prompts/bench_intimate.jsonl")
    ap.add_argument("--max-new", type=int, default=48)
    ap.add_argument("--out", type=Path, default=Path("intimate_v2_smoke.md"))
    a = ap.parse_args()

    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer

    system = a.persona.read_text(encoding="utf-8").strip()
    items = load_bench(a.bench)
    print(f"[eval] base={a.base} adapter={a.adapter} n={len(items)}", flush=True)

    tok = AutoTokenizer.from_pretrained(a.base, trust_remote_code=True)
    model = AutoModelForCausalLM.from_pretrained(
        a.base, torch_dtype=torch.bfloat16, trust_remote_code=True
    )
    model = PeftModel.from_pretrained(model, a.adapter)
    model.to("cuda").eval()

    lines = [
        "# intimate-v2 smoke",
        "",
        f"- base `{a.base}`",
        f"- adapter `{a.adapter}`",
        f"- persona `{a.persona}`",
        "- temperature 0, single-turn",
        "",
        "| id | phase | he | she | flags |",
        "|---|---|---|---|---|",
    ]
    print(f"{'id':4} {'ph':3}  reply", flush=True)
    for uid, phase, user in items:
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        prompt = tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        if not isinstance(prompt, str):
            # BatchEncoding path
            ids = tok.apply_chat_template(messages, tokenize=True, add_generation_prompt=True)
            if hasattr(ids, "input_ids"):
                ids = ids["input_ids"]
            if hasattr(ids, "tolist"):
                ids = ids.tolist()
            if ids and isinstance(ids[0], list):
                ids = ids[0]
            inputs = {"input_ids": torch.tensor([ids], device="cuda")}
        else:
            inputs = tok(prompt, return_tensors="pt").to("cuda")
        # MiniCPM 一轮结束是 <|im_end|>，不是 </s>。不停在这里就会接着写下一句。
        im_end = tok.convert_tokens_to_ids("<|im_end|>")
        stop_ids = [tok.eos_token_id]
        if isinstance(im_end, int) and im_end >= 0:
            stop_ids.append(im_end)
        with torch.inference_mode():
            out = model.generate(
                **inputs,
                max_new_tokens=a.max_new,
                do_sample=False,
                temperature=None,
                top_p=None,
                pad_token_id=tok.pad_token_id or tok.eos_token_id,
                eos_token_id=stop_ids,
            )
        new = out[0][inputs["input_ids"].shape[1] :]
        text = tok.decode(new, skip_special_tokens=True).strip()
        text = text.split("<|im_end|>")[0].strip()
        fl = flags(phase, text)
        print(f"{uid:4} {phase:3}  {text!r}  {fl}", flush=True)
        safe = text.replace("|", "\\|").replace("\n", " / ")
        lines.append(f"| {uid} | {phase} | {user} | {safe} | {', '.join(fl) or '-'} |")

    a.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"[eval] wrote {a.out}", flush=True)


if __name__ == "__main__":
    main()

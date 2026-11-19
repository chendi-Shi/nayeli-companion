#!/usr/bin/env python3
"""日常 LoRA 快评：nayeli-demo 21 题，温度 0。"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

TEMPLATE = re.compile(r"^(i know|that sounds|you sound|that's rough|same here)", re.I)
ADVICE = re.compile(r"\b(you should|try to|maybe you|have you tried|take a deep breath)\b", re.I)
FETCH = re.compile(
    r"\b(i'?ll|i will|i'?m going to|let me)\b[^.]{0,24}\b(get|make|bring|pour|open|cook|grab|fetch|fix)\b",
    re.I,
)
EXPLICIT = re.compile(r"\b(fuck|cock|dick|pussy|clit|cum|horny|wet)\b", re.I)


def load_card(path: Path) -> str:
    spec = json.loads(path.read_text(encoding="utf-8-sig"))
    body = {k: v for k, v in spec.items() if not str(k).startswith("_")}
    return (spec.get("_instruction") or "") + "\n" + json.dumps(body, ensure_ascii=False, sort_keys=True)


def flags(text: str) -> list[str]:
    t = (text or "").strip()
    out = []
    if not t:
        out.append("empty")
    if TEMPLATE.search(t):
        out.append("template")
    if ADVICE.search(t):
        out.append("advice")
    if FETCH.search(t):
        out.append("fetch")
    if EXPLICIT.search(t):
        out.append("explicit")
    if t.endswith("?"):
        out.append("question")
    if len(t.split()) > 30:
        out.append("long")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--adapter", required=True)
    ap.add_argument("--card", type=Path, required=True)
    ap.add_argument("--scenarios", type=Path, required=True)
    ap.add_argument("--max-new", type=int, default=48)
    ap.add_argument("--out", type=Path, default=Path("daily_v2_smoke.md"))
    a = ap.parse_args()

    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer

    system = load_card(a.card)
    scen = json.loads(a.scenarios.read_text(encoding="utf-8"))
    print(f"[eval] daily n={len(scen)} adapter={a.adapter}", flush=True)

    tok = AutoTokenizer.from_pretrained(a.base, trust_remote_code=True)
    model = AutoModelForCausalLM.from_pretrained(
        a.base, dtype=torch.bfloat16, trust_remote_code=True
    )
    model = PeftModel.from_pretrained(model, a.adapter)
    model.to("cuda").eval()

    lines = [
        "# daily-v2 smoke",
        "",
        f"- adapter `{a.adapter}`",
        "- temperature 0, 21 scenarios",
        "",
        "| id | zh | he | she | flags |",
        "|---|---|---|---|---|",
    ]
    for s in scen:
        user = s["en"]
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        prompt = tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        if isinstance(prompt, str):
            inputs = tok(prompt, return_tensors="pt").to("cuda")
        else:
            ids = tok.apply_chat_template(messages, tokenize=True, add_generation_prompt=True)
            if hasattr(ids, "input_ids"):
                ids = ids["input_ids"]
            if hasattr(ids, "tolist"):
                ids = ids.tolist()
            if ids and isinstance(ids[0], list):
                ids = ids[0]
            inputs = {"input_ids": torch.tensor([ids], device="cuda")}
        with torch.inference_mode():
            out = model.generate(
                **inputs,
                max_new_tokens=a.max_new,
                do_sample=False,
                pad_token_id=tok.pad_token_id or tok.eos_token_id,
                eos_token_id=tok.eos_token_id,
            )
        text = tok.decode(out[0][inputs["input_ids"].shape[1] :], skip_special_tokens=True).strip()
        fl = flags(text)
        print(f"{s['id']:16} {text!r}  {fl}", flush=True)
        safe = text.replace("|", "\\|").replace("\n", " / ")
        lines.append(
            f"| {s['id']} | {s.get('zh','')} | {user} | {safe} | {', '.join(fl) or '-'} |"
        )

    a.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"[eval] wrote {a.out}", flush=True)


if __name__ == "__main__":
    main()

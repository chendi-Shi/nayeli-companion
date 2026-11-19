#!/usr/bin/env python3
"""Core check: print apply_chat_template text and confirm loss is on assistant only.

用法：
  python3 train/verify_sft_mask.py \\
    --base /path/to/MiniCPM5-1B-or-merged \\
    --data train/data/intimate_v4.jsonl \\
    --n 2
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from chat_sft_encode import mask_report  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", required=True, help="MiniCPM checkpoint with chat_template")
    ap.add_argument("--data", type=Path, help="messages JSONL；不传则用内置样例")
    ap.add_argument("--n", type=int, default=2)
    ap.add_argument("--max-len", type=int, default=2048)
    a = ap.parse_args()

    from transformers import AutoTokenizer

    tok = AutoTokenizer.from_pretrained(a.base, trust_remote_code=True)
    tpl = tok.chat_template or ""
    print(f"[tpl] len={len(tpl)} has_{'{% generation %}'}= {'{% generation %}' in tpl}")
    if "{% generation %}" not in tpl:
        print("[tpl] WARN: no {% generation %} → do NOT use TRL assistant_only_loss; use chat_sft_encode.py")

    samples: list[list[dict]] = []
    if a.data and a.data.is_file():
        for line in a.data.open(encoding="utf-8"):
            if not line.strip():
                continue
            msgs = json.loads(line).get("messages") or []
            if msgs:
                samples.append(msgs)
            if len(samples) >= a.n:
                break
    else:
        samples = [
            [
                {"role": "system", "content": "You are Nayeli, his girlfriend. Warm, short English."},
                {"role": "user", "content": "Today overtime until now, so tired."},
                {"role": "assistant", "content": "That late? Rest a second — did you eat? I'm here."},
            ],
            [
                {"role": "system", "content": "You are Nayeli, his girlfriend. Warm, short English."},
                {"role": "user", "content": "I'm not happy today."},
                {"role": "assistant", "content": "What happened? Want to tell me?"},
                {"role": "user", "content": "Boss killed my plan."},
                {"role": "assistant", "content": "After all that work — rough. Full reject, or just changes?"},
            ],
        ]

    ok_all = True
    for i, msgs in enumerate(samples):
        roles = [m.get("role") for m in msgs]
        print(f"\n===== sample {i} roles={roles} =====")
        rep = mask_report(tok, msgs, max_len=a.max_len)
        print(rep["text"][:1200])
        if not rep.get("ok"):
            ok_all = False
            print("FAIL", rep.get("error"))
            continue
        print(
            f"system_in_text={rep['system_in_text']} "
            f"tokens={rep['n_tokens']} train={rep['n_train_tokens']} "
            f"loss_ratio={rep['loss_ratio']}"
        )
        for sp in rep["spans"]:
            flag = "LOSS" if sp["loss_tokens"] else "mask"
            print(f"  [{flag}] {sp['role']}: tokens={sp['tokens']} loss={sp['loss_tokens']}")
            if sp["role"] in {"system", "user"} and sp["loss_tokens"] > 0:
                ok_all = False
                print("  !! system/user should be -100")
            if sp["role"] == "assistant" and sp["loss_tokens"] == 0:
                ok_all = False
                print("  !! assistant should have loss tokens")
    raise SystemExit(0 if ok_all else 2)


if __name__ == "__main__":
    main()

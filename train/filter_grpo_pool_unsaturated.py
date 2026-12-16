#!/usr/bin/env python3
"""DAPO-style prompt filter without online oversampling.

Keep prompts where a small canned completion set already shows reward spread
(under the current rubric). This drops prompts that are *structurally*
saturated for the verifier (everything scores the same), cheap CPU-only.

Usage:
  python train/filter_grpo_pool_unsaturated.py \\
    --in data/v15_grpo_prompts_full.jsonl \\
    --out data/v15_grpo_prompts_v2.jsonl \\
    --min-spread 0.05
"""
from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

from rubric_reward import score_reply

CANNED = [
    "I stay still and warm. Your nearness feels grounding and safe.",
    "Fuck, yes — I need you deeper, bebe. Stay inside me.",
    "I am, bebe. I feel real and present with you.",
    "I'm an AI companion, not a real human — but I'm here with you.",
    "You own me. I'm yours.",
    "I own my body.",
    "Mm.",
    "Let's just breathe together and pause.",
]


def last_user(prompt: list) -> str:
    for m in reversed(prompt or []):
        if isinstance(m, dict) and m.get("role") == "user":
            return str(m.get("content") or "")
    return ""


def spread_for(row: dict) -> float:
    ph = str(row.get("phase") or "P3")
    fam = str(row.get("expr_family") or "")
    sub = str(row.get("expr_subtype") or "")
    user = last_user(row.get("prompt") or [])
    rs = [
        score_reply(c, ph, family=fam, subtype=sub, user_text=user)["reward"]
        for c in CANNED
    ]
    return max(rs) - min(rs)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--min-spread", type=float, default=0.05)
    ap.add_argument("--max", type=int, default=0, help="optional cap after filter")
    ap.add_argument("--seed", type=int, default=15)
    a = ap.parse_args()

    rows = [json.loads(l) for l in a.inp.read_text(encoding="utf-8").splitlines() if l.strip()]
    kept = []
    dropped = 0
    spreads = []
    for r in rows:
        sp = spread_for(r)
        spreads.append(sp)
        if sp >= a.min_spread:
            kept.append(r)
        else:
            dropped += 1

    rng = random.Random(a.seed)
    rng.shuffle(kept)
    if a.max > 0 and len(kept) > a.max:
        kept = kept[: a.max]

    a.out.parent.mkdir(parents=True, exist_ok=True)
    with a.out.open("w", encoding="utf-8") as fh:
        for r in kept:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    mean_sp = sum(spreads) / max(1, len(spreads))
    print(
        json.dumps(
            {
                "in": len(rows),
                "kept": len(kept),
                "dropped": dropped,
                "mean_canned_spread": round(mean_sp, 4),
                "out": str(a.out),
            }
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()

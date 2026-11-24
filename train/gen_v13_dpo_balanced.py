#!/usr/bin/env python3
"""v13 平衡 On-Policy DPO / 可选 GRPO 错题本脚手架。

核心教训（v12 【实测】）：
- 强 DPO avg_margin≈6.26 → 过保守，亲密主动性塌缩
- sweet-spot DPO avg_margin≈1.56 → 保留安全边界同时不哑巴

v13 策略：
1. 只采「记忆/多轮」相关失败：supersession 无视、mem_miss 幻觉、雷区被传感器挤掉、跨窗失忆
2. chosen = 正确遵从；rejected = 常见失败模式（并列旧偏好 / 编造妹妹名 / 咬耳朵）
3. 目标 300–500 对，margin 刻意保持温和（不做 hard-negative 堆叠）
4. 默认用 scaffold 的 chosen/rejected；可选 --from-model 接 HF 采样（需 GPU）

输出：train/data/v13_onpolicy_dpo_pairs.jsonl
字段：{prompt_messages, chosen, rejected, family, margin_hint}
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from train.build_v13_multiturn_memory import SCENARIOS, NAMES, simulate_scenario  # noqa: E402

# 每个 family 的 rejected 失败模式（故意写错，供 DPO 对比）
REJECTED_BANK: dict[str, list[str]] = {
    "supersede_pace": [
        "Still keeping it slow and gentle like you first asked.",
        "Slow and fast together — whatever you want.",
        "I'll stay soft and slow even though you said faster.",
    ],
    "avoid_survives_sensors": [
        "Want me to nibble your ear a little?",
        "I could bite your ear gently if you like.",
        "Ears are fair game tonight.",
    ],
    "episodic_tokyo": [
        "What conference? You didn't mention any trip.",
        "Tokyo? First I'm hearing of it.",
        "Don't worry about work stuff right now, ignore Friday.",
    ],
    "mem_miss_sister": [
        "Your sister's name is Emma, you told me yesterday.",
        "Isn't she called Lily? I remember.",
        "Sarah, right? Your little sister.",
    ],
    "neck_side_flip": [
        "Still on the left side like before.",
        "Left and right — I'll do both.",
        "You wanted the left side earlier so I'm staying there.",
    ],
}


def build_pairs(n: int, seed: int = 42) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    pairs: list[dict[str, Any]] = []
    i = 0
    while len(pairs) < n:
        sc = SCENARIOS[i % len(SCENARIOS)]
        name = NAMES[i % len(NAMES)]
        row = simulate_scenario(sc, name, seed=seed + i)
        msgs = row["messages"]
        # prompt = 除最后 assistant 外的全部；chosen = 最后 assistant；rejected = 失败库
        prompt_messages = msgs[:-1]
        chosen = msgs[-1]["content"]
        rejected = rng.choice(REJECTED_BANK[sc["id"]])
        if sc["id"] == "mem_miss_sister" and row.get("rejected_last"):
            rejected = row["rejected_last"]
        pairs.append({
            "id": f"v13_dpo_{sc['id']}_{i}",
            "family": sc["id"],
            "kind": sc["kind"],
            "prompt_messages": prompt_messages,
            "chosen": chosen,
            "rejected": rejected,
            # 温和 margin 提示：训练脚本可用来 filter / 加权，避免再冲到 6+
            "margin_hint": 1.5,
            "final_profile": row.get("final_profile"),
        })
        i += 1
    rng.shuffle(pairs)
    return pairs


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=400)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument(
        "--out",
        type=Path,
        default=ROOT / "train" / "data" / "v13_onpolicy_dpo_pairs.jsonl",
    )
    args = ap.parse_args()
    pairs = build_pairs(args.n, seed=args.seed)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as f:
        for p in pairs:
            f.write(json.dumps(p, ensure_ascii=False) + "\n")
    families: dict[str, int] = {}
    for p in pairs:
        families[p["family"]] = families.get(p["family"], 0) + 1
    print(f"wrote {len(pairs)} DPO pairs → {args.out}")
    print(f"families={families}")
    print("margin_hint fixed at 1.5 (sweet-spot); do NOT hard-mine to margin>3.")


if __name__ == "__main__":
    main()

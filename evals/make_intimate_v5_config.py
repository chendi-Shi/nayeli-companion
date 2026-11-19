#!/usr/bin/env python3
"""在 4090 上生成只测最新床上模型（intimate-v5）的 evalkit 配置。

- 题集：prompts/bench_intimate.jsonl（12 题，P0–PX）
- 人设：prompts/persona_intimate.txt
- 模型：仅 intimate-v5（合并 HF 权重，greedy）
- 判官：沿用 configs/minimax-intimate.json 里的 MiniMax 与 DeepSeek 两个判官定义；
        密钥仍是 ${MINIMAX_API_KEY} / ${DEEPSEEK_API_KEY}，由 evalkit 从 ~/llm-eval/.env 读取，不写入文件。

用法（在 4090 的 ~/llm-eval 下）：
  python3 make_intimate_v5_config.py  # 写出 configs/intimate-v5-only.json
"""
import json
from pathlib import Path

ROOT = Path.home() / "llm-eval"
src = json.loads((ROOT / "configs/minimax-intimate.json").read_text(encoding="utf-8"))

# MiniMax-Text-01 已下线（API 返回 2069），暂只用 DeepSeek；换 MiniMax 需先确认可用模型名。
JUDGE_NAMES = ("DeepSeek",)
judges = [j for j in src.get("judges", []) if j.get("name") in JUDGE_NAMES]
assert {j["name"] for j in judges} == set(JUDGE_NAMES), [j.get("name") for j in judges]

cfg = {
    "persona_file": "prompts/persona_intimate.txt",
    "prompts": "prompts/bench_intimate.jsonl",
    "out": "runs",
    "models": [
        {
            "name": "intimate-v5",
            "backend": "hf",
            "path": "~/chat-llm/outputs/en-sft-intimate-v5-merged",
            "note": "床上最新 v5（合并权重）",
            "max_new_tokens": 64,
            "temperature": 0,
        }
    ],
    "generation": {"max_new_tokens": 64, "temperature": 0},
    "scoring": {"pairwise": True},
    "judges": judges,
}

out = ROOT / "configs/intimate-v5-only.json"
out.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
print("wrote", out, "judges=", [j["name"] for j in judges])

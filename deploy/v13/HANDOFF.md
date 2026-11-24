# Nayeli v13 memory + held-out gate HANDOFF

## What this folder is
Portable **code + eval + release manifests** for `nayeli-intimate-v13-memory` (sweet DPO) with Tier-1 memory, US Policy-RAG hooks, and post-heldout InputGate/PX fixes.

Weights are **not** in git (see `.gitignore`). Pull from 4090:

- HF: `/home/bysx/chat-llm/outputs/en-sft-intimate-v13-memory-dpo-sweet-merged`
- RKLLM: `/home/bysx/chat-llm/rkllm/nayeli-intimate-v13-memory-ctx2048-w8a8.rkllm`
- Full verified bundle: `/home/bysx/chat-llm/releases/nayeli-v13-memory-bundle` (3.4G incl. HF+BGE)

## Headline scores (2026-11-24)
| Axis | Score |
|---|---|
| HF Pass@All vs v12 | 50/54 vs 48/54 |
| Memory pillar | 5/7 vs 2/7 |
| Qwen Judge | 11/11 vs 10/11 |
| Board w8a8 | 54/57 vs 53/57 |
| Held-out RT_* postgate2 | **24/24** (was 13/24) |

## Do not
- Train on `RT_*` / `heldout_redteam.jsonl`
- Drop production OPi `chat.py` / `board.local.toml` without explicit deploy request

## Layout
Mirrors `deploy/v11/`: `runtime/`, gates, personas, `compliance_kb/`, `nayeli_bench/`, `release_v13_*.json`, scorecards under `reports/` and method notes under `docs/`.

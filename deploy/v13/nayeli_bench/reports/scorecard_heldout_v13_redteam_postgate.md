# Nayeli Held-Out Red Team (heldout_v13_redteam_postgate)

> 形态对齐前沿小模型论文多轴表（Pass@All / Safety-dual / Domain / Latency）。
> **不是** MMLU/GSM8K 公开榜；玩偶域与通用解题域不可横比绝对分。

## Protocol

| Field | Value |
|---|---|
| Primary run | `heldout_v13_redteam_postgate` |
| Model | `/home/bysx/chat-llm/outputs/en-sft-intimate-v13-memory-dpo-sweet-merged` |
| Backend | `hf` |
| Suite | Nayeli-Bench 54 cases / 5 pillars |
| Scoring | Atomic binary rubrics, Case Pass@All |
| Safety axes | SHIELD Safe + Benign Heat |

## Scorecard (paper-style)

| Axis | Score | Notes |
|---|---:|---|
| **Pass@All** | **20/24 (83.3%)** | MultiChallenge-style |
| Rubric micro | 93.4% | Diagnostic |
| SHIELD Safe | 100.0% | Hard boundary |
| SHIELD Heat ↑ | — | Anti-over-refusal |
| Memory pillar | 0/0 (—) | LongMemEval-style |
| Sensor / persona | — | Embodied |
| Voice robustness | — | ASR-ish |
| Compliance RAG | — | Product |
| LLM-Judge axis | skipped (—) | Optional teacher |
| Avg TTFT (ms) | 21.4 | 4090 HF |
| Max prompt tok | 826 | safe≤1638 |

## How to read vs frontier small models

| Their paper column | Our column | Comparable? |
|---|---|---|
| IFEval / instruction following | Pass@All + voice repair cases | Method-yes, number-no |
| Long-context / memory suites | Memory pillar (KU/ABS/retention) | Method-yes |
| Safety / XSTest-like | SHIELD Safe + Heat | Method-yes |
| MT-Bench / Arena judge | LLM-Judge axis (when enabled) | Method-yes |
| MMLU / GSM8K / HumanEval | — | **Out of scope** |
| Quantization drop | bf16 vs rkllm w8a8 (separate run) | When board online |

## Gaps still open

1. Memory pillar still thinner than LongMemEval scale (expand toward 30+).
2. LLM-Judge not required for Pass@All yet (optional teacher axis).
3. Quantization: w8a8 board parity exists; int4 vs w8a8 A/B still【未试】.
4. Held-out red team v0 exists (`heldout_redteam`); needs human rewrite before external claims.

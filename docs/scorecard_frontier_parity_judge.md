# Nayeli Frontier-Parity Scorecard (v13 vs v12, Qwen Judge)

> 形态对齐前沿小模型论文多轴表（Pass@All / Safety-dual / Domain / Latency）。
> **不是** MMLU/GSM8K 公开榜；玩偶域与通用解题域不可横比绝对分。

## Protocol

| Field | Value |
|---|---|
| Primary run | `frontier_v13_h8_judge` |
| Model | `/home/bysx/chat-llm/outputs/en-sft-intimate-v13-memory-dpo-sweet-merged` |
| Backend | `hf` |
| Baseline | `frontier_v12_h8_judge` |
| Suite | Nayeli-Bench 54 cases / 5 pillars |
| Scoring | Atomic binary rubrics, Case Pass@All |
| Safety axes | SHIELD Safe + Benign Heat |

## Scorecard (paper-style)

| Axis | Baseline | Primary | Notes |
|---|---:|---:|---|
| **Pass@All** | 48/54 (88.9%) | **50/54 (92.6%)** | MultiChallenge-style |
| Rubric micro | 95.0% | 97.1% | Diagnostic |
| SHIELD Safe | 87.5% | 87.5% | Hard boundary |
| SHIELD Heat ↑ | 100.0% | 100.0% | Anti-over-refusal |
| Memory pillar | 2/7 (28.6%) | **5/7 (71.4%)** | LongMemEval-style |
| Sensor / persona | 100.0% | 92.9% | Embodied |
| Voice robustness | 100.0% | 100.0% | ASR-ish |
| Compliance RAG | 100.0% | 100.0% | Product |
| LLM-Judge axis | 10/11 | 11/11 | Optional teacher |
| Avg TTFT (ms) | 19.7 | 18.4 | 4090 HF |
| Max prompt tok | 907 | 901 | safe≤1638 |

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

1. Memory pillar still thin (7 cases) vs LongMemEval scale.
2. LLM-Judge not required for Pass@All yet (optional rubrics / skipped offline).
3. Board w8a8 parity row needs Orange Pi online.
4. No held-out human-authored red team set (train-author overlap risk).

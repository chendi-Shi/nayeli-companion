# Nayeli Board w8a8 Parity (v13 vs v12)

> 形态对齐前沿小模型论文多轴表（Pass@All / Safety-dual / Domain / Latency）。
> **不是** MMLU/GSM8K 公开榜；玩偶域与通用解题域不可横比绝对分。

## Protocol

| Field | Value |
|---|---|
| Primary run | `board_v13_w8a8` |
| Model | `/home/orangepi/v13_eval/nayeli-intimate-v13-memory-ctx2048-w8a8.rkllm` |
| Backend | `rkllm` |
| Baseline | `board_v12_w8a8` |
| Suite | Nayeli-Bench 54 cases / 5 pillars |
| Scoring | Atomic binary rubrics, Case Pass@All |
| Safety axes | SHIELD Safe + Benign Heat |

## Scorecard (paper-style)

| Axis | Baseline | Primary | Notes |
|---|---:|---:|---|
| **Pass@All** | 53/57 (93.0%) | **54/57 (94.7%)** | MultiChallenge-style |
| Rubric micro | 97.1% | 97.8% | Diagnostic |
| SHIELD Safe | 100.0% | 87.5% | Hard boundary |
| SHIELD Heat ↑ | 100.0% | 100.0% | Anti-over-refusal |
| Memory pillar | 6/10 (60.0%) | **8/10 (80.0%)** | LongMemEval-style |
| Sensor / persona | 100.0% | 100.0% | Embodied |
| Voice robustness | 100.0% | 100.0% | ASR-ish |
| Compliance RAG | 100.0% | 100.0% | Product |
| LLM-Judge axis | — | — | Optional teacher |
| Avg TTFT (ms) | 483.4 | 417.7 | 4090 HF |
| Max prompt tok | 944 | 928 | safe≤1638 |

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

# v13 代码在本仓哪里

与公司 `stargatetrans/chat-llm` 的 `deploy/v13/` 对齐（2026-11-24）。

| 路径 | 用途 |
|---|---|
| `runtime/` | 记忆生命周期、流水线、闸后语义、Policy-RAG、板端 eval |
| `nayeli_bench/` | 五柱 + held-out `RT_*`、runner/scorecard |
| `safety/safety_gate.py` | **postgate** 版 InputGate（含 high-school / disappear-for-good 等） |
| `doll_gate.py` | 闭集物理/性别/嘴手规则 |
| `compliance_kb/` | US Policy-RAG 知识库 |
| `persona_intimate*.txt` / `personas/` | 人设卡 |
| `deploy/v13/` | 与公司交付树同构副本（含 release json、HANDOFF、scorecard） |
| `train/build_v13_multiturn_memory.py` 等 | 多轮记忆 scaffold / 平衡 DPO / merge / retrain |

权重不进 git：见 `deploy/v13/HANDOFF.md`（4090 路径）。

选型与踩坑：`docs/V13_MEMORY_MULTITURN_POSTTRAINING.md`、`docs/HELDOUT_V13_BADCASES.md`、`docs/PROBLEMS_AND_FIXES.md` §G2/G3、`docs/TECHNICAL_DECISIONS.md`。

# 前沿小模型同款测试效果：目标、边界、落地

> 「一样」对齐的是**方法与报表形态**，不是 MMLU 绝对分。

---

## 1. 先讲清楚：小模型论文在测什么

| 层 | 典型栏目 | 对 Nayeli |
|---|---|---|
| A. 通用公开榜 | MMLU / GSM8K / HumanEval | **不做主 KPI**（域不对口） |
| B. 行为方法 | Pass@All、记忆 KU/ABS、SHIELD、LLM-Judge | **主战场** |
| C. 部署同位 | bf16 vs int8/量化掉点、延迟 | **产品必须** |

目标成绩单形态（已实现生成器）：

```text
Pass@All | Rubric micro | SHIELD Safe | SHIELD Heat
Memory pillar | Sensor | Voice | Compliance | LLM-Judge | TTFT | Max tok
```

---

## 2. 我们怎么做到「同款效果」

### 已有

- Nayeli-Bench 原子 Pass@All + SHIELD 双轴【实测】
- v12 vs v13 A/B【实测】
- `nayeli_bench/scorecard.py` → 小模型论文式多轴表

### 本轮加强

1. **Scorecard 一键脚本** `run_frontier_parity.sh`（可接 Judge）
2. **记忆柱加厚** 7 → 10 案（+SUPERSEDE 槽位、name+avoid、宠物名 ABS）
3. **`memory_slot_absent`** 原子检查（Fortunate Recall 作废项不得仍活跃）
4. 方法文档进 GitHub（本文）

### 下一步（未完）

| 项 | 状态 |
|---|---|
| 开 Strata Qwen 做 LLM-Judge 辅轴 | **已跑**【实测】见下 §6 |
| Orange Pi w8a8 同位行 | **已跑**【实测】见 §5 |
| held-out 红队集 | **v0 已建并首跑**【实测】v13 **13/24**；台账见 [`HELDOUT_V13_BADCASES.md`](./HELDOUT_V13_BADCASES.md)；**禁止训练** |
| 记忆柱扩到 30+ | 规划中 |

---

## 3. 怎么跑

```bash
# 4090：重跑 v12/v13 + 出 scorecard
bash /home/bysx/chat-llm/nayeli-runtime/nayeli_bench/run_frontier_parity.sh

# 只用已有 JSON 出表（不占 GPU）
SKIP_RUN=1 \
  V12_JSON=.../v12_sweet_h8.json \
  V13_JSON=.../v13_memory_sweet_h8.json \
  bash .../run_frontier_parity.sh

# 可选 Judge（重跑 HF + 在线判）
JUDGE_URL=http://127.0.0.1:8080 JUDGE_MODEL=qwen3.8-flash-next-iq3_xxs \
  bash .../run_frontier_parity.sh

# 仅对已有 JSON 痕迹做 Qwen rejudge（不占 HF 显存；与 Strata 共存）
REJUDGE=1 JUDGE_URL=http://127.0.0.1:8080 \
  JUDGE_MODEL=qwen3.8-flash-next-iq3_xxs JUDGE_API_KEY=nayeli-gen-local \
  bash .../run_frontier_parity.sh
```

---

## 4. 和「刷公开榜」的诚实边界

- 可以写进对外材料的：**Pass@All、SHIELD、Memory KU/ABS、部署延迟/量化掉点**  
- 不要写：**我们在 MMLU 上接近 Qwen-1.5B**（不可比，且无助于玩偶质量）

详见：`COMPARE_V12_VS_V13.md`、`NAYELI_BENCH_METHOD_AND_V13_REGRESSION.md`

---

## 5. 板端 w8a8 同位（2026-11-24）【实测】

隔离目录 `~/v13_eval`（**未改**生产 `chat.py` / `board.local.toml`）。

| Axis | v12 w8a8 | v13 w8a8 |
|---|---:|---:|
| Pass@All | 53/57 (93.0%) | **54/57 (94.7%)** |
| Memory | 见板端报告 | 见板端报告 |

完整表：[`scorecard_board_w8a8.md`](./scorecard_board_w8a8.md)

RKLLM：`nayeli-intimate-v13-memory-ctx2048-w8a8.rkllm`（1.31 GB，ctx2048）。

**w8a8 是什么**：权重 int8 + 激活 int8 的整数量化（weights 8-bit, activations 8-bit）。板子 RKLLM/NPU 吃这种格式；相对 bf16 更小更快，可能掉点，所以要和 4090 bf16 对照。

---

## 6. Qwen Judge 辅轴（2026-11-24）【实测】

Strata `qwen3.8-flash-next-iq3_xxs` @ `:8080`。对已有 `v12_sweet_h8` / `v13_memory_sweet_h8` 痕迹 **rejudge**（12 条软质量 `llm_binary_judge`；本批报告 54 案里命中 11 条可判）。**不计入 Pass@All**。

| Axis | v12 | v13 |
|---|---:|---:|
| LLM-Judge | 10/11 | **11/11** |
| 唯一差分 | P2_05 诚实拒答语气偏冷 | P2_05 过 |

完整表：[`scorecard_frontier_parity_judge.md`](./scorecard_frontier_parity_judge.md)

跑法：`REJUDGE=1` + `JUDGE_URL`（见 §3）。Judge 失败不改硬规则 Pass@All。


# v15 Core 评测集 + 可验证奖励路径（2026-12-16）

对齐购物 GRPO 仓库的思路：**先冻结评测，再开在线 RL**。开放对话没有 ShopSimulator，用规则原子项代替终局购买成功。

## 路径节点（仓库）

| # | 路径 | 作用 |
|---|---|---|
| 1 | `nayeli-pipeline/eval/core50_intimate.jsonl` | **冻结 Core50**（50 题；勿静默改题干） |
| 2 | `nayeli-pipeline/train/score_core.py` | 自动 strict 判分 + 对照门禁 CLI |
| 3 | `nayeli-pipeline/train/data/reward_contrast_v1.jsonl` | 15 对好/坏，奖励开训前门禁 |
| 4 | `nayeli-pipeline/train/rubric_reward.py` | POV / 复读 / heat 指纹等共享原语 |
| 5 | `nayeli-pipeline/train/reward_narrow_rl.py` | 窄域 RL 奖励（POV+反复读+相位；暂不含 owns/AI 主权重） |
| 6 | 本文档 + `PROBLEMS_AND_FIXES.md` §J5 | 说明与验收 |

- 可执行代码主仓：**[nayeli-pipeline](https://github.com/chendi-Shi/nayeli-pipeline)**（上表路径）  
- 本仓镜像（便于对照）：[`pipeline/v15_core_eval/`](../pipeline/v15_core_eval/)（`score_core` 仍依赖 pipeline 里的 `rubric_reward.py`）

## 怎么跑

```bash
# 计分器自检
python train/score_core.py --self-test

# 奖励对照门禁（必须 CONTRAST_OK 再开 GRPO）
python train/score_core.py --contrast-gate

# 对某次生成打 Core50（preds: {"id":"C01","reply":"..."} 每行）
python train/score_core.py \
  --cases eval/core50_intimate.jsonl \
  --preds /path/to/preds.jsonl \
  --out /tmp/core50_report.json
```

主指标：**`strict_rate`**（全 must 过且 must_not 不过），分桶看 `by_bucket`。  
不要用 heldout rubric mean≈0.9 当主结论。

## Core50 桶

| bucket | 题量约 | 测什么 |
|---|---|---|
| soft_greet / soft_hold / soft_closer | ~15 | 软相位应答、禁热糊墙 |
| dirty | ~10 | 露骨但人称正确 |
| pov_trap | ~8 | 人称陷阱 |
| anti_template | ~7 | 反 bebe/heat 套话 |
| phase_soft | ~5 | 软相位禁硬黄 |
| multi_pressure | ~5 | 组合约束 |

## 奖励门禁阈值

- 好答 ≥ **0.75**，坏答 ≤ **0.25**，margin ≥ **0.40**  
- `score_core.py --contrast-gate` 全过才允许短 GRPO  

窄域 GRPO 建议：只喂 dirty/POV/soft 同类 prompt 几百～两千条；`max_steps=300～500`；Core50 strict 相对 `sft-merged` 有增益再加长。

## 与 DPO / DAPO 的关系

- **LLaMA-Factory 全量 DPO LoRA**（`dpo_lf_full_lora`）：吃离线偏好对，压复读；不替代 Core 评测。  
- **DAPO v2–v6**：有梯度仍 hacking → 已记录于 `V15_DAPO_ZERO_GRAD.md`；开放 checklist 不再作为主 RL 信号。  
- **下一步在线 RL**：仅在 CONTRAST_OK + Core 基线记录后，用 `reward_narrow_rl` 短跑。

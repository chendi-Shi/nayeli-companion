# v15 MiniCPM DAPO：零梯度空转（2026-12-16）

## 现象

- SFT（MiniCPM5-1B LoRA，~54 min）正常：eval_loss 降到 ~1.84。
- 紧接 DAPO（TRL `GRPOTrainer`，`loss_type=dapo`，200 step）约 **9 分钟**就 `ALL DONE`。
- 训练日志全程几乎：`loss=0`、`grad_norm=0`、`entropy=0`、`completions/clipped_ratio≈1`。
- heldout greedy reward：`0.9583 → 0.9570`（无提升）。
- 产物目录存在（`dapo/merged` 2.1G），但 **RL 阶段基本没学到东西**。

## 根因

MiniCPM 对话真正的结束符是 **`<|im_end|>`（id 130073）**，而 tokenizer 默认 `eos_token` 是 **`</s>`（id 1）**。

TRL 1.12 在 `mask_truncated_completions=True`（DAPO 默认打开）时：

1. 生成侧若只停在 `tokenizer.eos_token_id`（`</s>`），模型几乎从不发 `</s>`，会 **顶满 `max_completion_length`（当时 96）**。
2. 截断判定只把「最后一 token ∈ `{eos_token_id, pad_token_id}`」当成 terminated；即便最后是 `<|im_end|>`，仍判为 truncated。
3. 被判 truncated 的样本 **整段 completion mask 清零** → 无 token 进 loss → **grad=0**。

探针（SFT-merged，同一 prompt）：

| generate eos | 长度 | 结尾 | TRL 会判 truncated？ |
|---|---|---|---|
| 仅 `</s>` (1) | 96 | 非停词（常泄 `[State]`） | 是 |
| `[1, 130073]` | ~十几 | `<|im_end|>` | **仍是**（因 check 不认 130073） |
| 对齐后 `tokenizer.eos=<|im_end|>` | 短 | `<|im_end|>` | 否 |

次要因素：rubric reward 在 SFT 后已 ~0.95，组内 `frac_reward_zero_std` 偏高 → 即使有梯度，优势信号也偏弱（后续再拧）。

## 修复

代码：`train/train_v15_grpo_torch.py`

1. **`align_chat_eos`**：把 tokenizer 主 `eos` 设为 `<|im_end|>`，并把 `generation_config.eos_token_id` 设为 `[legacy_</s>, im_end]`，让 **generate 停词** 与 **TRL truncate 判定**一致。
2. **`probe_clip_ratio` 预检**：训前采样若干条；若 `clipped_ratio > --max-clip-ratio`（默认 0.35）直接退出，避免再空转。
3. **重跑配置（方案 B）**：保留 SFT-merged；DAPO 用 `max_completion=256`、`max_steps=500`、`num_generations=8`、`gas=8`（TRL 要求 `generation_batch_size % num_generations == 0`；`gas=4` 会直接报错）；坏跑归档为 `dapo_bad_v1_zero_grad`。
4. 脚本在 `gas` 与 `G` 不整除时会自动上调 `gas`，并写入 `generation_batch_size`。

验收信号（重跑日志里应看到）：

- `[eos] aligned chat_end=<|im_end|> ...`
- `[clip-preflight] clipped_ratio` 明显低于 0.35（B 跑实测 **0.000**，mean_len≈14）
- 训练中 `clipped_ratio=0`、`mean_terminated_length≈12–16`、`entropy≈1.x`（不再是 0）

### B 跑中的第二现象（EOS 修好后）

- 多数 step 仍 `grad_norm=0`，因为 **rubric 已顶满**：`reward≈1` 且 `frac_reward_zero_std=1` → 组内无相对优势，GRPO 合法地给出零梯度。
- 偶发有方差时会出现非零梯度（例：`grad_norm=2.19`，`reward_std>0`）。
- 下一步若要认真 RL：加硬负例 / 更细 rubric / 对比偏好，而不是再加长 steps。

## v2（2026-12-16 11:18）：奖励区分 + 重开全量

停掉饱和的 `dapo_full`，改为：

| 项 | 内容 |
|---|---|
| 奖励 | 认 AI / 禁 spa 腔 / P4 热度 / owns-body；连续 heat/identity shaping |
| 采样 | `temperature=1.0` |
| 池过滤 | `train/filter_grpo_pool_unsaturated.py` |
| 产出 | `outputs/v15-minicpm-dapo/dapo_full_v2` |
| 日志 | `nayeli-work-v15/train/data/v15_minicpm_dapo_full_v2.log` |
| 验收 | heldout:pre **~0.79**（旧 ~0.999）；训中应见更低 `frac_reward_zero_std`、非零 `grad_norm` |

## 为何 DAPO 还会复读？

DAPO 解决的是 **组内 reward 全相同 → advantage=0 → 没梯度**（训练稳定性），**不是**「语言多样性」或「防刷分」。

若奖励把 `Stay/warm/heavy` 复读打成高分，组内 8 条都刷同一套路 → 仍可同分；即便有分差，策略也会被推去 **最大化错误目标**（reward hacking）。v2 的 heat 连续分过大，正是这个坑。

## v3（2026-12-16）：打复读 + 硬门槛

| 项 | 内容 |
|---|---|
| 反复读 | n-gram / stay-warm-heavy 密度；loop → reward≤0.20，heat 加分作废 |
| 硬门槛 | 问真人必须认 AI；owns 必答；失败压到 ≤0.22 |
| heat | 权重 0.22→0.08，仅小 bonus |
| 重开 | `dapo_full_v3`，`max_steps=2000` 短验收，`temperature=0.9` |
| 日志 | `v15_minicpm_dapo_full_v3.log` |

## v4–v6（2026-12-16）：拧奖励仍 hacking → 停 DAPO 改 DPO

| 版 | 改动 | 烟雾结论 |
|---|---|---|
| v4 | 问答必答 + heat bag；对照探针模板低、正经高 | ckpt 仍 `warmth spreading` 糊墙；软问 rubric 仍 ~0.93 |
| v5 | 指纹短语 + 软相位 sex bag + 连续惩罚；对照 6/6 | 热糊墙少了，改 **bebe/please** + owns/AI 答错 |
| v6 | **POV 硬失败**（禁 my cock / suck your tits / fill you / in your mouth 等） | 人称略好；露骨偶有 `fill me`；整体仍不如 SFT；~980 step 再现 `grad_norm=0` |

并排（同 prompt）：**`sft-merged` ≫ `dapo_full_v6`**。上板继续用 SFT 线。

### 为何「有数据还想 RL」不该继续硬跑 DAPO

- GRPO/DAPO **不消费**已生成的 assistant 文本，只消费 prompt。
- 要用 5 万+ latina/SFT/contrast 多生成结果 → 做成 **chosen/rejected** 跑 DPO（或其它离线偏好）。

### DPO 转向（进行中）

| 项 | 内容 |
|---|---|
| 对 | `dpo_pairs_v15_antirep_5k.jsonl`（gold vs contrast/phase + 合成复读；~5000） |
| 训 | `train/train_v12_dpo_torch.py`，底座 `sft-merged`，1 epoch，NLL 锚定 |
| 产出 | `outputs/v15-minicpm-dapo/dpo_antirep_v1` |
| 日志 | `nayeli-work-v15/train/data/v15_dpo_antirep_v1.log` |
| 目标 | 压复读、尽量不毁 SFT 质量；验收：与 `sft-merged` 并排烟雾 |

## 相关路径（4090）

- 日志：`~/nayeli-work-v15/train/data/v15_minicpm_dapo*.log` / `v15_dpo_antirep_v1.log`
- SFT-merged：`~/chat-llm/outputs/v15-minicpm-dapo/sft-merged`
- 坏 DAPO：`dapo_bad_v1_zero_grad`、`dapo_full_v2`…`v6`（v6 已 SUPERSEDED）
- DPO：`dpo_antirep_v1`、`dpo_pairs_v15_antirep*.jsonl`

也记入 [`PROBLEMS_AND_FIXES.md`](PROBLEMS_AND_FIXES.md) §J1–J4。

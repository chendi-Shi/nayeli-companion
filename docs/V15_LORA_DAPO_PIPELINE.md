# v15 MiniCPM：LoRA DAPO 怎么做的（2026-12-16）

一句话：**不是全参微调。**  
底座是已经 merge 好的 SFT 整模；DAPO 阶段只训 **LoRA（约 1% 参数）**；训完再 merge 成整模，供聊天 / 转 RKLLM 上板。

「全量」在这里只表示 **用满 ~5.4 万 GRPO prompt、跑 1 epoch**，不是 full fine-tune。

---

## 总流程

```text
MiniCPM5-1B 基座
    │
    ▼  Stage-1  SFT LoRA（亲密 mix ~54k）
sft/adapter  ──merge──►  sft-merged（整模，冻结当 DAPO 底座）
    │
    ▼  Stage-2  DAPO LoRA（TRL GRPOTrainer, loss_type=dapo）
dapo_*/adapter  ──merge──►  dapo_*/merged（整模）
    │
    ▼  可选：w8a8 → 板子 RKLLM
```

当前在跑：**`dapo_full_v2`**（奖励区分度修好后的全量 prompt × 1 epoch）。

---

## Stage-1：SFT LoRA

| 项 | 值 |
|---|---|
| 脚本 | `train/train_v12_sft_torch.py`（经 `run_isolated.py`） |
| 数据 | `intimate_v15_sft_mix.jsonl`（~54112） |
| 底座 | `chat-llm/models/MiniCPM5-1B` |
| 产出 | `outputs/v15-minicpm-dapo/sft/` → merge → **`sft-merged/`** |
| 规模 | 1 epoch，eff batch≈16，~3281 step，约 54 min |

SFT 学的是「在人设 + State 下怎么说话」。DAPO 不重新训底座，只在 `sft-merged` 上加 LoRA。

---

## Prompt 怎么来的（给 DAPO 用）

脚本：`train/build_v15_grpo_prompts.py`

从 SFT 的 `messages` **剥掉最后一条 assistant**，得到：

```json
{
  "prompt": [
    {"role": "system", "content": "…人设+Safety…"},
    {"role": "user", "content": "[State] phase=P4; …\n用户话"},
    …（历史可选）…
    {"role": "user", "content": "最后一句用户（模型要续写）"}
  ],
  "phase": "P4",
  "expr_family": "dirty_talk",
  "expr_subtype": "…",
  "mix_source": "…",
  "id": "…"
}
```

要点：

- 必须以 **user** 结尾；assistant 是采样出来再打分的。
- 早期 toy 池被 `--max 1600` 截过；全量池 **54112** 条 = 整份 SFT mix 可转成的 prompts。

过滤（v2）：`train/filter_grpo_pool_unsaturated.py`  
用 canned 回复测 rubric 分差，丢掉结构上完全没区分度的题（当前 canned spread 够大，几乎全留）。

---

## Stage-2：DAPO LoRA 具体怎么训

脚本：`train/train_v15_grpo_torch.py`

### 1. 加载底座 + 挂 LoRA

- `AutoModelForCausalLM` 加载 **`sft-merged`**（整模，bf16）
- `LoraConfig(r=16, alpha=32, dropout=0.05)`，目标模块 `q/k/v/o/gate/up/down_proj`
- `get_peft_model` → 可训约 **11.2M / 1.09B ≈ 1.03%**
- **底座权重冻结**；反传只更新 LoRA

### 2. MiniCPM 停词对齐（否则 DAPO 会空转）

`align_chat_eos`：

- 对话真正结束符是 `<|im_end|>`（130073），不是 `</s>`（1）
- 把 tokenizer 主 eos 设成 `<|im_end|>`，`generation_config.eos` 含 `[1, 130073]`
- 这样 TRL 的 `mask_truncated_completions` 不会把正常短回复整段清零  
  （详见 `docs/V15_DAPO_ZERO_GRAD.md`）

训前还有 **`probe_clip_ratio`**：截断比例过高直接退出。

### 3. TRL GRPO / DAPO

- `GRPOTrainer` + `loss_type=dapo`，`epsilon_high=0.28`，`mask_truncated_completions=True`
- 每个 prompt 采 **G=8** 条 completion（`temperature=1.0`，`max_completion=256`）
- `bs=1`，`gas=8` → `generation_batch_size=8`（必须能被 G 整除）
- 奖励：`train/rubric_reward.py`（可验证 checklist + 连续 shaping，**无 LLM judge**）

组内相对优势（GRPO）：

\[
A_i = (r_i - \mathrm{mean}(r)) / \mathrm{std}(r)
\]

组内分数全一样 → advantage=0 → 无学习。所以 v2 才加了认 AI / 热度 / spa 腔等区分。

### 4. 存盘与 merge

- 训练中：`hf_run/checkpoint-{500,1000,…}`（LoRA + optimizer）
- 结束：`adapter/` + **`merged/`**（`PeftModel.merge_and_unload`）
- heldout greedy：`heldout_pre.json` / `heldout_post.json` / `selection.json`

---

## 当前这次（dapo_full_v2）配置

| 项 | 值 |
|---|---|
| 底座 | `…/v15-minicpm-dapo/sft-merged` |
| 产出 | `…/v15-minicpm-dapo/dapo_full_v2` |
| prompts | `grpo_prompts_v2_train.jsonl`（54048）+ heldout 64 |
| epochs | 1（`max_steps=-1`） |
| G / temp / max_new | 8 / 1.0 / 256 |
| 墙钟 | 约 **1.5～2 天**（~3 s/step） |
| 日志 | `nayeli-work-v15/train/data/v15_minicpm_dapo_full_v2.log` |

看进度：

```bash
ssh bysx@192.168.1.12 "tail -f ~/nayeli-work-v15/train/data/v15_minicpm_dapo_full_v2.log"
```

抽查 checkpoint（与训练可并行，1B 显存够）：

```bash
ssh bysx@192.168.1.12 '/home/bysx/chat-llm/.venv/bin/python \
  /home/bysx/nayeli-work/train/run_isolated.py \
  /home/bysx/nayeli-work/train/smoke_dapo_ckpt.py \
  --run-dir /home/bysx/chat-llm/outputs/v15-minicpm-dapo/dapo_full_v2/hf_run --latest'
```

---

## 相关代码（本仓库 `train/`）

| 文件 | 作用 |
|---|---|
| `train_v15_grpo_torch.py` | DAPO/GRPO LoRA 训练 + eos 对齐 + clip 预检 + merge |
| `rubric_reward.py` | 可验证奖励（v2：身份/热度/spa + 连续 shaping） |
| `build_v15_grpo_prompts.py` | SFT → GRPO prompt（若未同步，4090 上 `nayeli-work/train/` 有） |
| `filter_grpo_pool_unsaturated.py` | canned spread 过滤 |
| `smoke_dapo_ckpt.py` | 中途抽查 LoRA ckpt |
| `run_isolated.py` | 躲开 anaconda site-packages 污染 |

排障长文：`docs/V15_DAPO_ZERO_GRAD.md`、`docs/PROBLEMS_AND_FIXES.md` §J。

---

## 和「全参 DAPO」的区别（别混）

| | 我们在做的 | 全参 DAPO |
|---|---|---|
| 更新谁 | 只有 LoRA | 几乎全部权重 |
| 可训比例 | ~1% | ~100% |
| 上板前 | merge 成一份 HF | 本身就是整模 |
| 板上 | 都是一份 `.rkllm`，形态一样 | 同左 |

默认不需要再做全参 A/B；瓶颈在奖励与数据，不在 LoRA 容量。

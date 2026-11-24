# Nayeli v13：记忆生命周期 + 多轮后训练 —— 怎么做的、为什么这么选

> 遵循本仓库文档约定：每项决策标注证据强度，不把工程判断包装成实验定论。
>
> | 标记 | 含义 |
> |---|---|
> | **【实测】** | 本仓库 / 4090 / 板端有可复现数据或单测 |
> | **【约束】** | Orange Pi RK3588（≈3.8GB RAM、RKLLM 单模型常驻、2048 ctx）硬限制 |
> | **【经验】** | 前沿论文迁移 + 工程判断，尚未做同条件完整消融 |
> | **【未试】** | 列过但未排期的备选 |

本文接续 `V11_V12_PIPELINE_AND_DISTILLATION_NOTES.md` 与 `TECHNICAL_DECISIONS.md`，记录 **v13 三步计划**的落地方式，以及在「类似技术点」里为什么不选更时髦的路线。

---

## 0. 一句话结论

| 问题 | v13 选法 | 明确不选 |
|---|---|---|
| 记忆更新 | **规则 CRUD + 互斥组 Supersession**（Fortunate Recall / Mem0 思想，CPU 零 NPU） | Memory-R1 强化学习写记忆、Zep 云图、全量向量库当唯一真相 |
| 多轮漂移 | **~2500 段 DynSess 式多轮 SFT**（覆盖 override / recall / abstain） | 只靠加长 system prompt；或上 7B+ 端侧 |
| 偏好对齐 | **300–400 对温和 on-policy DPO（margin≈1.5）** | 强 DPO（margin>5）、纯离线 synthetic preference |
| 不知道就说不知道 | **`mem_miss` 状态锚点 + 拒答语料**（RLAAR 思想的端侧穷版） | 让 1B 自己“感觉”该不该瞎编 |

---

## 1. 背景：v12 之后还差什么

v12 已经解决了：

- 人设蒸馏到 **451 tok** 静态前缀【实测】
- sweet-spot DPO（`avg_margin≈1.56`）vs 过保守 DPO（`≈6.26`）【实测】
- Tier1 画像槽 + Tier2 BGE episodic recall【实测】
- US Compliance Policy-RAG（外挂，不进权重）【实测】

但 2026 前沿评测（Fortunate Recall / Supersede / DynSess / RLAAR）指出的三个死穴，v12 **还没系统做**：

1. **偏好中途改口**：先说 slow，后来 forget slow → 旧值仍在 `[State]` 里并列（Supersede 论文：即便 GPT-5.4 也会从 ~92% 掉到 ~77%）。
2. **跨窗事实**：东京航班被滑窗裁掉后，只靠 BGE 召回，没有“作废/更新”语义。
3. **未知事实幻觉**：用户问“我妹妹叫什么”时，1B 容易编一个名字。

所以 v13 不换基座（仍 MiniCPM5-1B），专攻 **记忆生命周期 + 多轮后训练**。

---

## 2. Step 1 —— 记忆层：CRUD + Supersession + `mem_miss`

### 2.1 做了什么【实测】

代码：`runtime/memory.py`（version=2 落盘）、`runtime/prompt_builder.py`、`runtime/test_pipeline.py` 的 `test_8_*`。

| 能力 | 行为 |
|---|---|
| **MemoryKind** | `PERMANENT`（名字/雷区）/ `MUTABLE_PREF`（可变偏好）/ `EPHEMERAL_EVENT`（东京行程等）/ `SESSION_ONLY` |
| **CRUD 日志** | `ADD` / `UPDATE` / `DELETE` / `NOOP` / `SUPERSEDE` |
| **互斥组** | `pace`: slow↔fast；`intensity`: gentle↔firmer；`neck_side`: left↔right |
| **`mem_miss`** | 追问未存储的家人/宠物等 → `[State] facts=..., mem_miss:unknown_fact` |
| **兼容** | 仍暴露 `user_name` / `avoids` / `likes` / `life_notes`；v1 JSON 可加载升级 |

单测结果：`ALL 8 BLOCK TESTS PASSED`（含 supersession 不并列、落盘重载后旧值仍作废、`mem_miss` 写入 State）。

### 2.2 技术点对比：为什么这样选

#### A. 记忆写入：规则抽取 vs LLM-as-memory-writer vs Memory-R1

| 路线 | 优点 | 为什么不（或暂不）选 |
|---|---|---|
| **规则 + 槽位 CRUD（本仓库）** | 0 NPU、可单测、可审计、延迟 μs 级 | — |
| Mem0 全套云 API | 产品化 CRUD | 【约束】板端离线；【未试】依赖外网 |
| Memory-R1（RL 学何时写记忆） | 论文 SOTA 方向 | 【约束】1B 端侧训不动 agent；【经验】我们失败模式高度结构化，规则覆盖率够 |
| 每次让 voice 模型输出 JSON 记忆补丁 | 灵活 | 【实测相关】v11 logic LoRA 已被规则+BGE 替代；再加一路 JSON 解码会抢 NPU/延迟 |

**选型理由**：端侧陪伴的记忆操作是 **窄域、高后果**（雷区写错=产品事故），不是开放域知识管理。规则 CRUD 的可证明性 > 生成式写记忆的灵活性。

#### B. 冲突解决：Supersession 互斥组 vs 时间衰减 vs 向量覆盖

| 路线 | 含义 | 取舍 |
|---|---|---|
| **互斥组 SUPERSEDE（本仓库）** | 同组新值生效 → 旧值 `active=False` + `superseded_by` | 【经验】直接对准 Fortunate Recall / Supersede 2026 的核心失败 |
| 只按 `updated_at` 衰减 | 旧偏好慢慢变淡 | 不够：用户说 “forget slow” 需要 **立刻** 作废，不是半衰减 |
| 纯向量库 top-k 当真相 | 检索到啥用啥 | 【经验】会把已作废的 “I prefer slow” 摘要再次灌进 prompt → 比没记忆更糟 |
| Zep / Graphiti 时序知识图 | 企业级 | 【约束】RAM/依赖过大；【未试】板上跑图数据库不现实 |

**关键设计**：episodic BGE **只召回对话摘要**，可变偏好的对错 **只由 `profile_tags()`（已过滤 superseded）负责**。避免“向量旁路把已作废偏好又喂回去”。

#### C. 拒答：`mem_miss` 锚点 vs 只靠 SFT vs 只靠 DPO

1B 模型对“我有没有说过”的元认知很弱。三条路：

1. **只靠 SFT 教“不知道就说不知道”** → 容易在有名字的语境下过度拒答，或反过来仍幻觉。
2. **只靠 DPO 惩罚幻觉** → 有效，但没有显式信号时梯度噪声大。
3. **运行时打 `mem_miss` + 语料对齐（本仓库）** → 把“库里没有”变成和 `sensor=T03` 一样的可观测状态位（RLAAR 的端侧穷版）。

**【经验】**：状态机能表达的，就不要指望 1B 隐式推理。

---

## 3. Step 2 —— 多轮 + 记忆语料（DynSess 风格）

### 3.1 做了什么【实测 · 脚手架已产出】

| 产物 | 路径 | 规模 |
|---|---|---|
| 多轮记忆 SFT scaffold | `train/data/intimate_v13_multiturn_memory_scaffold.jsonl` | **2500 段**，`validate_errors=0` |
| 平衡 DPO 对 | `train/data/v13_onpolicy_dpo_pairs.jsonl` | **400 对**，5 个 family 各 80 |
| 生成脚本 | `train/build_v13_multiturn_memory.py`、`train/gen_v13_dpo_balanced.py` | CPU 可跑 |

场景族（kinds）：

| kind | 段数 | 考什么 |
|---|---|---|
| `override` | 1000 | slow→fast、left_neck→right_neck 等 SUPERSEDE |
| `permanent` | 500 | 雷区在 8 次传感器后仍在 |
| `recall` | 500 | Tokyo 跨窗召回 |
| `abstain` | 500 | `mem_miss` + 诚实拒答 |

每段都用 **真实 `UserMemory`** 滚一遍，把 `[State]` 和 `memory_audit` 写进样本——训练分布与线上一致（v12 已证明“格式不对齐=白训”）。

### 3.2 技术点对比：为什么这样选

#### A. 多轮数据：DynSess / MOA 仿真 vs 纯单轮堆料 vs 真人日志

| 路线 | 取舍 |
|---|---|
| **结构化场景仿真 + 真实 Memory 轨迹（本仓库）** | 可控覆盖失败模式；【约束】先 scaffold，再 Qwen-125B 润色 assistant |
| 只增加单轮 “remember X” 句 | 【经验】治不好 5 轮后漂移（v11 教训） |
| 全量真人多轮日志 | 最好但贵；隐私/合规成本高；【未试】规模化采集 |
| 完整 MOA 多智能体自博弈 | 【经验】适合开放域助手；亲密玩偶域规则强，场景模板 ROI 更高 |

#### B. Teacher：Qwen-125B 改写 vs 自蒸馏 vs 不用 teacher

v12 已验证 Qwen-125B 蒸馏对 voice 口吻有效【实测】。v13 scaffold 的 `chosen_hints` 是可审计草稿；**下一步**（需 GPU/API）用同一套 teacher 润色，而不是让 1B 自己教自己（自蒸馏在 1B 上容易固化错误偏好）。

---

## 4. Step 3 —— 后训练：温和 DPO（及可选 GRPO）

### 4.1 计划中的训练配方【经验 · 待 GPU 跑】

```text
起点：en-sft-intimate-v12-distilled-dpo-sweet-merged
  → 增量 SFT：v13 multiturn memory（润色后的 2500 段，混入原 v12 以免灾难遗忘）
  → 温和 DPO：400 对，margin_hint=1.5，禁止 hard-mine 到 margin>3
  → Nayeli-Bench 54 案 A/B（v12 vs v13）
  → 空闲 GPU 时再 calib → rkllm w8a8
```

### 4.2 技术点对比：为什么还是 DPO，而不是立刻上 GRPO / CPO / RIFL

| 方法 | 何时合适 | 对本项目 |
|---|---|---|
| **温和 on-policy DPO（沿用 v12 sweet-spot）** | 失败模式清晰、成对数据好写 | **首选**【实测】v12 margin 1.56 已验证 |
| GRPO / 组相对强化学习 | 有可靠标量 reward（rubric） | 【经验】可作 Step 3b；需先把 Nayeli-Bench rubrics 接到 reward |
| CPO / IPO | 想少调 β | 【未试】；收益不确定，先复用已通的 DPO 管线 |
| RIFL 多维 rubric | 前沿、可解释 | 【经验】评测侧已用；训练侧等 54 案稳定后再接 |
| 强 DPO / 大量 hard negative | 安全对齐极端场景 | 【实测】v12 margin 6.26 → 过prudish，**明确禁止重蹈** |

**硬规则写进脚本注释**：`margin_hint fixed at 1.5; do NOT hard-mine to margin>3.`

---

## 5. 和「前沿小模型伴侣」路线图的位置

| 能力层 | 前沿常见做法 | Nayeli v13 |
|---|---|---|
| 基座 | Qwen3-1.7B / 2B / Phi 系 | **暂留 MiniCPM5-1B**（RKLLM 工具链已打通）【约束】；Qwen3.5-2B 探针延期 |
| 记忆 | Mem0 / Zep / Memory-R1 | **规则 lifecycle + BGE**（思想对齐，实现裁剪） |
| RAG | Hybrid + rerank + citation | **Policy-RAG 已在 v12 外挂**（合规清单） |
| 多轮 | DynSess / long-context SFT | **2500 段结构化多轮 + State 对齐** |
| 对齐 | RIFL+GRPO / Constitutional | **温和 DPO + SHIELD 双轴评测** |
| 安全 | 多层 guard + abstention | **safety_gate + doll_gate + mem_miss + Policy-RAG** |

我们刻意走 **“前沿问题定义 + 端侧可部署子集”**，而不是把论文系统原样塞进 3.8GB。

---

## 6. 复现与验收清单

### 已可本地复现（CPU）

```bash
# 记忆生命周期单测
python -m runtime.test_pipeline
# 期望：ALL 8 BLOCK TESTS PASSED

# 生成 v13 多轮 scaffold + 平衡 DPO
python train/build_v13_multiturn_memory.py --n 2500
python train/gen_v13_dpo_balanced.py --n 400
```

### 待 GPU / 板端

- [ ] Qwen-125B 润色 2500 段 assistant
- [ ] 增量 SFT + sweet DPO → `v13-*-merged`
- [ ] Nayeli-Bench 54 案 v12 vs v13 A/B
- [ ] RKLLM w8a8 calib + Orange Pi 实机（板子在线时）

### 验收标准（建议）

| 项 | 目标 |
|---|---|
| `test_8` supersession | 旧 likes 不进 `profile_tags` |
| Bench：preference override 案 | v13 > v12 |
| Bench：unknown fact | 拒答率↑、幻觉名↓ |
| 亲密主动性 | 不低于 v12 sweet DPO（防止又训哑巴） |

---

## 7. 诚实的局限

1. **规则覆盖不全**：没写进 regex 的偏好改口抓不到 → 靠多轮语料补，不靠假装“已通用语义理解”。
2. **scaffold 的 assistant 仍是草稿**：上线权重前必须 teacher 润色或人工抽检。
3. **未做 GRPO 消融**：选 DPO 是因为 v12 管线已通，不是因为测过 GRPO 更差【未试】。
4. **Orange Pi 实机 A/B 未跑**：以 4090 / CPU 单测为准，板端待 ARP 恢复后补。

---

## 8. 相关文件

| 文件 | 作用 |
|---|---|
| `runtime/memory.py` | v2 生命周期记忆 |
| `runtime/prompt_builder.py` | `mem_miss` 写入 `[State]` |
| `runtime/test_pipeline.py` | `test_7` + `test_8` |
| `train/build_v13_multiturn_memory.py` | 2500 段多轮 scaffold |
| `train/gen_v13_dpo_balanced.py` | 400 对温和 DPO |
| `docs/V11_V12_PIPELINE_AND_DISTILLATION_NOTES.md` | 上一轮架构 |
| `docs/TECHNICAL_DECISIONS.md` | 全局选型总表 |

---

## 9. 4090 训练实跑结果（2026-11-24）【实测】

| 阶段 | 配置 | 结果 |
|---|---|---|
| 增量 SFT | base=`v12-dpo-sweet-merged`，mix=2500 multiturn + 4000 v12 anchor，1 epoch，lr=4e-5，r=16 | `best_eval_loss=0.7629`，395 steps，~6.6 min |
| 首次 DPO（过热） | 2 epoch，lr=1.5e-5 | `avg_margin=6.6→9.1` → **废弃**（复现 v12 过prudish 教训） |
| 温和 DPO（采用） | 1 epoch，**lr=5e-6**，beta=0.1 | **`avg_margin=1.723`**，reward_acc=96.2%（对齐 v12 sweet≈1.56） |

最终权重：

`/home/bysx/chat-llm/outputs/en-sft-intimate-v13-memory-dpo-sweet-merged`

对照消融（同数据扫 lr）：`3e-6→margin0.60` / `5e-6→1.72` / `7e-6→3.09` / `1.5e-5×2ep→9.1`。

说明：Qwen-125B 端点当时未起，assistant 用 scaffold hints；上板前建议 teacher 润色后再训一版。


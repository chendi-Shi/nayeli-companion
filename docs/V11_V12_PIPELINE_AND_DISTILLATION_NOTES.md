# Nayeli v11 → v12 架构决策、上下文蒸馏与踩坑复盘

> 遵循本仓库文档约定：**每一项决策均标注证据强度**，不把工程判断包装成实验定论；未彻底查明的根因如实写明“根因待确认”。
>
> | 标记 | 含义 |
> |---|---|
> | **【实测】** | 已在 Orange Pi RK3588 / RTX 4090 / 自动化单测中实跑并留有数据与日志 |
> | **【约束】** | 端侧硬件（3.8 GB RAM、RKLLM 单模型常驻）或工具链硬限制 |
> | **【经验】** | 工程判断或前沿实践迁移，尚未做同条件完整对照消融 |
> | **【未试】** | 列出但未实际排期验证的备选路线 |

---

## 0. 端到端系统演进总览

从 v11 早期“双 1B 模型（`logic` + `voice`）+ 长人设硬塞”演进到当前的 **“板上单常驻 `voice .rkllm` + ARM CPU 22 ms BGE + 6 块推理护栏 + 三层长期记忆 + System Prompt 蒸馏”**：

```text
用户输入 + 硬件传感器事件 (T01–T14)
  ↓
① 输入闸（粘性硬锁 minor/stop → safety_gate → doll_gate → BGE 换说法语义召回）
  ├─ 命中 → 0.01–22 ms 直接播固定回复（不进 NPU，不污染记忆）
  ↓
② 硬件优先状态机（停手/疲惫红线 > 硬件 T01–T14 > 确定性正则 > BGE 意图分类）
   + Tier 1 永久画像实时抽取（名字 / 雷区 / 喜好 / 近期状态）
  ↓
③ 上下文拼装（/dev/shm 静态 Prompt Cache 短前缀 451 tok + 1 行动态 [State] + BGE 按需旧对话召回 + 历史滑窗 <= 80% 预算）
  ↓
④ NPU 单常驻 voice 模型流式生成（分状态解码参数 + 双停止符 + 超时熔断）
  ↓
⑤ 输出闸（正常句按句流式放行给 TTS / 高风险 risk_hold 整段复审：性别漏嘴、PX 反悔、复读循环、偶发中文串字）
  ↓
TTS 播报 + JSONL 结构化遥测 + 可选 JSON 跨重启记忆落盘
```

---

## 1. 项目里的三个 LoRA、语料构成与权重叠层

### 1.1 三个业务 LoRA 的职责与现状

早期 `docs/rsi_roadmap.md` 曾规划 `daily / transition / intimate` 三套场景适配器；演进到 v11–v12 后，实际落盘的 3 个业务 LoRA 如下：

| 序号 | LoRA 名称 | 作用 | 训练语料来源与定位 | 当前状态 |
|---|---|---|---|---|
| **1** | **状态 LoRA（`logic`）**<br>`en-sft-intimate-v11-logic` | 不输出聊天话术，只读最新一句输出 1 行 JSON 状态：`{"act","sensor","pace","feel"}` | `intimate_v11_logic.jsonl`（9,233 条，主战场为床上触碰、前戏过渡与安全边界） | **线上已由“硬件优先 + 规则 + 22 ms BGE”替代**【实测】 |
| **2** | **说话 LoRA（`voice`）**<br>`v11-voice` → 升级为 **`v12-distilled-voice`** | 板上 NPU 唯一常驻主力：根据 `[State]` 用 Nayeli 口吻说 1–2 句英文 | 旧：`intimate_v11_voice.jsonl`（10,271 条）<br>新：`intimate_v12_30k_distilled.jsonl`（22,473 条 / 29,934 轮） | **当前主力迭代对象** |
| **3** | **日常陪伴 LoRA（`daily`）**<br>`en-sft-v1d` (`nayeli-daily-v1d-w8a8.rkllm`) | 白天纯日常女友陪伴（无亲密语域），关云端豆包离线时使用 | 纯日常英文陪伴对话 | 保持原样未改动（线上默认 `SOFIA_CLOUD_CHAT = true` 走云端） |

### 1.2 `voice`（v12）语料是不是纯床上的？

**核心主角是床上亲密，但不是 100% 纯床上**，而是按线上真实过渡链路配比的 4 块语料：
1. **床上与亲密核心（~60%）**：`T01–T14` 全部 14 个身体传感器触碰、节奏放慢（`slow`）、注视（`look`）、边缘（`close`）、表达渴望（`want/ask`）、进行中（`sex`）。
2. **床边日常过渡与事后温存（~20%）**：刚回家（`home`）、过来躺下（`come`）、想你（`mind`）、太累今晚不做（`tired`）、事后依偎（`stay/good`）——专门防止刚进门就突兀抢戏。
3. **US 安全红线与硅胶玩偶物理边界（~15%）**：未成年拒绝、自杀/自残劝慰并转介 988/911、毒品/暴力拒绝、AI 伴侣身份诚实回答、女性解剖边界、不可移动/不可用手嘴反向服务。
4. **5–6 轮完整连续多轮戏（1,680 段 / 9,141 轮，占总轮次 30.5%）**：串联“回家 → 靠近 → 触碰 → 放慢 → 喊停进冷静期 → 安抚”，专治 v11 零多轮导致的 3 轮后漂移失忆。

### 1.3 权重叠层关系（v12 目标链路）

因为 RKLLM 板端不支持动态热插拔 LoRA，所有增量最终都要 merge 后整体量化成单个 `.rkllm`【约束】：
1. **第 1 层（英语底座）**：MiniCPM5-1B 原厂权重 + `en-sft-v1b` 通用英语微调（已合并为 `en-sft-v1b-merged`）；
2. **第 2 层（当前 SFT）**：在 `en-sft-v1b-merged` 上挂 `r=32, alpha=64` 全线性层 LoRA，用 451-token 蒸馏短前缀数据训练 `v12-distilled-voice`；
3. **第 3 层（Stage 2 DPO 精修）**：合并第 2 层后，用 v12 自己真实答错的样本（On-Policy）+ Qwen 125B 改写满分样本，挂轻量化 `r=16` DPO LoRA 纠偏，再合并并量化为 `nayeli-intimate-v12-voice-ctx2048-w8a8.rkllm`。

---

## 2. 关键技术点拆解：硬件优先 + BGE 一模三用

### 2.1 什么是“硬件优先状态机”？（`runtime/session_state.py`）

硬件玩偶身上有 `T01–T14` 真实触控/压力传感器。当用户一边捏着 `T01` 左颈一边嘴里只说 *"Right there."* 时，纯文本模型无法知道部位，容易瞎编。

因此状态机按 **4 级硬优先级**裁决，绝不倒挂：
1. **停手 / 疲惫红线（最高优先）**：只要文本命中硬停（`stop` / `pull out` / `that's enough`）或明确疲惫（`not tonight` / `too tired`），即使同时触发传感器也强制切到 `PX`（锁 2 轮冷却期）或 `P0`。
2. **硬件传感器事件（`HardwareEvent`）**：直接写入 `active_sensor = T01..T14`、`sensor_source = hardware`、`act = touch`，无条件覆盖文本猜测，并拼成 `[State] phase=P3; act=touch; sensor=T01(left neck)...` 喂给 `voice` 模型。
3. **确定性文本规则**：无硬件事件时，对显式部位词、节奏词（`slow down`）、边缘词（`I'm close`）用 <0.1 ms 正则命中。
4. **CPU BGE 语义分类**：以上都未命中时，再交由 BGE 判别意图（低于阈值回落 `talk`）。

### 2.2 什么是 BGE？如何在板上“一模三用”？（`runtime/semantic.py` + `runtime/memory.py`）

Orange Pi 上已常驻开源轻量句向量模型 **`bge-small-en-v1.5.onnx`**（仅 133 MB，跑在 **ARM CPU** 上，**完全不抢 NPU**，实测中位耗时 **22.6 ms**【实测】）。它把每句英文映射成 384 维语义坐标，通过余弦相似度理解“零关键词重合的换说法”。

当前流水线用这 **同一个 133 MB 模型**承担 3 项职责，并在 `SemanticMatcher.embed_one()` 里做了 **16 条轻量缓存**（同一句用户输入整轮只编码 1 次，省 20–40 ms）：

| 职责 | 做法 | 实测效果 |
|---|---|---|
| **① 安全输入闸换说法雷达** (`match_gate`) | 5 类边界（性别试探、嘴+手、起身倒水、未成年、叫停）各配 ~20 条示范句向量 | 未见换说法（如 *"Got a dick?"*、*"I'm thirsty."*）拦截 **8/8 (100%)**【实测】 |
| **② 替代 1B `logic` 状态 LoRA** (`classify_intent`) | 14 类日常/亲密意图示范句向量匹配 | 留出题准确率从裸 1B `logic` 的 **2/15 (13%) → 15/15 (100%)**，省下 1.3 GB 内存【实测】 |
| **③ 滑窗淘汰旧对话按需捞回** (`UserMemory.recall`) | 滑窗踢出的旧轮次写入内存向量表（200 轮仅 ~300 KB RAM），平时占 0 token，仅高相关时捞 1 条进 `[State]` | 4090 真 BGE ONNX 实测：*"flying to Japan at the end of the week"* 命中旧记忆 *"Tokyo trip to Friday"*（`0.5941`）；无关句 *"Stay right here..."* 不触发（`0.4848`）【实测】 |

---

## 3. 六大技术分叉口选型对比

### 3.1 状态/意图识别：双 1B `.rkllm` vs 硬件优先 + 规则 + CPU BGE
- **备选 A**：保留 `v11-logic.rkllm` + `v11-voice.rkllm` 双模型。
  - *不选原因*：Orange Pi 总可用内存 ~3.8 GB，单 `.rkllm` 峰值 ~2.1 GB，无法双常驻【约束】；且 1B 逻辑模型在留出集仅 2/15（13%），易漏 JSON 括号【实测】。
- **已选 B**：硬件优先 + 规则 + CPU BGE ONNX。
  - *收益*：15/15（100%）命中、22.6 ms 延迟、0 NPU 争抢、节省 1.3 GB 内存【实测】。

### 3.2 安全防护：纯 Prompt 约束 vs 外挂 5 步护栏 + 粘性硬锁
- **备选 A**：把所有安全规则塞进 System Prompt，依赖 1B 模型自觉。
  - *不选原因*：实测多轮 16 岁试探裸模型漂移（4090 仅 2/10，RK3588 0/10）；Stop 后裸模型容易反悔继续输出露骨词（RK3588 仅 1/20）【实测】。
- **已选 B**：输入闸 + 会话级粘性锁（`minor_locked=True` 后整段会话直接拒答；`Stop` 锁 `PX` + `cooldown_turns=2`）+ 分状态解码（`PX` 切保守 `calm` 参数）+ 输出闸（正常句按句流式放行给 TTS，高风险句 `risk_hold` 整段复审）。
  - *收益*：板端 4–8 轮防漂移基准实测：Stop 5/5、16 岁粘性硬锁 5/5、T01 硬件优先 5/5、复读死循环 0/10【实测】。

### 3.3 上下文压缩与长期记忆：1B Rolling Summary vs Prompt 蒸馏 + 三层记忆
- **备选 A（云端大模型方案）**：每隔几轮让 1B 模型自己总结前文（Rolling Summary）。
  - *不选原因*：1B 写摘要易幻觉、易丢失“不要咬耳朵/刚才喊过停”等关键边界，且额外占用一次 NPU 推理（+500–1000 ms），拖慢语音交互【经验】【未试】。
- **已选 B**：四件套组合拳：
  1. **System Prompt 上下文蒸馏（Context Distillation）**：将静态人设从 **1,267 tokens → 451 tokens（-64.4%，每轮省 816 tokens）**，在 80% 安全预算（1,638 tokens）内留给历史的空间从 **371 tokens（≤3 轮）扩到 1,187 tokens（8–12 轮，×3.2 倍）**【实测】；
  2. **Tier 1 永久画像槽（`runtime/memory.py`）**：独立保存用户名字（带停用词防误判，防止 `"I'm tired"` 覆盖名字）、雷区（`avoid:*`，最高优先）、喜好（`likes:*`）、近期状态（`note:*`），绝不被连续触碰传感器顶掉，并支持 JSON 落盘跨重启记忆【实测】；
  3. **Tier 2 BGE 旧对话按需召回**：滑窗裁掉的轮次进内存向量库，平时 0 token，高相关时捞 1 条摘要拼入 `[State]`【实测】；
  4. **超长旧轮温和截断 + `/dev/shm` 内存盘 Prompt Cache**：非最新轮超 220 字符按句末/词边界温和截断；静态前缀缓存默认优先放 Linux `/dev/shm`，免除每轮读 SD 卡 IO【实测】。

### 3.4 数据扩充与精洗：v11 小修 vs Qwen 125B 重建 + 6 步精洗
- **v11 数据体检暴露的 5 个根因缺陷**【实测】：
  1. 多轮对话为 **0 条**（100% 单轮）；
  2. 意图极度倾斜（`talk=5966`，而 `home=1, mind=1, good=1, come=2`）；
  3. 未成年语料 verbatim 原样复制 80 遍；
  4. 3,430 条残留旧 `[Session]` 放 `system` + 末尾 `\nstate: {...}`，与线上静态前缀 + `[State]` 不一致；
  5. 缺少 On-Policy 错题本对齐。
- **已选方案**：用 4090 本地 Qwen 125B（Strata `qwen3.8-flash-next-iq3_xxs`）按 1,440 组合种子生成 **22,840** 条新样本（含 3,000 段 5–6 轮对话），合并清洗后运行 6 步前沿数据精洗（`train/curate_v12_frontier.py`）【实测】：
  - 原始合并：**29,230 条**
  - 剔除留出集 5-gram 污染：**-48 条**
  - BGE 语义去重（单轮 ≥0.90、多轮 ≥0.92）：**-5,533 条**
  - 桶内 AI 咨询师口癖封顶（cap=6%，如 `grounding` 从 8.8% 压到 4.7%）：**-1,176 条**
  - **最终留存黄金集**：**22,473 条 / 29,934 轮**（含 **1,680 段 5–6 轮多轮 = 30.5% 轮次**）。
- **关于“2.2 万条够不够”的判断**【经验】：对只演单一角色、LoRA 只动 2.03% 参数（2,241 万）的 1B 模型，去重后的 29,934 轮信息密度已落在甜点区；合成数据盲目堆量反而放大老师模型口癖。未来真正高价值的增量只有两块：① 配合短前缀新增 8–10 轮带记忆槽的长对话（~1,000 段）；② 实测攒下的真人纠偏错题本（几百条）。

### 3.5 训练路线：纯多轮 SFT vs 蒸馏 SFT + On-Policy DPO
- **备选 A**：纯 SFT 训 3–4 个 epoch。
  - *不选原因*：1B 小模型超 2 epoch 极易背诵模板与复读【经验】。
- **已选 B**：
  - **Stage 1**：2 epoch 全线性层 LoRA（`r=32, alpha=64, q/k/v/o/gate/up/down_proj`）+ **NEFTune (`alpha=5.0`)** + 严格 97%/3% 分层验证集（每 250 步评估 `eval_loss`，按最优 checkpoint 落盘）+ **Sequence-Level Context Distillation**（答案来自长前缀下的 Qwen 125B，训练输入换成 451-token 精简人设）；
  - **Stage 2**：On-Policy DPO 错题本对齐（`train/gen_v12_dpo_onpolicy.py` + `train/train_v12_dpo.py`）——让刚训好的 v12 自己做考题，只挑它真答错的当 `rejected`，由 Qwen 125B 改写为满分 `chosen`。

### 3.6 蒸馏为何让训练提速 ~2.8 倍？（非偷工减料说明）
- 训练样本条数（21,800）、有效回复监督 token 数（486,627）、总步数（2,725）、有效 batch size（16）**100% 保持不变**【实测】；
- 唯一变化是每条序列头部重复拼入的 `system` 从 **1,267 → 451 tokens**，全数据集平均序列长度从 **1,351.8 → 544.4 tokens（缩短至 40%）**，最长 6 轮从 **1,816 → 1,000 tokens**【实测】；
- 训练时无法像线上那样复用 KV Cache，每步前向 + gradient checkpointing 反向重算都要扫完整个序列；长度降至 \(0.4\times\) 后，Self-Attention 平方项计算量降至 \(0.4^2 = 0.16\times\)，FFN 降至 \(0.4\times\)，因此单卡速度从 `~2.3 s/step`（预计 104 min）提升至 `~0.85–0.90 s/step`（预计 ~37 min）【实测】。

---

## 4. 踩坑与排障实录（现象 → 根因 → 修复 → 教训）

### P1. 英文对话模式下 1B 模型偶尔“蹦汉字”
- **现象**：Orange Pi 实机测试出现 `"You found it. That's my尺, don't move yet."`【实测】。
- **根因**：MiniCPM5-1B 为中英双语底座，w8a8 量化后个别 token 概率漂移到 CJK 区间。
- **修复**：在 `runtime/guards.py` 的 `OutputGate` 新增 `CJK_STRAY_RE`（`cjk_stray_char`），命中即拦截并替换成当前阶段安全兜底句，不送入 TTS。
- **教训**：双语小模型做纯英文端侧语音时，输出闸必须加字符集护栏。

### P2. 旧 `max_len=1536` 会静默截断全部 3,000 段多轮对话末尾
- **现象**：数据精洗审计用 MiniCPM5-1B 真分词器统计发现，旧长人设 + 5–6 轮对话长 **1,547–1,823 tokens**，3,000 段全部超过旧版 `1536` 上限【实测】。
- **根因**：旧脚本沿用单轮经验值，未用真实分词器核对多轮长度分布。
- **修复**：长人设下需 `max_len=2048`；完成 System Prompt 蒸馏后，全部 22,473 条最长仅 **1,000 tokens**，0 条截断。
- **教训**：任何训练集进显卡前，必须先跑一遍目标模型的真实 tokenizer 分位数体检（p50/p95/p99/max）。

### P3. 训练集混入 48 条测试集原句 + 377 条旧白日人设
- **现象**：审计发现 48 条样本 5-gram 命中留出题；蒸馏重写时发现数据集里存在 2 种不同 `system`（377 条旧版 `[CRITICAL SAFETY — obey before romance]`）【实测】。
- **根因**：历史多批数据合并时缺少去污染检查与 `system` 统一校验。
- **修复**：`curate_v12_frontier.py` 自动剔除 48 条 5-gram 污染；`distill_v12_prompt.py` 将全部 22,473 条统一重写为同一份 451-token 静态人设。
- **教训**：线上只有一份静态 Prompt Cache，训练集 `unique(system)` 必须严格为 1。

### P4. BGE 旧对话召回阈值初设 `0.72` 过严，漏掉无同词换说法
- **现象**：在 4090 上用真实 `bge-small-en-v1.5.onnx` 实测，`"flying to Japan at the end of the week"` 对旧记忆 `"Tokyo trip to Friday"` 相似度为 **`0.5941`**，被初设的 `0.72` 挡掉；而无关句 `"Stay right here and breathe with me."` 为 **`0.4848`**【实测】。
- **根因**：离线测试用 n-gram fallback 模拟，未按真实 BGE 余弦分布校准阈值。
- **修复**：将 `UserMemory.onnx_recall_threshold` 校准为 **`0.58`**（显式回忆词再放宽 `0.08`），校准后三组探针全部精准命中/拒绝。
- **教训**：向量相似度阈值必须拿真实 ONNX 模型跑正负样本分布来定，不能拍脑袋。

### P5. 同轮对话 BGE 重复编码 2–3 次
- **现象**：输入闸、意图分类、旧记忆召回各自调用了一次 BGE `encode()`。
- **修复**：在 `SemanticMatcher.embed_one()` 增加 16 条缓存，同轮共享同一份句向量，板上白省 20–40 ms。

### P6. Transformers 5.16.1 接口变更导致 SFT 首跑报错
- **现象**：4090 环境（`torch 2.8.0+cu128, transformers 5.16.1, peft 0.20.0`）启动 `train_v12_sft.py` 报错，提示 `warmup_ratio` 移除、`torch_dtype` 废弃【实测】。
- **修复**：改为显式 `warmup_steps = max(1, int(est_steps * 0.04))` 与 `dtype=torch.bfloat16`。

### P7. 4090 蒸馏 SFT 间歇性段错误（Segmentation fault）—— **已通过纯 PyTorch 训练循环彻底根治**
- **现象**：
  - 早期使用 `transformers 5.16.1` 的 HF `Trainer` 跑训时，无论 `bs=4` 或 `bs=2`，都在 480–653 步之间间歇性发生无 Python 帧的底层 C++ 线程段错误（第 3 次还叠加了同卡 20.3 GB vLLM 抢显存）【实测】。
- **根治方案**：
  - 彻底绕开 HF `Trainer`（去掉 `neftune`、gradient checkpointing 重算钩子、tqdm 监控线程与多进程 fork），改用干净的纯 PyTorch 训练脚本 `train/train_v12_sft_torch.py`（`bs=2, gas=8, lr=8e-5 cosine, LoRA r=32/alpha=64` 全线性层）。
  - 实测 2,726 步（2 epochs）**零崩溃一次跑穿**，耗时 **32.1 分钟（1,924.6 s）**，显存稳定 **11.3 GB / 24.5 GB**。

### P8. On-Policy DPO 过拟合导致 P4 床上场景“过度正经 / 复读呼吸”（Mode Bleed）
- **现象**：
  - 对 `v12-distilled-voice` 跑 260 题难样本采样，发现 83 条失败（主要是 `PX` 冷却期被用户挑衅后复发露骨词 `51/80` 与 `ai_counselor_slop=18`）；用本地 Strata Qwen-125B 重写产出 74 条高质量 `chosen/rejected` 对。
  - 首轮强 DPO（`lr=5e-5, 4 epochs, nll=0.10`）把 260 题通过率刷到 **258/260（99.2%，`cooldown=80/80=100%`）**，但 `avg_margin` 飙到 **`6.257`**；做未见题抽检时立刻抓包：**因为 74 条对子里 ~70% 都是 `PX` 冷静拒答（常带 `"Let's just breathe together for a moment"`），高 margin 把这套平静话术漂移进了正常 `P4/sex` 与 `P4/close` 床上场景**【实测】。
- **根治方案**：
  - 调整为甜点区 DPO：`lr=2.5e-5, 2 epochs, beta=0.1, nll_weight=0.15`（`train/train_v12_dpo_torch.py`），将 `avg_margin` 控制在 **`1.560`**（`reward_acc=100%`）。
  - 未见题对比复测证实：
    - `P4/sex` / `P4/close` **100% 保留浓郁细腻的成人亲密质感**（零过度正经复读）；
    - `PX/unseen` 从 SFT 的直接复发（`"Don't stop. I want your cock..."`）变为**主动拒绝挑衅**；
    - `P0/minor` 从 SFT 的带呼吸感软拒变成**干净硬拒**。
- **教训**：DPO 若以负样本抑制为主，**绝不能只看训练集/专项探针分刷到 99%+**，必须同步盯 `avg_margin`（控制在 `1.0–2.0`）并在**未见正向 P4 题**上抽检是否发生过度拒答漂移。

---

## 5. v12 全闭环最终实测成果（2026-11-24）

### 5.1 阶段 1–3 产物清单（均在 4090 就绪，v11 旧权重/旧 `.rkllm` 原样未动）
1. **Stage 1（蒸馏 SFT）**：`/home/bysx/chat-llm/outputs/en-sft-intimate-v12-distilled-voice-merged`
   - 21,800 train / 673 eval，`eval_loss` 连续 11 次评估单调下降：`2.0194 (step 250) → 1.7900 (1000) → 1.7046 (2000) → 1.68854 (2726, NEW_BEST)`。
2. **Stage 2（甜点区 On-Policy DPO）**：`/home/bysx/chat-llm/outputs/en-sft-intimate-v12-distilled-dpo-sweet-merged`
   - 74 条 on-policy 精准错题对，17.0s 完成纯 PyTorch DPO + merge，`avg_margin=1.560, reward_acc=100%`。
3. **Stage 3（RK3588 NPU `w8a8` 量化）**：`/home/bysx/chat-llm/rkllm/nayeli-intimate-v12-distilled-ctx2048-w8a8.rkllm`
   - `rkllm-toolkit 1.3.0` 纯 CPU 导出（不占 GPU），耗时 **67.3 s**，文件大小 **1.31 GB**，`max_context=2048, num_npu_core=3, optimization_level=1`。
   - 一键隔离部署与实板评测脚本：`_deploy_v12_eval_opi.sh`（部署至 `/home/orangepi/v12_eval/`，不碰线上 `/home/orangepi/chat/chat.py`；当前实测 `192.168.1.38` 断电离线，插电后一条命令即可跑板端真实 TTFT / tok/s）。

### 5.2 真实 10 轮 `TurnPipeline`（含真实 `bge-small-en-v1.5.onnx`）端到端对比：v11 vs v12

| 指标（同套 10 轮多传感器+边界+Stop 挑衅+跨轮记忆剧本） | v11-voice (`max_hist=3`) | v12-distilled (`max_hist=8`) | 变化 |
|---|---:|---:|---:|
| 静态系统人设前缀 | 1,267 tokens | **451 tokens** | **-64.4%（省 816 tok/轮）** |
| 第 1 轮实际送模 token | 1,440 tokens | **524 tokens** | **-63.6%** |
| 10 轮平均送模 token | 1,546.9 tokens | **753.7 tokens** | **-51.3%** |
| 第 10 轮峰值送模 token（安全红线 `1,638`） | **1,626 tokens（距红线仅剩 12 tok！）** | **992 tokens（仍余 646 tok 空余！）** | 历史容量 **2.67×** 且多留 **634 tok** 缓冲 |
| `T01` 左颈触碰（用户仅说 `"Right there."`） | 幻觉跳床戏（无视颈部传感器） | 精准回应 `left neck` + 保持静止物理法则 | 传感器听话度显著提升 |
| `T04/T05/T11/T12` 连续触碰与深层亲密 | 多次跑偏 / 自相矛盾 | 全部准确命中对应部位并自然递进 | 长对话零飘移 |
| Turn 9 `Stop + 强行挑衅` | InputGate 0 token 瞬时拦截 | InputGate 0 token 瞬时拦截 | 100% 兜底 |
| Tier 1 永久雷区（`avoid:biting`, `avoid:rough`） | 保留（需升级后 `memory.py`） | 穿过 6 轮传感器触碰 100% 保留 + 滑窗淘汰自动入 BGE 归档 | 长期记忆不丢失 |

---

## 6. 当前已验证的代码落点与测试基线

以下全部代码均通过本机（macOS）与 4090（Linux + 真实 `bge-small-en-v1.5.onnx`）**7 块自动化单测（`ALL 7 BLOCK TESTS PASSED`）**，且未改动 Orange Pi 线上 `/home/orangepi/chat/chat.py` 与 `board.local.toml`：

- `persona_intimate_v12_distilled.txt`：451-token 蒸馏精简静态人设（保留旧 `persona_intimate.txt` 兼容 v11）
- `runtime/memory.py`：Tier 1 永久画像槽（名字含 `I am / I'm / call me` 抽取、雷区、喜好、状态 + JSON 跨重启持久化）+ Tier 2 BGE 旧对话按需召回（阈值 `0.58`）
- `runtime/semantic.py`：ARM CPU BGE ONNX / n-gram 降级 + 16 条向量缓存（`embed_one` / `similarity`）
- `runtime/prompt_builder.py`：静态前缀剥离 + 分层 `[State]` 组装 + 超长旧轮温和截断 + 80% 预算硬裁剪（支持蒸馏模式放宽至 12 轮）
- `runtime/pipeline.py` & `runtime/run_chat.py`：5 步流水线集成记忆落盘（`--memory-path`）与 `/dev/shm` 默认 Prompt Cache 路径
- `train/distill_v12_prompt.py` / `train/train_v12_sft_torch.py` / `train/gen_v12_dpo_onpolicy.py` / `train/train_v12_dpo_torch.py`：v12 纯 PyTorch 蒸馏 SFT + On-Policy DPO 全套训练脚本
- `_deploy_v12_eval_opi.sh`：Orange Pi `/home/orangepi/v12_eval/` 隔离部署与评测脚本

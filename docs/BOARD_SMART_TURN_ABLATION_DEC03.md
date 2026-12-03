# Smart Turn Ablation Report — Orange Pi CM5（2026-12-03）

> Board：`orangepi@192.168.1.65` · `sofia-chat` · ASR = **SenseVoice**（英文 SKU）  
> 证据：`logs/asr_ab.jsonl`（tag `00-sensevoice` / `00-sensevoice-nost`）、`/tmp/sofia-chat.log`  
> 消融只动一项：`SOFIA_SMART_TURN` true ↔ false；其余旋钮固定。

---

## 1. 一句话结论

**关掉 Smart Turn 后，平均静音等待几乎不变，但体感抢话明显变差。**  
价值不在「把中位 vad_wait 再拧短」，而在 **挡住 soft endpoint / 文本 EoT 把未说完的开头当成整句交棒**。

当前板上配置：**Smart Turn = OFF**（用户消融后选择保持关）。若要以少抢话为优先，建议重新打开。

---

## 2. 消融设计

### 2.1 固定条件（两臂相同）

| 旋钮 | 值 |
|------|-----|
| ASR | SenseVoice |
| `SOFIA_ENDPOINT_SILENCE` | 0.28 s |
| `SOFIA_SOFT_ENDPOINT` | 0.2 s |
| `SOFIA_EOT` | true |
| `SOFIA_EOT_MIN` / `MAX` | 0.15 / 0.9 |
| Barge / AEC | asr mode / on |
| ENGAGE / MOOD | off |

### 2.2 唯一变量

| 臂 | tag | `SOFIA_SMART_TURN` | 窗口（约） |
|----|-----|-------------------|------------|
| **WITH** | `00-sensevoice` | **true** | 12:09–15:15（回退 SenseVoice 后、首次关 ST 前） |
| **WITHOUT** | `00-sensevoice-nost` | **false** | 15:15 后两段（含中途短暂 re-enable 后又关） |

Smart Turn 模型：HF [`pipecat-ai/smart-turn-v3`](https://huggingface.co/pipecat-ai/smart-turn-v3) → `smart-turn-v3.2-cpu.onnx`（~8.7MB INT8），路径 `models/smart-turn/`。

### 2.3 机制角色（便于解读指标）

```
静音出现
  → Soft endpoint (~0.2s)：出 partial，可触发投机/EoT 更新
  → 文本 EoT：按 partial 词法加长/缩短硬静音预算
  → Smart Turn（仅 WITH）：~0.1s 触发，对近 8s 音频打 p_complete
        high → 提前硬切（end）
        low  → 拉长等待（wait，最多 SMART_TURN_MAX_WAIT）
  → 硬端点：按当前 budget 收句 → ASR final → LLM
```

**预测：** 若 ST 主要负责「未说完多等」，WITHOUT 的中位 vad 未必变，但 **短开头被收成一轮** 会变多，体感=抢话。

---

## 3. 定量结果

### 3.1 主表（decoded 句级）

| 指标 | WITH ST | WITHOUT ST | Δ |
|------|---------|------------|---|
| decoded / empty | **182** / 90 | **59** / 17 | — |
| **vad_wait 中位** | **0.288 s** | **0.288 s** | **0** |
| vad_wait p10 / p90 | 0.256 / 0.480 | 0.224 / 0.544 | p10 略短、p90 略长 |
| vad_wait mean | 0.332 | 0.315 | −0.017 |
| ≤0.16 s（近 EOT_MIN） | 4.4% | **8.5%** | +4.1 pp |
| 0.22–0.30 s（贴 base） | 48.9% | 49.2% | ≈0 |
| >0.50 s（拉长等） | 9.3% | 13.6% | +4.3 pp（WITHOUT 样本较小） |
| speech&lt;2 s 占比 | 59% | 53% | — |
| ≤2 词短句占比 | 63% | 41% | 受内容分布影响，不作主结论 |
| 长句(≥2.5s)且 vad≤0.18 | 0 | 1 | 稀有 |
| SenseVoice decode 中位 | 0.143 s | 0.155 s | 无关 ST |

### 3.2 读表要点

1. **中位 vad_wait 完全相同（0.288）** → 用「平均等多久」做 ST 消融几乎无信息量；与「关 ST 延迟变差/变好」的朴素预期不符。  
2. **≤0.16% 在 WITHOUT 更高（4.4%→8.5%）** → 与更易提前收句一致，但 WITHOUT n=59，比例仍有抽样噪声。  
3. WITH 期日志可见大量 `[smart turn] p_complete=… end|wait`；WITHOUT 期 **0 条** smart turn 行（开关有效）。

---

## 4. 定性 / 体感（主结论所在）

### 4.1 用户体感

- **WITH：**「有一些停顿也不会被打断」——与 WITH 期 ST 频繁 `wait`（低 p_complete）一致。  
- **WITHOUT：**「抢话很严重」——与中位指标矛盾，但与 **短 commit** 案例一致。

### 4.2 关键案例（WITHOUT，`sofia-chat.log`）

**Case A — `well` 被收成整轮（典型抢话）**

| 时间 | 事件 |
|------|------|
| 15:30:20 | soft endpoint partial: `well` |
| 15:30:21 | `[ASR识别] 'well'` → `You [P1]: well`（speech **1.3s**，vad 0.32s） |
| 15:30:23 | 用户仍在说：`they appreciate that` 又进一轮 |

解读：句首填充词 + 短停顿 → soft/EOT 路径交棒并开回复；**没有 ST 的 `wait` 把预算拉长**。这不是「中位静音变短」，而是 **回合被切碎**。

**Case B — 不完整 soft 再提交**

- soft `this and` → 随后才 `he seemed a little bit quiet`  
- soft `and` 也曾单独出现在 WITHOUT 段  

说明 soft 层仍在激进出 partial；ST 关掉后缺少音频侧「还没说完」的制动。

### 4.3 指标为何「看不出」、体感却差

| 看中位 vad_wait | 实际体感 |
|----------------|----------|
| 多数句仍按 ~0.28s 硬切 | 少数关键句被切在 `well`/`and` |
| 切碎后每段自己的 vad 仍可≈0.28 | 用户感知是「话没说完她就接」 |
| 182 vs 59 样本下稀有事件比例不稳 | 单次坏案例即可毁掉对话感 |

**因此：ST 消融的正确主指标不是 med(vad_wait)，而是「未完成开头被 commit 的回合」+ 主观抢话，辅以 ≤0.16% 与 soft→短 You 链路。**

---

## 5. 结论与建议

| # | 结论 |
|---|------|
| 1 | Smart Turn **对中位端点静音无显著影响**（双臂 0.288s）。 |
| 2 | Smart Turn **对抢话/半截收句有可感知收益**（体感 + Case A 日志）。 |
| 3 | 收益机制更像 **incomplete → wait 制动**，而不是全面缩短首声。 |
| 4 | 仅用 latency 中位数验收 ST，会得出「没用」的错误结论（辛普森式：条件指标好看、体验差）。 |

**产品建议**

- 以自然对话、少抢话为优先 → **打开 Smart Turn**。  
- 若关 ST：应同时放宽 soft/EOT（例如提高 `SOFT_ENDPOINT`、避免把单字/填充词当 final），否则 0.28+soft0.2 会更「抢」。  
- 后续消融若重做：主指标改为  
  - soft partial 为 `well|and|I|so` 后 ≤1.5s 内出现 `You:` 的次数  
  - 同用户意图被拆成 ≥2 个 decoded 的比例  
  - 主观 抢话 Likert；med vad 仅作辅表。

---

## 6. 附录：当日相关上下文（非消融主文）

同日 ASR 引擎轮换（SenseVoice / zipformer / stream / moonshine / whisper）结论见 `docs/BOARD_ASR_AB_SMARTTURN_DEC03.md`：SenseVoice 为默认；stream EN 曾把 `hello can you hear me` 听成 `low can we` 后回退。  
消融在 SenseVoice 稳定后进行，**ASR 引擎不是本实验变量**。

### 时间线（ST 相关）

| 时间 | 事件 |
|------|------|
| 15:09 | `BASELINE_WITH_SMART_TURN` |
| 15:15 | `ABLATION_SMART_TURN_OFF` |
| 15:32 | 曾 re-enable（体感抢话后） |
| 15:38 | 用户再次要求关闭 → 当前 OFF |

### 原始数据位置

- `logs/asr_ab.jsonl` — tag `00-sensevoice` / `00-sensevoice-nost`  
- `/tmp/sofia-chat.log` — `[smart turn]` / `soft endpoint` / `You [` / `[计时]`  
- 配置：`config/board.local.toml`

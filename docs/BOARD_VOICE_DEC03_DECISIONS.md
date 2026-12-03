# 板端语音（2026-12-03）：技术难点、怎么选、证据

> Board：Orange Pi CM5 · `sofia-chat` · 英文 SKU  
> 关联：`BOARD_VOICE_ASR_LATENCY_DEC02.md`（延迟）、`BOARD_SMART_TURN_ABLATION_DEC03.md`（ST 消融全文）、`BOARD_ASR_AB_SMARTTURN_DEC03.md`（引擎轮换笔记）  
> 证据：`logs/asr_ab.jsonl`、板上 `/tmp/sofia-chat.log`

---

## 1. 当天目标

在已缩短端点静音（0.40→0.28）+ 文本 EoT + Smart Turn 的基础上：

1. 选一个可用的 **ASR 主力**（探针 + 真麦体感，防辛普森指标）  
2. 弄清 **「双工」到底有没有**  
3. 对 **Smart Turn 做消融**，用数据+体感决定去留  

---

## 2. 技术难点（按遭遇顺序）

### D1. 评价指标会骗人（辛普森）

| 难点 | 说明 |
|------|------|
| 现象 | zipformer-en 探针 exact + decode 最快，看起来「最好」 |
| 实质 | 大量 ≤2 词垃圾被 `USER_MIN_WORDS` 丢掉 → 体感「很多听不到」；EMPTY=0% 但有效检出差 |
| 选法 | 主指标改为：**探针命中 + decode + 过门控有效句**；不单看条件 exact |
| 结果 | 放弃「zipformer 当默认」 |

### D2. 流式双工 ≠ 音频双工

| 难点 | 说明 |
|------|------|
| 现象 | 麦 TTS 中仍开 + AEC + barge，容易被说成「已经双工」 |
| 实质 | `SOFIA_ASR_ENGINE≠stream` 时仍是端点后离线解码；`DuplexPump` 未接线；TTS 中 soft/投机被 `reply_active` 挡住 |
| 选法 | 分层描述：音频 listen-while-talk / 流式 ASR / 帧级泵；分别验收 |
| 结果 | 默认保持 SenseVoice 轮次制；stream 仅作实验臂 |

### D3. 双语 stream 杂音 + CJK→offline 放大灾难

| 难点 | 说明 |
|------|------|
| 现象 | stream 出 `声音偿`/`我`/`热剧声` → offline zipformer 编成英文小说腔仍开回 |
| 选法 | `FALLBACK_EMPTY_ONLY` + CJK→offline；但仍不可用 → **不把双语 stream 当主力** |
| 结果 | tag `06-stream-bilingual` 否定 |

### D4. EN-only streaming 域偏移

| 难点 | 说明 |
|------|------|
| 尝试 | HF/官方 `sherpa-onnx-streaming-zipformer-en-2023-06-21` → `models/asr-stream-en/` |
| 现象 | `hello can you hear me` → **`low can we`**；EMPTY 再走 offline 更乱 |
| 原因 | LibriSpeech/GigaSpeech 朗读域 vs 板麦+AEC 近讲 |
| 选法 | **回退 SenseVoice**；保留 EN 目录与 loader 优先逻辑，供以后换更好 EN-stream |
| 结果 | tag `07-stream-en` 否定 |

### D5. 延迟旋钮 vs 抢话

| 难点 | 说明 |
|------|------|
| 已做 | 静音 0.28、soft 0.2、EOT_MIN 0.15、Smart Turn ONNX |
| 误解 | 「VAD 变快了」——实际是 **尾静音预算** 变短，Silero 本身未加速 |
| 难点 | 中位 `vad_wait` 看不出 ST 作用，但关 ST 体感抢话严重 |
| 选法 | ST **消融**（只动 `SOFIA_SMART_TURN`）；主指标改为半截收句/体感，不以 med vad 一票否决 |

### D6. 板端工程摩擦

- 大包下载易超时 → 改 hf-mirror **单文件 int8**  
- `chat.py` 空字节脆弱 → 改配置/补丁前备份  
- `SOFIA_LOG=debug` 时 `[ASR识别]` 曾被 `log.clean()` 挡掉 → 改为 debug 也打印，便于自查  

---

## 3. ASR 引擎怎么选（决策表）

探针：`can you hear me` / `what's going on` / `say something`

| 引擎 | 优点 | 硬伤 | 决策 |
|------|------|------|------|
| **SenseVoice** | 探针可 exact；幻觉相对收敛；decode~0.13s | 漏词/EMPTY/短碎片 | **默认主力** |
| zipformer-en offline | 快、探针好看 | 短垃圾→门控像没听到 | 否（辛普森） |
| stream 双语 | 快、不空 | 杂音、CJK | 否 |
| stream EN-only | 无 CJK | 域偏移听成 `low can we` | 否 |
| moonshine tiny/base | 自然 | EMPTY 极高 | 否 |
| whisper-tiny-en | 探针 exact 高 | 慢 + tag 幻听 | 否 |

**选定：SenseVoice。** 真双工/更好 EN-stream 列为后续，不阻塞当前 SKU。

---

## 4. Smart Turn 消融（摘要）

全文与案例见 **`BOARD_SMART_TURN_ABLATION_DEC03.md`**。

| | WITH | WITHOUT |
|--|------|---------|
| decoded | 182 | 59 |
| med `vad_wait` | **0.288** | **0.288** |
| 体感 | 停顿常不被打断 | **抢话严重** |
| 日志 | 有 `p_complete … wait/end` | soft `well` → 整轮 `You: well`，用户还在说 |

**决策：保留 Smart Turn（默认开）。**  
收益 = incomplete 制动，≠ 平均静音。验收勿只看中位 latency。

模型来源：Hugging Face `pipecat-ai/smart-turn-v3` / `smart-turn-v3.2-cpu.onnx`。

---

## 5. 当前推荐板上旋钮（决策快照）

```toml
SOFIA_ASR_ENGINE = "sensevoice"
SOFIA_ENDPOINT_SILENCE = 0.28
SOFIA_SOFT_ENDPOINT = 0.2
SOFIA_EOT = true
SOFIA_EOT_MIN = 0.15
SOFIA_SMART_TURN = true
SOFIA_BARGE_IN_MODE = "asr"
SOFIA_ENGAGE = false
SOFIA_MOOD_CHECK = false
SOFIA_COMPANION_SPECULATION = false   # 若仍关着则保持
```

---

## 6. 未做完 / 显式不做

- 不上云端 S2S 全双工（算力/形态不匹配）  
- 不把双语/当前 EN stream 当默认  
- DuplexPump 接线、更好 EN streaming、语义 EoT 与 soft 填充词门控加强 — backlog  
- Smart Turn 关着时若强行使用，应同步放宽 soft/EOT，否则抢话会回潮  

---

## 7. 证据索引

| 材料 | 路径 |
|------|------|
| 延迟问题集 | `docs/BOARD_VOICE_ASR_LATENCY_DEC02.md` |
| ST 消融报告 | `docs/BOARD_SMART_TURN_ABLATION_DEC03.md` |
| 引擎轮换+基线笔记 | `docs/BOARD_ASR_AB_SMARTTURN_DEC03.md` |
| 问题总账 | `docs/PROBLEMS_AND_FIXES.md` §H / §I |
| A/B 原始行 | 板上 `logs/asr_ab.jsonl` |

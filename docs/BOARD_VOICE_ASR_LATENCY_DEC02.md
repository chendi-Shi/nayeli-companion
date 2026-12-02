# 板端语音链路：遇到的问题与技术点（2026-12-02）

> Board：Orange Pi CM5 · `sofia-chat` 双工路径 · 英文 SKU  
> 写法对齐 `docs/PROBLEMS_AND_FIXES.md`：**现象 → 原因 → 技术点/修法 → 结果**  
> 证据：板上 `journalctl -u sofia-chat` 的 `[计时]` / `[asr]` 行。【实测】除非另标。

---

## 总览

| # | 问题 | 技术点 | 结果（摘要） |
|---|---|---|---|
| 1 | 流式 ASR 几乎 EMPTY /「听不到」 | 帧增益 + 麦 PGA + peak-norm | 有字可进；仍偶发 EMPTY |
| 2 | 中文碎片 → 英文乱译 → 假轮次 / 话多 | Recognize≠reply；EMPTY-only 兜底；peak 门 | 假轮次明显下降 |
| 3 | 自说自语（投机回复） | 关 companion speculation；ENGAGE/MOOD 关 | 自发话基本停 |
| 4 | 首声慢（~2s） | 缩短 endpoint + 首句早进 TTS；（投机曾开后关） | 首声中位 ~1.97→~1.69s |
| 5 | 尾静音一刀切 / 语义未说完 | 文本 EoT + Smart Turn ONNX | 模型已装并启用 |

---

## 1. 听不到 / ASR EMPTY

### 现象
- VAD 能起，但 final 常是 `EMPTY` 或单音节碎片（`i` / `y` / `what`）。
- 麦 peak RMS 常见 **0.005–0.04**（安静近讲）。

### 原因
- 流式 zipformer 对低 peak 更易空转；离线路径有 peak-normalize，流式 initially 喂的是弱原始帧。
- ES8390 捕获增益偏保守。

### 技术点
| 点 | 做法 |
|---|---|
| 流式输入增益 | `stream_asr.accept()` 乘 `SOFIA_ASR_STREAM_GAIN`（曾 16→更高） |
| 离线峰值归一 | `ASR_NORM_MAX_GAIN` 提到 **24** |
| 硬件 PGA | `dual_mic_stream` `CAPTURE_GAIN_DB` **30.5→33.5** |
| 静音峰门（可回落） | `SOFIA_ASR_MIN_PEAK_RMS`（一度 0.012，后为小声收到降到 ~0.006） |

### 结果
- 真话轮可出字；高 peak 仍 EMPTY 时需另查（回声/门控/引擎）。【实测·进行中】

---

## 2. 假轮次 / 乱说话（False turn）

### 现象
- 双语流式吐中文碎片 → 离线 zipformer-en 乱译成英文 → 模型开回。
- filler / 乱码（`was gone the`、`constanti`）也会进回复。
- 能量触发 ≠ 用户真要说话。

### 原因
- **识别成功 ≠ 应该回复**；把 ASR 输出直接当 turn。
- CJK→EN 兜底把噪声变成「合法英文」。

### 技术点（前沿闸门栈）
| 点 | 做法 |
|---|---|
| Recognize ≠ reply | `sofia_rag.keep_utterance`：内容词门槛、filler/mush 拒识、过短乱码拒 |
| 语言闸 | `SOFIA_ASR_STREAM_FALLBACK_EMPTY_ONLY`：仅 EMPTY 才离线；CJK/噪声直接丢 |
| Energy ≠ intent | `SOFIA_ASR_MIN_PEAK_RMS`：过弱非 ack 清掉 |
| 自发话关断 | `ENGAGE` / `MOOD` / nudge 关 |

### 结果
- 日志可见 `stream reject (no fallback)` / `asr drop`；假英文轮次大幅减少。【实测】

---

## 3. 自说自语

### 现象
- 无人明确说话时机器人突然开讲；或 soft-endpoint 上 ASR mush 触发回复。

### 原因
- Soft-endpoint **投机 LLM**（`SOFIA_COMPANION_SPECULATION`）在 partial 上开跑；partial 差就自说自话。
- Engage/mood 罐头也会主动开口。

### 技术点
- `SOFIA_COMPANION_SPECULATION = false`（亲密相位也不投机）。
- Engage/mood 保持关闭。
- 与 §2 闸门叠加：mush 进不了 `start_reply`。

### 结果
- 自发话基本消失；代价是 LLM 不再藏进 VAD 等待。【实测】

---

## 4. 延迟（首声）

### 现象
- 改前首声中位约 **1.97s**（n=18，约 11:00–15:35）。
- 用户体感「慢半拍」。

### 原因（关键路径，非简单相加）
```
人停话 → VAD/endpoint 等静音 → ASR final → 启回复 → LLM 首句 → TTS 首包 → 出声
```
阶段有重叠；最大可控头常是 **尾静音预算**。

### 技术点
| 点 | 配置/代码 | 意图 |
|---|---|---|
| 缩短硬静音 | `SOFIA_ENDPOINT_SILENCE` 0.40→**0.28** | 少等 ~0.12s |
| 软端点 | `SOFIA_SOFT_ENDPOINT=0.2` | 提前做 partial /（曾）投机 |
| 文本 EoT | `SOFIA_EOT` + `turn_end.silence_budget`；`EOT_MIN=0.15` | 说完更快切、没说完多等 |
| 首句早 TTS | `FIRST_CHUNK_CHARS=3`、`FIRST_CHUNK_WORDS=5`、`MIN_SENTENCE_CHARS=10`；`pop_sentence(first=True)` | LLM∥TTS |
| 投机（已关） | companion speculation | 曾把 LLM 藏进 VAD；因 §3 关闭 |

### 结果（中位【实测】）

| 阶段 | 改前 | 现在（16:25+，n=44） | Δ |
|---|---:|---:|---:|
| VAD 静音 | 0.45s | 0.29s | **−0.16s** |
| ASR | 0.10s | 0.14s | +0.04s |
| LLM 首 token | 0.32s | 0.29s | −0.03s |
| TTS 首包 | 0.55s | 0.50s | −0.05s |
| **首次出声** | **1.97s** | **1.69s** | **−0.28s** |
| 整轮 | 5.06s | 4.47s | −0.59s |

说明：主要赢在 **VAD/endpoint**；ASR 因离开纯流式高峰反而略慢；投机关闭后 LLM-hide 红利不在当前数据里。

---

## 5. 语义 End-of-Turn（落地清单第 5 项）

### 现象
- 固定静音：短停会切半句，或完整句仍傻等。
- 日志：`smart turn disabled: … File doesn't exist`。

### 技术点
| 点 | 做法 |
|---|---|
| 文本 EoT | `turn_end.py` 词法规则调 `eot_state.budget`（已有） |
| 音频 Smart Turn | Pipecat `smart-turn-v3.2-cpu.onnx`（~8.7MB INT8）→ `models/smart-turn/` |
| 接线 | `SOFIA_SMART_TURN=true`，pause~0.1s 异步推理；complete 提前硬切，incomplete 拉长至 `MAX_WAIT≈1.0s` |

### 结果
- 模型 SHA 对齐 HF；venv 冒烟 `submit` OK；重启后无 disabled 日志，Ready。【实测】
- 真实对话 A/B 质量仍待继续看日志 `[smart turn] p_complete=…`。【未试·充分】

---

## 配置快照（板上 `board.local.toml` 相关键）

```toml
# ASR / 闸
# SOFIA_ASR_ENGINE = sensevoice | zipformer-en | stream   # 按轮次切换过
SOFIA_ASR_MIN_PEAK_RMS = 0.006          # 曾用 0.012
# SOFIA_ASR_STREAM_FALLBACK_EMPTY_ONLY = true

# 延迟
SOFIA_SOFT_ENDPOINT = 0.2
SOFIA_ENDPOINT_SILENCE = 0.28
SOFIA_EOT = true
SOFIA_EOT_MIN = 0.15
SOFIA_EOT_MAX = 0.9
SOFIA_ENDPOINT_TAIL_KEEP = 0.2
SOFIA_MIN_SENTENCE_CHARS = 10
SOFIA_FIRST_CHUNK_CHARS = 3
SOFIA_FIRST_CHUNK_WORDS = 5
SOFIA_COMPANION_SPECULATION = false
SOFIA_SPEC_MIN_WORDS = 4

# 语义 EoT
SOFIA_SMART_TURN = true
SOFIA_SMART_TURN_TRIGGER_S = 0.1
SOFIA_SMART_TURN_MAX_WAIT = 1.0
SOFIA_SMART_TURN_THRESHOLD = 0.5
```

麦：`CAPTURE_GAIN_DB = 33.5`（`dual_mic_stream`）。

---

## 未闭环 / 下一步

1. SenseVoice/离线在 **高 peak** 仍 EMPTY → 查回声门控、引擎、是否需英文流式模型。
2. 投机与自说自话的折中：只对高置信 partial / voiceprint 通过后再投机。【未试】
3. Smart Turn 真实对话 A/B（切半句率 vs 首声）。
4. `chat.py` 历史 null-byte 损坏风险：改文件前后校验、备份。【经验】

---

## 相关本地笔记（工作区 `board_sync/`）

- `NOTES_FALSE_TURN_GATES.md`
- `NOTES_STREAM_ASR_GAIN.md`
- `DUPLEX_EDIT_GUIDE.md`

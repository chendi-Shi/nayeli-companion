# 板端 ASR A/B + Smart Turn 对照基线（2026-12-03）

> Board：`orangepi@192.168.1.65` · `sofia-chat`  
> 用途：记下当日对话结论；**下一步关 Smart Turn 做对照**（尚未关）。  
> 证据：`/home/orangepi/chat/logs/asr_ab.jsonl`、`/tmp/sofia-chat.log`、`logs/debug-053bb3.log`

---

## 当前运行基线（WITH Smart Turn）— 记录时刻 ~15:09 CST

| 项 | 值 |
|----|-----|
| `SOFIA_ASR_ENGINE` | **sensevoice**（已定主力） |
| `SOFIA_ASR_AB_TAG` | `00-sensevoice` |
| `SOFIA_LOG` / `SOFIA_AUDIO_LOG` | `debug` / `2` |
| `SOFIA_ENDPOINT_SILENCE` | **0.28**（原 board.toml 0.4） |
| `SOFIA_SOFT_ENDPOINT` | **0.2** |
| `SOFIA_EOT` | true；`EOT_MIN=0.15`；`EOT_MAX=0.9` |
| `SOFIA_SMART_TURN` | **true**（对照前保持开） |
| Smart Turn 模型 | HF `pipecat-ai/smart-turn-v3` → `smart-turn-v3.2-cpu.onnx`（~8.7MB INT8） |
| 模型路径 | `models/smart-turn/smart-turn-v3.2-cpu.onnx`（板上 2026-12-02 16:46 装入） |
| Barge | `SOFIA_BARGE_IN_MODE=asr`；AEC on |
| ENGAGE / MOOD | local 关 |

日志自看：

```bash
tail -f /tmp/sofia-chat.log | grep -E 'ASR识别|计时|asr:|You \[|soft endpoint|barge|EMPTY|smart'
```

---

## ASR 引擎轮换结论（同日）

探针：`can you hear me` / `what's going on` / `say something`  
评价维度：探针命中 + decode + **有效检出**（过门控、非短垃圾）— 避免辛普森悖论。

| Tag | 引擎 | 结论 |
|-----|------|------|
| 00 | SenseVoice | **最不差的默认**：探针可 exact；偶发漏词/EMPTY/短碎片；decode ~0.13s |
| 01 | zipformer-en offline | 探针+速度好看；大量 ≤2 词垃圾被 `USER_MIN_WORDS` 丢掉 → 体感「听不到」 |
| 02 | stream 双语 | 快、不空；杂音/糊句 + 偶发 CJK |
| 03/05 | moonshine tiny/base | 命中时自然；**EMPTY 很高**（tiny~60%、base~42%） |
| 04 | whisper-tiny-en | 探针 exact 高；慢 ~0.30s + `(Music)`/`(mumbling)` 幻听 |
| 06 | stream 双语再开 | CJK→offline fallback 刷屏，不可用 |
| 07 | stream EN-only（2023-06-21） | **更差**：`hello can you hear me` → `low can we`；EMPTY 再被 offline zipformer 编小说腔 |

**已回退 SenseVoice。** Stream 路径代码保留；`models/asr-stream-en/` 仍在板上，默认 loader 优先 EN 目录（仅当 `SOFIA_ASR_ENGINE=stream`）。

---

## 双工现状（对话共识）

- **音频双工**：麦 TTS 中仍开 + AEC + barge — 有  
- **流式 ASR 双工**：代码有，当前关（sensevoice 离线收句）  
- **DuplexPump**：未接线  
- 抢话体感：主要来自 **静音预算变紧**（0.28 + EOT_MIN 0.15 + Soft 0.2 + Smart Turn），不是 VAD 模型变快  

EoT = 文本规则调静音预算（无模型）；Smart Turn = 音频 ONNX 预测说完没。

---

## WITH Smart Turn 统计快照（2026-12-03 ~15:10，够做对照）

SenseVoice `00-sensevoice` 自 12:09 回退以来（`asr_ab.jsonl`）：

| 指标 | 值 |
|------|-----|
| decoded / empty | **182** / 90 |
| `vad_wait` 中位 | **0.288s**（贴近 base 0.28） |
| `vad_wait` ≤0.16（近 EOT_MIN 抢切） | **8/182 ≈ 4%** |
| `vad_wait` 0.22–0.30 | **89/182 ≈ 49%** |
| `vad_wait` >0.50（拉长等） | **17/182 ≈ 9%** |
| 长句 speech≥2.5s 且 vad≤0.18 | **0** |
| 日志里 Smart Turn | 常见 `p_complete≈0.97 end`，也有 `0.04/0.11/0.23 wait` |

体感「停顿也不一定被打断」与数据一致：多数仍按 ~0.28s 收；未说完时 Smart Turn/EoT 会 **wait 拉长**，极少打到 0.15s 地板。

对照数据量：**vad_wait / 抢切 已够**；探针 exact 仍偏少（另说）。关 Smart Turn 后重点比：≤0.16 比例、>0.50 比例、中位 vad、半截长句是否变多。

---

## 下一步：关 Smart Turn 对照（待做）

**对照假设（按上面快照修正）：** 关 Smart Turn 后，「未说完多等」可能变少（>0.50 下降），中位或许仍≈0.28；若抢话主要来自 Soft/EOT_MIN 而非 ST，体感差不大。

### 操作清单（等会执行）

1. 在 `board.local.toml` 设 `SOFIA_SMART_TURN = false`（保留 EOT / 0.28 / soft）。  
2. `SOFIA_ASR_AB_TAG = "00-sensevoice-nost"`（或类似），`asr_ab.jsonl` 写一行 `switch` marker。  
3. 重启 `chat.py`，确认启动日志无 Smart Turn / 或 `[smart turn disabled]`。  
4. 同一套探针 + 一句「说到一半停顿再接」长句；对比：
   - `vad wait` / `[计时]` 首次出声  
   - 是否仍被 mid-thought 切断  
   - 探针 ASR 文本（应仍为 SenseVoice，与 Smart Turn 无关）  
5. 记 WITH vs WITHOUT 表后，按需决定是否永久关、或只放宽 `EOT_MIN`/`ENDPOINT_SILENCE`。

### 回滚

`SOFIA_SMART_TURN = true` + 重启即可（模型文件不动）。

---

## Ablation result（2026-12-03）

| | WITH ST | WITHOUT |
|--|---------|---------|
| decoded | 182 | 27 |
| med `vad_wait` | 0.288 | **0.288（相同）** |

**结论：** 中位静音看不出差异，但关 ST 后体感抢话严重。日志证据：soft endpoint `well` → 直接交棒 `You: well`（speech 1.3s），用户还在继续（随后 `they appreciate that`）。Smart Turn 的价值主要是 **挡住「未说完就被 soft/EOT 收句」**，不是把平均等待从 0.28 再拧一刀。已重新打开 ST。

---

## 相关文件

- 延迟总文档：`docs/BOARD_VOICE_ASR_LATENCY_DEC02.md`  
- 假轮次门：`board_sync/NOTES_FALSE_TURN_GATES.md`  
- 流式接线：`board_sync/DUPLEX_EDIT_GUIDE.md`、`board_sync/stream_asr.py`（已支持 `asr-stream-en`）  
- 板上：`config/board.local.toml`、`logs/asr_ab.jsonl`、`turn_end.py`、`smart_turn.py`

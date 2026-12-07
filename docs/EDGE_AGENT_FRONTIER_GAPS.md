# 端侧 Agent：前沿怎么上板 vs Nayeli gap

与 [`FRONTIER_PARITY_EVAL.md`](../../nayeli-companion/docs/FRONTIER_PARITY_EVAL.md) 分工：那边管 **v13 模型质量**；本篇管 **Agent 怎么上板**。

## 前沿三类上板

| 模式 | 做法 | 代表 | 对 Nayeli |
|------|------|------|-----------|
| A 全离线一体 | ASR+tool-LLM+TTS 全在板 | TRON1 / WALL-E / Reachy+Strands (Jetson) | RK3588 再跑 ReAct 抢 NPU，不走 |
| B 意图短路 | 命令/事实不经 LLM；闲聊才 LLM | Gimbal / 座舱 ASR-RAG | **要对齐** |
| C 嘴脑分离 | 嘴本地说；工具脑可异地异步 | LiveKit / Hermes+RKLLM | **已选**，须默认跑通 |

## Nayeli 现状

- **板上强：** SenseVoice + barge/AEC + v13→Kokoro + `sofia_rag` 相位/本地 SQLite。
- **脑在 Mac：** `companion_agent` / `agent_service`（工具、关系、agenda）；板只吃 brief→`[NOTES]`。
- **历史缺口：** `SOFIA_AGENT_*` 默认关；无 `memory/sync`；无板上意图短路；AB-11/12 待实机。

## Gap → 本轮收敛

| # | Gap | 收敛 |
|---|-----|------|
| 1 | 默认未上板 | [`board_sync/board.local.agent_brief.snippet`](../board_sync/board.local.agent_brief.snippet) 开 BRIEF/JOBS/PROACTIVE，`CLOUD_CHAT=false`，URL→Mac `:8765/v1` |
| 2 | 断 Mac 无工具 | [`board_sync/intent_bypass.py`](../board_sync/intent_bypass.py) 本地时间/停/WiFi 等短路 brief |
| 3 | 记忆双脑 | `agent_brief.sync_shareable` → `POST /v1/memory/sync`；jobs/brief 带 `shareable_facts` |
| 4 | 嘴策略打架 | snippet 强制 `SOFIA_CLOUD_CHAT=false` |
| 5 | 真双工 / 全离线 ReAct | **不做**（文档化；算力留给 v13+Kokoro） |
| 6 | 文档缺口 | 本文件 |

## 验收

板上说话仍只 v13；工具题能出 NOTES；断 Mac 时短路仍可用；主动一轮依赖 Mac agenda tick。

## Badcase

板：[`board_sync/NOTES_AGENT_BRIEF_BADCASES.md`](../board_sync/NOTES_AGENT_BRIEF_BADCASES.md)  
TG：[`COMPANION_AGENT_BADCASES.md`](COMPANION_AGENT_BADCASES.md)

# Companion Agent（nayeli-work 成品）

可求职演示的 **Telegram 陪伴 Agent**：多步工具脑 → brief JSON → **PersonaReply** 开口。不 fork [girl-agent](https://github.com/AnnenkovLabs/girl-agent)（许可禁商用/竞品克隆）；分层思路对照 Pulse / ai-companion。

## 硬约束

- Agent **永不进嘴**：只输出 brief（bullets / decision / presence / delay）。
- 文本嘴：`persona_reply.render_reply`；板上语音后接仍走 brief → v13 → Kokoro。
- 禁止用云聊旁路当出口（等价 `SOFIA_CLOUD_CHAT=false`）。

## 分层

```
Telegram / HTTP
    → companion_agent.agent (ReAct tools)
    → relationship (scores, stage, sleep/busy, hold_silence)
    → memory_layers (facts / emotional / milestones / commitments)
    → agenda (proactive queue, cooldown + daily cap)
    → brief JSON (sanitized)
    → PersonaReply (text)   [board later: v13 TTS]
```

包路径：[`companion_agent/`](../companion_agent/)。Badcase 台账：[`COMPANION_AGENT_BADCASES.md`](COMPANION_AGENT_BADCASES.md)。

## 板上后接

公司仓 `agent_brief.py` 已可轮询 Mac 上的 `/v1/jobs` + `/v1/proactive`。本仓 HTTP API 兼容同一形状；板上开关默认仍关，验收以 Telegram 为准。

## 许可

自有模块与存储格式；对照开源只学分层，不复制 girl-agent 源码。

## 端侧 gap

见 [EDGE_AGENT_FRONTIER_GAPS.md](EDGE_AGENT_FRONTIER_GAPS.md)。板上开关见 `board/board.local.agent_brief.snippet`。

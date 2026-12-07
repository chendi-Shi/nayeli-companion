# 板上 Agent brief badcase（摘要）

完整台账在公司仓：`chat-llm-develop/docs/BOARD_AGENT_BRIEF_BADCASES.md`。  
链路：Agent → `[NOTES]` → **v13 口语** → Kokoro（Agent 永不进 TTS）。  
端侧 gap：[`docs/EDGE_AGENT_FRONTIER_GAPS.md`](../docs/EDGE_AGENT_FRONTIER_GAPS.md)。

| ID | 现象 | 修法 | 状态 |
|----|------|------|------|
| AB-01 | 代她说话 / 散文进嘴 | 剥 prose keys；禁云聊当出口 | 已防 |
| AB-02 | bullets 撑爆 prompt | 条数/单条/总长截断 | 已防 |
| AB-03 | 非法 decision/hint | 回落 none/short；use_scene_* | 已防 |
| AB-04 | 非 JSON 字符串 | validate → None | 已防 |
| AB-05 | 等 Agent 拖首声 | WAIT_MS 空 NOTES 继续 | 已防 |
| AB-06 | barge 后 NOTES 漏轮 | discard + take 一次消费 | 已防 |
| AB-07 | soft/hard 文本不一致 | hard 再 kick_and_await | 已防 |
| AB-08 | 无 URL/离线仍开 | enabled 三条件 | 已防 |
| AB-09 | 传感器出板 | 仅 companion_cloud_context | 已防 |
| AB-10 | CLOUD_CHAT 抢嘴 | snippet：`SOFIA_CLOUD_CHAT=false` | 已防（运维） |
| AB-11 | 复读 bullet 腔 | NOTES 头 `do not change voice`；剥 prose | **离线已验**；听感待 `.53` 上电 |
| AB-12 | 5xx/慢 → 常空 | 失败降级空 NOTES；bypass 可顶 | **离线已验**；实机待 `.53` |
| AB-13 | 默认关当已上线 | `board.local.agent_brief.snippet` 默认开 | 已防 |
| AB-14 | job 未完成进本轮 | 本轮只 take_pending | 已防 |
| AB-15 | 跨轮 NOTES 过期 | PENDING_TTL | 已防 |
| AB-16 | 断 Mac 无工具题 | `intent_bypass` 时间/停/WiFi/who | 已防 |
| AB-17 | 板记忆不同步 Mac | `sync_shareable` + jobs `shareable_facts` | 已防 |

真 Agent：`python3 -m companion_agent`（或 `agent_service/server.py`）→ `http://<mac>:8765/v1`。

上板：`board_sync/deploy_agent_bridge.sh`（需 `.53` 可达）。

日志：`journalctl -u sofia-chat | grep brief`

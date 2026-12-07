# Companion Agent badcases（Telegram 成品台账）

格式：**ID | 现象 | 根因 | 修法 | 状态 | 回归**

规则：发现/修复问题先记一行再合代码。板上语音系列见 [`board_sync/NOTES_AGENT_BRIEF_BADCASES.md`](../board_sync/NOTES_AGENT_BRIEF_BADCASES.md)（AB-01…15）。

| ID | 现象 | 根因 | 修法 | 状态 | 回归 |
|----|------|------|------|------|------|
| TG-01 | Agent 散文直出进聊天 | brief 含 reply/message 等 prose key；通道误用 Agent 文本 | `_strip_brief` 剥 prose；通道只用 `PersonaReply.render_reply`；`/v1/reply` 同样消毒 | 已防 | `tests/test_agent.py::test_strip_prose` + `test_persona_no_agent_prose` |
| TG-02 | 睡眠仍秒回 | presence 未驱动 delay；Telegram 未 sleep | `sample_delay_s(sleep/busy)` + `channel_telegram` 在发送前 `time.sleep(reply_delay_s)`（`COMPANION_MAX_DELAY_S` 封顶） | 已防 | `test_delay_present`；手测关 DEMO_FAST |
| TG-03 | 主动刷屏 | agenda 无冷却/日上限 | `COOLDOWN_S` + `DAILY_CAP` + `take_proactive` 门禁；Telegram proactive 循环复用 | 已防 | `test_agenda_enqueue`；压测 idle tick |
| TG-04 | stage 永不升级 | stage 钉死默认值 | `maybe_advance_stage` 按 warmth/turns 逐步升降；默认起点 `cold` | 已防 | `test_stage_advances` |
| TG-05 | 记忆串号跨 chat | 全局单文件 state | `relationship_{id}.json` / `memory_layers_{id}.json`；tools TLS `chat_id` | 已防 | `test_memory_isolation` |
| TG-06 | hold_silence 后仍回 | 通道忽略 decision | `decision==hold_silence` → 不调用 PersonaReply、不 send | 已防 | `test_hold_silence_path` |
| TG-07 | token/5xx 拖垮 bot | getUpdates/send 异常未降级 | long-poll catch → sleep retry；handle 失败发一句模糊兜底，不崩溃 | 已防 | 断网手测 / 假 token |
| TG-08 | 工具幻觉（未调用却声称已查） | Persona 自由发挥 | system 约束「NOTES 无则不声称」；无 KEY 模板只拼 bullets；无 hit → decision none | 已防 | friday 规则多步 + 无 KEY 模板回复 |
| TG-09 | 演示延迟过长像卡死 | 生产级小时延迟不适面试 | 默认 `COMPANION_DEMO_FAST=1` 缩短分布；文档说明关法 | 已防 | README 演示脚本 |
| TG-10 | `/v1/jobs` 与 Telegram 双脑不一致 | 通道绕开 run_agent | Telegram 与 HTTP 均走同一 `run_agent` + PersonaReply | 已防 | 同句对比 `/v1/reply` 与 bot |

## 记录模板（新行）

```
| TG-XX | 现象 | 根因 | 修法（文件/函数） | 待修/已防 | 如何回归 |
```

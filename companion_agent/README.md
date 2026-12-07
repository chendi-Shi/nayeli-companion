# companion_agent

Telegram-first companion Agent for portfolio demos.

- **Brain**: ReAct tools → sanitized brief JSON (never spoken prose)
- **Mouth**: `PersonaReply` (template offline; OpenAI-compatible if `LLM_*` set)
- **Retention**: relationship scores + stage, sleep/busy delay, layered memory, proactive agenda
- **Badcases**: [`docs/COMPANION_AGENT_BADCASES.md`](../docs/COMPANION_AGENT_BADCASES.md)

## Quick start

```bash
cd /path/to/nayeli-work
export COMPANION_DEMO_FAST=1          # short delays for demos (default)
# optional richer mouth:
# export LLM_BASE_URL=https://api.openai.com/v1
# export LLM_API_KEY=sk-...
# export LLM_MODEL=gpt-4o-mini

# unit tests (no Telegram token needed)
python3 companion_agent/tests/test_agent.py
python3 companion_agent/tests/test_companion.py

# HTTP brain
python3 -m companion_agent            # :8765

# Telegram bot
export TELEGRAM_BOT_TOKEN=...         # from @BotFather
python3 -m companion_agent.telegram_bot
```

### One-shot local reply (no Telegram)

```bash
python3 - <<'PY'
from companion_agent.agent import run_agent
from companion_agent.persona_reply import render_reply
from companion_agent import relationship as rel
rel.save(rel._default(), chat_id="demo")
log=[]
brief=run_agent("what time is friday dinner?", "", log_lines=log, chat_id="demo")
print("BRIEF", brief)
print("SAY", render_reply("what time is friday dinner?", brief, chat_id="demo"))
print("LOG", log)
PY
```

## Interview demo script (3 arcs)

1. **Tool chain** — ask `what time is our friday dinner?`  
   Expect: log shows `lookup_fact` + `get_time`; reply mentions Harbor / 19:00; brief has **no** `reply` key.

2. **Cold → delay / conflict** — spam `answer me right now` then `hey`  
   Expect: annoyance up; may `hold_silence` or longer `reply_delay_s`; stage not stuck forever after warm turns (`I miss you thank you`).

3. **Memory + proactive** — `remind me about the interview tomorrow` then wait (lower idle for demo):
   ```bash
   export AGENT_PROACTIVE_IDLE_S=30 AGENT_PROACTIVE_COOLDOWN_S=10 AGENT_AGENDA_TICK_S=15
   ```
   Expect: commitment stored; later check-in message (bot) or `POST /v1/agenda/tick` + `GET /v1/proactive?chat_id=...`.

## Hand-test checklist

- [ ] Cold open → warm lines → stage leaves `cold`
- [ ] Night/sleep presence increases delay (or silence)
- [ ] Next-day / idle proactive one-liner (cap + cooldown)
- [ ] Old commitment recalled / nudged
- [ ] Two chat_ids do not share facts (TG-05)

## Env

| Var | Meaning |
|-----|---------|
| `TELEGRAM_BOT_TOKEN` | Bot API token |
| `COMPANION_DEMO_FAST` | `1` short delays (default); `0` production-scale |
| `COMPANION_MAX_DELAY_S` | Cap sleep before send (default 120) |
| `AGENT_HOST` / `AGENT_PORT` | HTTP bind |
| `AGENT_PROACTIVE_*` | idle / cooldown / daily cap / tick |
| `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL` | optional PersonaReply + cloud tools |

## API (HTTP)

- `POST /v1/jobs` `{text, chat_id?}` → `{job_id}`
- `GET /v1/jobs/{id}`
- `POST /v1/reply` `{text, chat_id?}` → `{brief, reply_text}` (demo helper)
- `GET /v1/proactive?chat_id=`
- `GET /v1/relationship?chat_id=` / `GET /v1/memory?chat_id=`
- `POST /v1/memory/sync` `{facts, chat_id?}`
- `POST /v1/agenda/tick` `{chat_id?}`

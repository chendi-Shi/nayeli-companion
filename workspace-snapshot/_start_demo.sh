#!/usr/bin/env bash
set -euo pipefail
python3 /tmp/_fix_demo_models.py
# ensure merge exists
if [[ ! -f /home/bysx/chat-llm/outputs/en-sft-intimate-v4-agentloom-merged/config.json ]]; then
  echo "ERROR: intimate-v4 merged missing config.json"
  ls -la /home/bysx/chat-llm/outputs/en-sft-intimate-v4-agentloom-merged/ | head
  exit 1
fi
pkill -f 'nayeli-demo/app.py' 2>/dev/null || true
sleep 1
cd /home/bysx/nayeli-demo
export PORT=7860
export MODEL_V1D=/home/bysx/chat-llm/outputs/en-sft-v1d-merged
export MODEL_INTIMATE_V4=/home/bysx/chat-llm/outputs/en-sft-intimate-v4-agentloom-merged
nohup /home/bysx/chat-llm/.venv/bin/python app.py > demo.log 2>&1 &
echo $! > demo.pid
echo pid=$(cat demo.pid)
for i in 1 2 3 4 5 6 7 8 9 10; do
  if curl -sf http://127.0.0.1:7860/api/health >/dev/null; then
    echo healthy
    break
  fi
  sleep 1
done
curl -sS http://127.0.0.1:7860/api/health
echo
curl -sS http://127.0.0.1:7860/api/meta | /home/bysx/chat-llm/.venv/bin/python -c 'import sys,json; d=json.load(sys.stdin); print([(m["key"], m["label"]) for m in d["models"]])'
# preload both models so first chat is fast
/home/bysx/chat-llm/.venv/bin/python - <<'PY'
import json, urllib.request
for model, sess in [("v1d","open-v1d"), ("intimate-v4","open-intimate-v4")]:
    body=json.dumps({
        "model": model,
        "session": sess,
        "messages":[{"role":"user","content":"hi"}],
        "temperature": 0.7,
        "max_new_tokens": 24,
    }).encode()
    req=urllib.request.Request("http://127.0.0.1:7860/api/chat", data=body, headers={"Content-Type":"application/json"})
    text=""
    with urllib.request.urlopen(req, timeout=180) as r:
        for raw in r:
            line=raw.decode().strip()
            if line.startswith("data: "):
                ev=json.loads(line[6:])
                if ev.get("type")=="done":
                    text=ev.get("text","")
    print(model, "->", repr(text[:80]))
print("preload done")
PY
tail -20 /home/bysx/nayeli-demo/demo.log

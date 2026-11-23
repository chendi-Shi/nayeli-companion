#!/usr/bin/env bash
set -euo pipefail
python3 - <<'PY'
import json
from pathlib import Path
demo = Path('/home/bysx/nayeli-demo/scenarios.json')
add = Path('/home/bysx/nayeli-work/intimate_scenarios.json')
# prefer local scp target
if not add.exists():
    add = Path('/tmp/intimate_scenarios.json')
cur = json.loads(demo.read_text(encoding='utf-8'))
extra = json.loads(add.read_text(encoding='utf-8'))
have = {x['id'] for x in cur}
new = [x for x in extra if x['id'] not in have]
# put bed scenes after daily ones
cur.extend(new)
bak = demo.with_suffix('.json.bak_bed')
if not bak.exists():
    bak.write_text(json.dumps(json.loads(demo.read_text()), ensure_ascii=False, indent=2), encoding='utf-8')
demo.write_text(json.dumps(cur, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
print(f'added {len(new)}, total {len(cur)}')
print('bed ids:', [x['id'] for x in cur if x['id'].startswith('bed_')])
PY

# soft-reload: restart demo so SCENARIOS reloads
pkill -f 'nayeli-demo/app.py' 2>/dev/null || true
sleep 1
cd /home/bysx/nayeli-demo
export PORT=7860
export MODEL_V1D=/home/bysx/chat-llm/outputs/en-sft-v1d-merged
export MODEL_INTIMATE_V4=/home/bysx/chat-llm/outputs/en-sft-intimate-v4-agentloom-merged
nohup /home/bysx/chat-llm/.venv/bin/python app.py > demo.log 2>&1 &
echo $! > demo.pid
for i in $(seq 1 12); do
  curl -sf http://127.0.0.1:7860/api/health >/dev/null && break
  sleep 1
done
curl -sS http://127.0.0.1:7860/api/meta | /home/bysx/chat-llm/.venv/bin/python -c '
import sys,json
d=json.load(sys.stdin)
beds=[s for s in d["scenarios"] if str(s.get("id","")).startswith("bed_") or "床上" in str(s.get("zh",""))]
print("models", [m["key"] for m in d["models"][:3]])
print("bed scenarios", len(beds))
for s in beds:
    print("-", s["id"], s["zh"], "|", s["en"][:50])
'

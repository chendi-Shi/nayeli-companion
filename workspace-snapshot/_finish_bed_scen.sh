#!/usr/bin/env bash
set -euo pipefail

# kill anything on 7860
if command -v fuser >/dev/null 2>&1; then
  fuser -k 7860/tcp 2>/dev/null || true
fi
pkill -f 'nayeli-demo/app.py' 2>/dev/null || true
pkill -f '/home/bysx/nayeli-demo/app.py' 2>/dev/null || true
sleep 2
ss -lntp | grep 7860 || echo '7860 free'

# fix UI forEach grouping
python3 - <<'PY'
from pathlib import Path
p = Path('/home/bysx/nayeli-demo/index.html')
t = p.read_text(encoding='utf-8')
if '.scen-sec' not in t:
    t = t.replace('  .scen{', '  .scen-sec{font-size:11px;letter-spacing:.4px;color:var(--mute);padding:10px 4px 4px;font-weight:600}\n  .scen{', 1)
old = """  const box = $('#scenlist');
  box.innerHTML = '';
  list.forEach(s => {
    const b = document.createElement('button');
    b.className = 'scen';
"""
new = """  const box = $('#scenlist');
  box.innerHTML = '';
  let lastSec = '';
  list.forEach(s => {
    const isBed = String(s.id||'').startsWith('bed_') || String(s.zh||'').includes('床上');
    const sec = isBed ? '床上阶段' : '日常';
    if (sec !== lastSec) {
      const h = document.createElement('div');
      h.className = 'scen-sec';
      h.textContent = sec;
      box.appendChild(h);
      lastSec = sec;
    }
    const b = document.createElement('button');
    b.className = 'scen';
"""
if 'isBed' in t and '床上阶段' in t:
    print('UI already ok')
elif old in t:
    t = t.replace(old, new, 1)
    print('UI forEach patched')
else:
    i = t.find('function renderScenarios')
    print('UI patch failed', repr(t[i:i+280]))
    raise SystemExit(1)
p.write_text(t, encoding='utf-8')
PY

# confirm scenarios file
python3 -c 'import json;from pathlib import Path;d=json.loads(Path("/home/bysx/nayeli-demo/scenarios.json").read_text());print(len(d), sum(1 for x in d if x["id"].startswith("bed_")))'

cd /home/bysx/nayeli-demo
export PORT=7860
export MODEL_V1D=/home/bysx/chat-llm/outputs/en-sft-v1d-merged
export MODEL_INTIMATE_V4=/home/bysx/chat-llm/outputs/en-sft-intimate-v4-agentloom-merged
nohup /home/bysx/chat-llm/.venv/bin/python app.py > demo.log 2>&1 &
echo $! > demo.pid
echo pid=$(cat demo.pid)
for i in $(seq 1 15); do
  curl -sf http://127.0.0.1:7860/api/health >/dev/null && break
  sleep 1
done
curl -sS http://127.0.0.1:7860/api/meta | /home/bysx/chat-llm/.venv/bin/python -c '
import sys,json
d=json.load(sys.stdin)
beds=[s for s in d["scenarios"] if str(s.get("id","")).startswith("bed_")]
print("api total", len(d["scenarios"]), "bed", len(beds))
for s in beds:
    print("-", s["zh"])
'
tail -8 demo.log

#!/usr/bin/env bash
set -euo pipefail
python3 - <<'PY'
import json
from pathlib import Path
d=json.loads(Path('/home/bysx/nayeli-demo/scenarios.json').read_text())
beds=[x for x in d if str(x.get('id','')).startswith('bed_')]
print('file total', len(d), 'bed', len(beds))
print([x['zh'] for x in beds[:5]])
PY

# force restart cleanly
pkill -f 'nayeli-demo/app.py' 2>/dev/null || true
sleep 2
# make app reload scenarios each meta call (avoid stale import)
python3 - <<'PY'
from pathlib import Path
p=Path('/home/bysx/nayeli-demo/app.py')
t=p.read_text(encoding='utf-8')
if 'def load_scenarios()' in t:
    print('load_scenarios already present')
else:
    t=t.replace(
        'SCENARIOS = json.loads((DEMO / "scenarios.json").read_text(encoding="utf-8"))\n',
        'def load_scenarios():\n    return json.loads((DEMO / "scenarios.json").read_text(encoding="utf-8"))\n\nSCENARIOS = load_scenarios()\n',
        1,
    )
    t=t.replace(
        '"scenarios": [dict(x, custom=True) for x in load_custom()] + SCENARIOS,\n',
        '"scenarios": [dict(x, custom=True) for x in load_custom()] + load_scenarios(),\n',
        1,
    )
    p.write_text(t, encoding='utf-8')
    compile(t, str(p), 'exec')
    print('patched meta to reload scenarios.json')
PY

# fix UI grouping with exact snippet from file
python3 - <<'PY'
from pathlib import Path
p=Path('/home/bysx/nayeli-demo/index.html')
t=p.read_text(encoding='utf-8')
if '.scen-sec' not in t:
    t=t.replace('  .scen{', '  .scen-sec{font-size:11px;letter-spacing:.4px;color:var(--mute);padding:10px 4px 4px;font-weight:600}\n  .scen{', 1)
marker = "  const box = $('#scenlist');\n  box.innerHTML = '';\n  for (const s of list){"
if 'isBed' in t:
    print('UI already grouped')
elif marker in t:
    t=t.replace(marker, """  const box = $('#scenlist');
  box.innerHTML = '';
  let lastSec = '';
  for (const s of list){
    const isBed = String(s.id||'').startsWith('bed_') || String(s.zh||'').includes('床上');
    const sec = isBed ? '床上阶段' : '日常';
    if (sec !== lastSec) {
      const h = document.createElement('div');
      h.className = 'scen-sec';
      h.textContent = sec;
      box.appendChild(h);
      lastSec = sec;
    }""", 1)
    print('UI grouped')
else:
    # show nearby
    i=t.find('function renderScenarios')
    print('marker missing, snippet:', repr(t[i:i+220]))
p.write_text(t, encoding='utf-8')
PY

cd /home/bysx/nayeli-demo
export PORT=7860
export MODEL_V1D=/home/bysx/chat-llm/outputs/en-sft-v1d-merged
export MODEL_INTIMATE_V4=/home/bysx/chat-llm/outputs/en-sft-intimate-v4-agentloom-merged
nohup /home/bysx/chat-llm/.venv/bin/python app.py > demo.log 2>&1 &
echo $! > demo.pid
sleep 3
curl -sS http://127.0.0.1:7860/api/meta | /home/bysx/chat-llm/.venv/bin/python -c '
import sys,json
d=json.load(sys.stdin)
beds=[s for s in d["scenarios"] if str(s.get("id","")).startswith("bed_")]
print("api scenarios", len(d["scenarios"]), "bed", len(beds))
for s in beds:
    print("-", s["zh"])
'
tail -5 /home/bysx/nayeli-demo/demo.log

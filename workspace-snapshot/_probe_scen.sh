#!/usr/bin/env bash
python3 - <<'PY'
import json
from pathlib import Path
p=Path('/home/bysx/nayeli-demo/scenarios.json')
d=json.loads(p.read_text())
print('n', len(d))
print('keys', list(d[0].keys()))
print(json.dumps(d[:3], ensure_ascii=False, indent=2))
print('--- last ---')
print(json.dumps(d[-2:], ensure_ascii=False, indent=2))
PY
# how UI groups scenarios
grep -nE 'scenario|phase|scen|床|日常' /home/bysx/nayeli-demo/index.html | head -50

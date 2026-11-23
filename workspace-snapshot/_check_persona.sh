#!/usr/bin/env bash
set -euo pipefail
echo '=== persona_card.json ==='
python3 - <<'PY'
import json
from pathlib import Path
p=Path('/home/bysx/nayeli-demo/persona_card.json')
raw=p.read_text(encoding='utf-8-sig')
print(raw[:2500])
print('---')
d=json.loads(raw)
print('keys', list(d.keys())[:40])
PY
echo '=== persona_intimate.txt head ==='
head -60 /home/bysx/nayeli-work/persona_intimate.txt 2>/dev/null || head -60 /home/bysx/nayeli-demo/../nayeli-work/persona_intimate.txt
echo '=== how app builds system ==='
grep -nE 'CARD|system|persona|role|instruction' /home/bysx/nayeli-demo/app.py | head -40
sed -n '160,280p' /home/bysx/nayeli-demo/app.py

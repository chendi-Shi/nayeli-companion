#!/bin/bash
set -euo pipefail
F=/home/bysx/nayeli-work/intimate_test_3k.jsonl
echo "=== file ==="
wc -l "$F"; ls -lh "$F"
echo "=== sample ==="
python3 - <<'PY'
import json
from pathlib import Path
p=Path("/home/bysx/nayeli-work/intimate_test_3k.jsonl")
o=json.loads(p.open().readline())
print("keys", list(o.keys()))
msgs=o.get("messages") or []
print("n_msgs", len(msgs), "roles", [m.get("role") for m in msgs])
for m in msgs[:4]:
    print(m.get("role"), ":", (m.get("content") or "")[:120].replace("\n"," "))
print("meta", o.get("meta"))
# phase counts
from collections import Counter
c=Counter(); n=0
for line in p.open():
    n+=1
    c[(json.loads(line).get("meta") or {}).get("phase","?")]+=1
print("rows", n, "phases", dict(c))
PY
echo "=== gpu ==="
nvidia-smi --query-gpu=memory.used,memory.total,memory.free --format=csv
echo "=== models ==="
ls /home/bysx/chat-llm/outputs/ | grep -iE 'intimate|v5' || true
echo "=== ports ==="
ss -lntp | grep -E '8080|7860|8770' || true
echo "=== strata mem ==="
ps -p $(ss -lntp | awk '/8080/{print}' | grep -oP 'pid=\K[0-9]+' | head -1) -o pid,rss,cmd 2>/dev/null | head -3 || true

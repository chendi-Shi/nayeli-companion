#!/usr/bin/env python3
import json, sys
from collections import Counter
from pathlib import Path
p = Path(sys.argv[1])
c = Counter()
for line in p.open():
    if line.strip():
        r = json.loads(line)
        c[(r.get("meta") or {}).get("phase", "")] += 1
print(dict(sorted(c.items())))
print("total", sum(c.values()))

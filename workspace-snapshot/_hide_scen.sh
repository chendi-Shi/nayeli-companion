#!/usr/bin/env bash
set -euo pipefail
python3 - <<'PY'
from pathlib import Path
p = Path('/home/bysx/nayeli-demo/index.html')
t = p.read_text(encoding='utf-8')
bak = p.with_suffix('.html.bak_noscen')
if not bak.exists():
    bak.write_text(t, encoding='utf-8')

# Hide aside + scenbar via CSS (keeps JS intact)
if '/* hide-scenarios */' not in t:
    css = """
  /* hide-scenarios */
  aside.scen, #scenbar, .scenbar { display: none !important; }
  main { grid-template-columns: 1fr !important; }
"""
    if '</style>' in t:
        t = t.replace('</style>', css + '\n</style>', 1)
    else:
        raise SystemExit('no </style>')
    p.write_text(t, encoding='utf-8')
    print('hidden left scenarios')
else:
    print('already hidden')
PY
# static file — no restart required, but touch health
curl -sf http://127.0.0.1:7860/api/health && echo OK || echo DOWN

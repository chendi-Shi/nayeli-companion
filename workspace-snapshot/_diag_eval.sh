#!/usr/bin/env bash
set -uo pipefail
set -a
# shellcheck disable=SC1091
. /home/bysx/.agentloom.env
set +a
export PYTHONPATH=/home/bysx/agentloom/src
PY=/home/bysx/agentloom/.venv/bin/python
AL=/home/bysx/agentloom/.venv/bin/agentloom

"$PY" <<'PY'
from agentloom import db
import json
c = db.open_db()
print("runs", c.execute("SELECT count(*) AS n FROM runs").fetchone()["n"])
for r in c.execute("SELECT id, status, error, summary, target_config, created_at FROM runs ORDER BY created_at DESC LIMIT 12"):
    d = dict(r)
    summary = d.get("summary")
    if isinstance(summary, str):
        try: summary = json.loads(summary)
        except Exception: pass
    print("---", d["id"], d["status"], d["created_at"])
    print("  cfg", str(d.get("target_config"))[:160])
    print("  err", (d.get("error") or "")[:300])
    print("  sum", str(summary)[:200])
PY

echo "=== map ==="
cat /home/bysx/nayeli-work/agentloom_rank/ckpt_map.tsv
echo "=== try one intimate eval verbose ==="
# peek inference
sed -n '1,140p' /home/bysx/agentloom/src/agentloom/inference.py
echo "=== recent ckpts ==="
"$AL" checkpoints 2>&1 | head -25

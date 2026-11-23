#!/usr/bin/env bash
set -euo pipefail
set -a
# shellcheck disable=SC1091
. /home/bysx/.agentloom.env
set +a
export PYTHONPATH=/home/bysx/agentloom/src
PY=/home/bysx/agentloom/.venv/bin/python
AL=/home/bysx/agentloom/.venv/bin/agentloom
RUN=run_ecaadd0ea012

"$PY" - <<PY
from agentloom import db
import json
c=db.open_db()
# try common tables
for t in ['eval_runs','runs','evaluations']:
    try:
        cols=[r[1] for r in c.execute(f'PRAGMA table_info({t})').fetchall()] if False else None
    except Exception:
        pass
# list tables
tabs=[r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY 1").fetchall()] if False else None
PY

# postgres or sqlite?
"$PY" - <<'PY'
from agentloom import db
c=db.open_db()
print('db', type(c), getattr(c,'dsn',None) or getattr(c,'path',None))
# introspect
try:
    rows=c.execute("SELECT table_name FROM information_schema.tables WHERE table_schema='public' ORDER BY 1").fetchall()
    print('pg tables', [r[0] if not isinstance(r,dict) else list(r.values())[0] for r in rows][:80])
except Exception as e:
    print('not pg', e)
    try:
        rows=c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        print('sqlite', rows)
    except Exception as e2:
        print('fail', e2)
PY

"$PY" - <<PY
from agentloom import db
c=db.open_db()
rid="$RUN"
# try fetch run
q_candidates = [
  "SELECT * FROM eval_runs WHERE id=%s",
  "SELECT * FROM runs WHERE id=%s",
  "SELECT * FROM evaluation_runs WHERE id=%s",
]
for q in q_candidates:
    try:
        row=c.execute(q, (rid,)).fetchone()
        if row:
            print('HIT', q)
            print(dict(row) if hasattr(row,'keys') else row)
            break
    except Exception as e:
        print('miss', q, type(e).__name__, e)
PY

echo '--- al help ---'
"$AL" eval --help 2>&1 | head -40
"$AL" runs --help 2>&1 | head -20 || true
"$AL" run --help 2>&1 | head -20 || true

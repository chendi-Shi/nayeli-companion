#!/usr/bin/env bash
set -euo pipefail
set -a; . /home/bysx/.agentloom.env; set +a
export PYTHONPATH=/home/bysx/agentloom/src
PY=/home/bysx/agentloom/.venv/bin/python
AL=/home/bysx/agentloom/.venv/bin/agentloom

echo "=== PG connections before ==="
"$PY" <<'PY'
from agentloom import db
c=db.open_db()
try:
    rows=c.execute("SELECT count(*) AS n FROM pg_stat_activity").fetchall()
    print("activity", dict(rows[0]))
    rows=c.execute("SELECT state, count(*) AS n FROM pg_stat_activity GROUP BY state").fetchall()
    for r in rows: print(dict(r))
    rows=c.execute("SELECT pid, state, application_name, left(query,80) AS q FROM pg_stat_activity WHERE datname='agentloom_prod' ORDER BY state, pid").fetchall()
    for r in rows: print(dict(r))
except Exception as e:
    print("ERR", e)
PY

echo "=== terminate idle backend except ours ==="
"$PY" <<'PY'
from agentloom import db
c=db.open_db()
# kill idle / idle-in-transaction for agentloom_prod
rows=c.execute(
    "SELECT pg_terminate_backend(pid) AS killed, pid, state FROM pg_stat_activity "
    "WHERE datname='agentloom_prod' AND pid <> pg_backend_pid() "
    "AND state IN ('idle','idle in transaction','idle in transaction (aborted)')"
).fetchall()
print("killed", len(rows))
for r in rows[:20]:
    print(dict(r))
left=c.execute("SELECT count(*) AS n FROM pg_stat_activity WHERE datname='agentloom_prod'").fetchone()
print("left", dict(left))
PY

echo "=== how open_db caches ==="
rg -n "open_db|_POOL|cache|close|psycopg" /home/bysx/agentloom/src/agentloom/db.py | head -40

echo "=== smoke eval 3 after cleanup ==="
CKPT=$(awk -F'\t' '$1=="intimate-v4-hf"{print $3; exit}' /home/bysx/nayeli-work/agentloom_rank/ckpt_map.tsv)
echo CKPT=$CKPT
"$AL" eval --suite bfcl-simple-python --target local --checkpoint "$CKPT" --split test --limit 3

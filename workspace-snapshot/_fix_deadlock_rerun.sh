#!/usr/bin/env bash
set -euo pipefail
pkill -f '_batch_agentloom_eval.sh' 2>/dev/null || true
pkill -f 'agentloom eval' 2>/dev/null || true
sleep 2

python3 <<'PY'
from pathlib import Path
p = Path('/home/bysx/agentloom/src/agentloom/db.py')
t = p.read_text()
old = '''    for table in ("datasets", "suites", "runs", "schedules", "train_jobs", "checkpoints", "annotation_tasks"):
        conn.execute(f"UPDATE {table} SET project_id = ? WHERE project_id = ''", (DEFAULT_PROJECT_ID,))
'''
new = '''    # 多进程同时 open_db/init 时避免互相锁 runs 表
    if getattr(conn, "dialect", "sqlite") == "postgres":
        conn.execute("SELECT pg_advisory_lock(%s)" % 87201401)
    try:
        for table in ("datasets", "suites", "runs", "schedules", "train_jobs", "checkpoints", "annotation_tasks"):
            conn.execute(f"UPDATE {table} SET project_id = ? WHERE project_id = ''", (DEFAULT_PROJECT_ID,))
        conn.commit()
    finally:
        if getattr(conn, "dialect", "sqlite") == "postgres":
            try:
                conn.execute("SELECT pg_advisory_unlock(%s)" % 87201401)
            except Exception:
                pass
'''
# Fix: can't use %s in execute with our translator that way - use literal lock key via ?
# rewrite properly
new = '''    if getattr(conn, "dialect", "sqlite") == "postgres":
        conn.execute("SELECT pg_advisory_lock(?)", (87201401,))
    try:
        for table in ("datasets", "suites", "runs", "schedules", "train_jobs", "checkpoints", "annotation_tasks"):
            n = conn.execute(f"SELECT count(*) AS n FROM {table} WHERE project_id = ''").fetchone()["n"]
            if int(n or 0) == 0:
                continue
            conn.execute(f"UPDATE {table} SET project_id = ? WHERE project_id = ''", (DEFAULT_PROJECT_ID,))
        conn.commit()
    finally:
        if getattr(conn, "dialect", "sqlite") == "postgres":
            try:
                conn.execute("SELECT pg_advisory_unlock(?)", (87201401,))
            except Exception:
                pass
'''
if 'pg_advisory_lock' in t and 'ensure_default_org' in t[t.find('def ensure_default_org'):t.find('def ensure_default_org')+800]:
    print('already has advisory lock in ensure_default_org region')
else:
    if old not in t:
        # show context
        idx = t.find('UPDATE {table} SET project_id')
        print('needle missing, context:', repr(t[idx-80:idx+120]))
        raise SystemExit(1)
    p.write_text(t.replace(old, new, 1))
    print('patched ensure_default_org')
PY

set -a; . /home/bysx/.agentloom.env; set +a
export PYTHONPATH=/home/bysx/agentloom/src
PY=/home/bysx/agentloom/.venv/bin/python

# clear any aborted leftovers
"$PY" <<'PY'
from agentloom import db
c=db.open_db()
rows=c.execute(
    "SELECT pg_terminate_backend(pid) AS ok FROM pg_stat_activity "
    "WHERE datname='agentloom_prod' AND pid <> pg_backend_pid() "
    "AND state LIKE 'idle in transaction%'"
).fetchall()
c.commit()
print('killed idle-in-tx', len(rows))
print('left', dict(c.execute("SELECT count(*) AS n FROM pg_stat_activity WHERE datname='agentloom_prod'").fetchone()))
c.close()
PY

cp /tmp/_batch_agentloom_eval.sh /home/bysx/nayeli-work/_batch_agentloom_eval.sh
# truncate log for clarity
: > /home/bysx/nayeli-work/agentloom_rank/batch_eval.log
nohup env LIMIT=40 bash /home/bysx/nayeli-work/_batch_agentloom_eval.sh \
  > /home/bysx/nayeli-work/agentloom_rank/nohup_outer.log 2>&1 &
echo PID=$!
sleep 15
tail -40 /home/bysx/nayeli-work/agentloom_rank/batch_eval.log
pgrep -af '_batch_agentloom|agentloom eval' | head -8

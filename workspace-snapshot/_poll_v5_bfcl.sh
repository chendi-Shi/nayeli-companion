#!/usr/bin/env bash
set -a; . /home/bysx/.agentloom.env; set +a
export PYTHONPATH=/home/bysx/agentloom/src
echo '=== log tail ==='
tail -40 /home/bysx/nayeli-work/eval_v5_bfcl_parallel.log
echo '=== procs ==='
pgrep -af 'agentloom eval|eval_v5_bfcl' | grep -v grep || echo eval-done
echo '=== run ==='
/home/bysx/agentloom/.venv/bin/python - <<'PY'
from agentloom import db
c=db.open_db()
rid='run_8bb63f53f981'
r=c.execute('SELECT id,status,error,summary FROM runs WHERE id=?', (rid,)).fetchone()
if not r:
    print('missing run'); raise SystemExit
d=dict(r)
sm=db.loads(d.get('summary') or '{}', {})
print('status', d['status'], 'error', (d.get('error') or '')[:300])
print('n', sm.get('n'), 'pass_rate', sm.get('pass_rate'), 'avg_score', sm.get('avg_score'), 'tokens_in', sm.get('tokens_in'))
print('evaluators', sm.get('evaluators'))
n=c.execute('SELECT COUNT(*) AS n FROM run_cases WHERE run_id=?', (rid,)).fetchone()['n']
done=c.execute("SELECT COUNT(*) AS n FROM run_cases WHERE run_id=? AND COALESCE(scores,'') <> ''", (rid,)).fetchone()['n']
print('cases', done, '/', n)
PY
nvidia-smi --query-gpu=memory.used,memory.free --format=csv,noheader

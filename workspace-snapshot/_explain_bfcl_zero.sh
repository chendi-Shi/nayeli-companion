#!/usr/bin/env bash
set -a; . /home/bysx/.agentloom.env; set +a
export PYTHONPATH=/home/bysx/agentloom/src
/home/bysx/agentloom/.venv/bin/python - <<'PY'
from agentloom import db
import json
c=db.open_db()
rid='run_8bb63f53f981'
r=c.execute('SELECT id,status,summary,error,target,target_config FROM runs WHERE id=?', (rid,)).fetchone()
d=dict(r)
sm=db.loads(d.get('summary') or '{}', {})
print('status', d['status'], 'error', (d.get('error') or '')[:200])
print('pass_rate', sm.get('pass_rate'), 'avg_score', sm.get('avg_score'), 'n', sm.get('n'),
      'passed', sm.get('passed'), 'failed', sm.get('failed'), 'errors', sm.get('errors'),
      'tokens_in', sm.get('tokens_in'), 'tokens_out', sm.get('tokens_out'))
print('evaluators', json.dumps(sm.get('evaluators') or {}, ensure_ascii=False, indent=2)[:1200])
print('failure_taxonomy', sm.get('failure_taxonomy'))
# sample a few case outputs
rows=c.execute(
  '''SELECT sample_uid, passed, score, error, scores, output FROM run_cases WHERE run_id=? ORDER BY sample_uid LIMIT 5''',
  (rid,)
).fetchall()
for row in rows:
  x=dict(row)
  out=x.get('output') or ''
  if isinstance(out,str) and len(out)>400: out=out[:400]+'...'
  print('---', x.get('sample_uid'), 'passed', x.get('passed'), 'score', x.get('score'), 'err', (x.get('error') or '')[:120])
  print(' scores', (x.get('scores') or '')[:300])
  print(' output', out)
# compare golden reference
g=c.execute("SELECT summary FROM runs WHERE id='run_ecaadd0ea012'").fetchone()
gsm=db.loads(g['summary'] if g else '{}', {})
print('GOLDEN pass_rate', gsm.get('pass_rate'), 'avg', gsm.get('avg_score'))
PY

#!/usr/bin/env bash
set -uo pipefail
set -a; . /home/bysx/.agentloom.env; set +a
export PYTHONPATH=/home/bysx/agentloom/src
PY=/home/bysx/agentloom/.venv/bin/python
AL=/home/bysx/agentloom/.venv/bin/agentloom

echo "=== which inference ==="
"$PY" -c 'import agentloom.inference as i; print(i.__file__); import inspect; print("tti" , "token_type_ids" in open(i.__file__).read()); print("fast", "PreTrainedTokenizerFast" in open(i.__file__).read())'
echo "=== agentloom pkg ==="
"$AL" --version
"$PY" -c 'import agentloom,agentloom.inference; print(agentloom.__file__)'

echo "=== run_events cols + errors ==="
"$PY" <<'PY'
from agentloom import db
import json
c=db.open_db()
row=c.execute("SELECT * FROM run_events LIMIT 1").fetchone()
print("cols", list(dict(row).keys()) if row else None)
# latest failed run
r=c.execute("SELECT id, summary, target_config FROM runs WHERE id='run_c06656dc6d5d'").fetchone()
print("run", dict(r) if r else None)
for ev in c.execute("SELECT * FROM run_events WHERE run_id='run_c06656dc6d5d' ORDER BY created_at LIMIT 20"):
    d=dict(ev)
    print({k:str(v)[:220] for k,v in d.items() if k in ("id","run_id","kind","level","message","detail","payload","event","created_at") or True})
    break
# print a few full
for ev in c.execute("SELECT * FROM run_events WHERE run_id='run_c06656dc6d5d' ORDER BY created_at LIMIT 8"):
    d=dict(ev)
    print("---")
    for k,v in d.items():
        if v is not None and str(v).strip():
            print(k, ":", str(v)[:400])
PY

echo "=== single CLI eval intimate-v4-hf ==="
CKPT=ckpt_94909ef413e0
# if missing use map
CKPT=$(awk -F'\t' '$1=="intimate-v4-hf"{print $3; exit}' /home/bysx/nayeli-work/agentloom_rank/ckpt_map.tsv)
echo CKPT=$CKPT
"$AL" eval --suite bfcl-simple-python --target local --checkpoint "$CKPT" --split test --limit 3

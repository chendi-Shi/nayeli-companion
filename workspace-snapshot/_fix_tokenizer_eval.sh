#!/usr/bin/env bash
set -uo pipefail
set -a
# shellcheck disable=SC1091
. /home/bysx/.agentloom.env
set +a
export PYTHONPATH=/home/bysx/agentloom/src
PY=/home/bysx/agentloom/.venv/bin/python
CHATPY=/home/bysx/chat-llm/.venv/bin/python

echo "=== tokenizer_config snippet ==="
python3 - <<'PY'
import json
from pathlib import Path
p=Path('/home/bysx/chat-llm/outputs/en-sft-v1b-merged/tokenizer_config.json')
d=json.loads(p.read_text())
print({k:d.get(k) for k in ['tokenizer_class','auto_map','model_type','backend','name_or_path'] if k in d or True})
print('keys', list(d)[:30])
print('tokenizer_class', d.get('tokenizer_class'))
print('auto_map', d.get('auto_map'))
PY

echo "=== chat-llm venv load ==="
"$CHATPY" <<'PY'
from transformers import AutoTokenizer
p='/home/bysx/chat-llm/outputs/en-sft-v1b-merged'
for kw in [{}, {'trust_remote_code': True}, {'use_fast': False}, {'use_fast': False, 'trust_remote_code': True}]:
    try:
        t=AutoTokenizer.from_pretrained(p, **kw)
        print('OK', kw, type(t), getattr(t,'__class__',None))
        break
    except Exception as e:
        print('FAIL', kw, type(e).__name__, e)
PY

echo "=== agentloom venv load ==="
"$PY" <<'PY'
from transformers import AutoTokenizer, __version__
print('transformers', __version__)
p='/home/bysx/chat-llm/outputs/en-sft-v1b-merged'
for kw in [{}, {'trust_remote_code': True}, {'use_fast': False, 'trust_remote_code': True}]:
    try:
        t=AutoTokenizer.from_pretrained(p, **kw)
        print('OK', kw, type(t))
        break
    except Exception as e:
        print('FAIL', kw, type(e).__name__, e)
PY

echo "=== Qwen base (known working) ==="
"$PY" <<'PY'
from transformers import AutoTokenizer
p='/home/bysx/.cache/huggingface/hub/models--Qwen--Qwen2.5-1.5B-Instruct/snapshots/989aa7980e4cf806f80c7fef2b1adb7bc71aa306'
t=AutoTokenizer.from_pretrained(p)
print('Qwen OK', type(t))
PY

echo "=== run_events errors ==="
"$PY" <<'PY'
from agentloom import db
c=db.open_db()
rows=c.execute("SELECT action, detail, created_at FROM run_events WHERE run_id=? ORDER BY created_at LIMIT 15", ("run_21257720961f",)).fetchall()
for r in rows:
    d=dict(r)
    print(d.get('action'), str(d.get('detail'))[:250], d.get('created_at'))
PY

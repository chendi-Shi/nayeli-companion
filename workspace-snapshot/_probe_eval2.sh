#!/usr/bin/env bash
set -uo pipefail
set -a
# shellcheck disable=SC1091
. /home/bysx/.agentloom.env
set +a
export PYTHONPATH=/home/bysx/agentloom/src
AL=/home/bysx/agentloom/.venv/bin/agentloom
PY=/home/bysx/agentloom/.venv/bin/python

echo "=== find local target ==="
find /home/bysx/agentloom/src -name '*.py' | head -80
grep -rn "checkpoint\|PeftModel\|target.local\|def local" /home/bysx/agentloom/src/agentloom --include='*.py' | head -50

echo "=== adapter inventory ==="
for d in /home/bysx/chat-llm/outputs/*; do
  [ -d "$d" ] || continue
  name=$(basename "$d")
  a=""
  if [ -d "$d/final" ] && [ -f "$d/final/adapter_config.json" ]; then a="$d/final"
  elif [ -d "$d/adapter" ] && [ -f "$d/adapter/adapter_config.json" ]; then a="$d/adapter"
  elif [ -f "$d/adapter_config.json" ]; then a="$d"
  elif [ -f "$d/config.json" ] && [ ! -f "$d/adapter_config.json" ]; then a="MERGED:$d"
  else continue
  fi
  # base hint
  base=""
  if [ -f "$d/run_config.json" ]; then
    base=$(python3 -c "import json;print(json.load(open('$d/run_config.json')).get('base','') or json.load(open('$d/run_config.json')).get('base_model',''))" 2>/dev/null || true)
  fi
  if [ -z "$base" ] && [ -f "$a/adapter_config.json" ]; then
    base=$(python3 -c "import json;print(json.load(open('$a/adapter_config.json')).get('base_model_name_or_path',''))" 2>/dev/null || true)
  fi
  echo "$name | $a | base=$base"
done

echo "=== GPU ==="
pgrep -af 'run_hf_lora|_eval_ckpt|agentloom eval' | head -10 || true
nvidia-smi --query-gpu=memory.used,utilization.gpu --format=csv,noheader
echo "=== eval waiter log ==="
tail -30 /home/bysx/nayeli-work/eval_ckpt_9a7086dcd018.log || true

echo "=== existing leaderboard runs with ckpt ==="
"$PY" <<'PY'
from agentloom import db
c = db.open_db()
for r in c.execute("SELECT id, suite_slug, target, status, target_config, created_at FROM runs ORDER BY created_at DESC LIMIT 40"):
    d = dict(r)
    tc = d.get("target_config") or ""
    if "ckpt" in str(tc) or d["target"] == "local":
        print(d["id"], d["suite_slug"], d["target"], d["status"], str(tc)[:120], d["created_at"])
print("--- all local/ckpt pass rates ---")
# try metrics columns
row = c.execute("SELECT * FROM runs LIMIT 1").fetchone()
print("run cols", list(dict(row).keys()) if row else None)
PY

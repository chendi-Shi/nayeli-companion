#!/usr/bin/env bash
set -euo pipefail
set -a
# shellcheck disable=SC1091
. /home/bysx/.agentloom.env
set +a
export PYTHONPATH=/home/bysx/agentloom/src
AL=/home/bysx/agentloom/.venv/bin/agentloom
PY=/home/bysx/agentloom/.venv/bin/python

echo "=== checkpoints ==="
"$AL" checkpoints 2>&1 | head -30
echo "=== suites / datasets ==="
"$AL" datasets 2>&1 | head -40
echo "=== runs count / recent ==="
"$PY" <<'PY'
from agentloom import db
c = db.open_db()
print("runs", c.execute("SELECT count(*) AS n FROM runs").fetchone()["n"])
for r in c.execute("SELECT id, suite_slug, target, status, created_at FROM runs ORDER BY created_at DESC LIMIT 8"):
    print(dict(r))
print("suites:")
for s in c.execute("SELECT slug, name, dataset_slug FROM suites"):
    print(dict(s))
PY
echo "=== local target signature ==="
rg -n "checkpoint|adapter|Peft|def run|class Local" /home/bysx/agentloom/src/agentloom/targets*.py /home/bysx/agentloom/src/agentloom/targets/ 2>/dev/null | head -40
echo "=== adapter inventory ==="
for d in /home/bysx/chat-llm/outputs/en-sft-* /home/bysx/chat-llm/outputs/en-dpo-* /home/bysx/chat-llm/outputs/en-orpo* /home/bysx/chat-llm/outputs/nayeli-* /home/bysx/chat-llm/outputs/gf-lora-*; do
  [ -d "$d" ] || continue
  name=$(basename "$d")
  if [ -d "$d/final" ]; then a="$d/final"
  elif [ -d "$d/adapter" ]; then a="$d/adapter"
  elif [ -f "$d/adapter_config.json" ]; then a="$d"
  elif [ -d "$d" ] && [ -f "$d/config.json" ]; then a="MERGED:$d"
  else continue
  fi
  echo "$name -> $a"
done
echo "=== GPU / jobs ==="
pgrep -af 'run_hf_lora|_eval_ckpt|agentloom eval' | head -10 || true
nvidia-smi --query-gpu=memory.used,utilization.gpu --format=csv,noheader
tail -20 /home/bysx/nayeli-work/eval_ckpt_9a7086dcd018.log || true

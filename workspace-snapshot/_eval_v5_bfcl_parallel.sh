#!/usr/bin/env bash
# 用 run_ecaadd0ea012 同款 suite=bfcl-parallel 评测 intimate-v5
set -euo pipefail
set -a
# shellcheck disable=SC1091
. /home/bysx/.agentloom.env
set +a
export PYTHONPATH=/home/bysx/agentloom/src
export PYTHONUNBUFFERED=1
export HF_ENDPOINT="${HF_ENDPOINT:-https://hf-mirror.com}"

AL=/home/bysx/agentloom/.venv/bin/agentloom
PY=/home/bysx/agentloom/.venv/bin/python
NAME=intimate-v5
ADAPTER=/home/bysx/chat-llm/outputs/en-sft-intimate-v5/final
BASE=/home/bysx/chat-llm/outputs/en-sft-v1b-merged
SUITE=bfcl-parallel
LOG=/home/bysx/nayeli-work/eval_v5_bfcl_parallel.log

exec > >(tee -a "$LOG") 2>&1
say() { printf '[v5-bfcl] %s\n' "$*"; }

say "suite=$SUITE (from run_ecaadd0ea012) adapter=$ADAPTER"

# free some VRAM: demo can keep one model; unload by restarting demo after eval if needed
nvidia-smi --query-gpu=memory.used,memory.free --format=csv,noheader || true

# reuse or register checkpoint
if [[ -n "${CKPT:-}" ]]; then
  say "use CKPT from env: $CKPT"
else
CKPT=$("$PY" - <<PY
from agentloom import db
c=db.open_db()
row=c.execute(
  "SELECT id FROM checkpoints WHERE adapter_path = ? ORDER BY created_at DESC LIMIT 1",
  ("$ADAPTER",),
).fetchone()
print(row["id"] if row else "")
PY
)
fi

if [[ -z "$CKPT" ]]; then
  say "register train job"
  meta=/home/bysx/chat-llm/outputs/en-sft-intimate-v5/train_meta.json
  params=0; samples=0; steps=0; loss=""
  if [[ -f "$meta" ]]; then
    read -r params samples steps loss < <("$PY" - <<PY
import json
m=json.load(open("$meta"))
print(int(m.get("trainable_params") or 0), int(m.get("samples") or 0), int(m.get("steps") or 0),
      m.get("last_loss") if m.get("last_loss") is not None else "")
PY
)
  fi
  JOB=$("$AL" train register --name "$NAME" --base-model "$BASE" --note "bfcl-parallel eval v5")
  fin=(--id "$JOB" --adapter-dir "$ADAPTER" --train-samples "$samples" --trainable-params "$params" --steps "$steps" --note "intimate-v5")
  [[ -n "$loss" ]] && fin+=(--loss "$loss")
  out=$("$AL" train finish "${fin[@]}")
  CKPT=$(echo "$out" | sed -n 's/.*checkpoint=\(ckpt_[a-z0-9]*\).*/\1/p' | head -1)
  say "registered job=$JOB ckpt=$CKPT"
else
  say "reuse checkpoint $CKPT"
fi

# skip if already has a completed local run with tokens
HAS=$("$PY" - <<PY
from agentloom import db
c=db.open_db()
rows=c.execute(
  """SELECT id, status, summary, target, target_config FROM runs
     WHERE suite_slug = ? ORDER BY created_at DESC LIMIT 40""",
  ("$SUITE",),
).fetchall()
for r in rows:
  if r["target"] != "local" or r["status"] != "completed":
    continue
  tc=db.loads(r["target_config"] or "{}", {})
  ck=tc.get("checkpoint") or tc.get("checkpoint_id") or ""
  if ck != "$CKPT":
    continue
  sm=db.loads(r["summary"] or "{}", {})
  if int(sm.get("tokens_in") or 0) > 0:
    print(r["id"]); break
else:
  print("")
PY
)

if [[ -n "$HAS" ]]; then
  say "already evaluated: $HAS"
  "$AL" report --run "$HAS" 2>&1 | tail -40 || true
  exit 0
fi

# stop demo to avoid OOM during local BFCL (loads model)
say "pausing nayeli-demo for GPU"
pkill -f 'nayeli-demo/app.py' 2>/dev/null || true
sleep 2
nvidia-smi --query-gpu=memory.used,memory.free --format=csv,noheader || true

say "start eval ckpt=$CKPT"
# foreground so we get a run id in log; BFCL parallel ~200 cases
"$AL" eval --suite "$SUITE" --target local --checkpoint "$CKPT" --concurrency 1 2>&1 | tee /tmp/v5_bfcl_out.txt
RUN=$(grep -oE 'run_[a-z0-9]+' /tmp/v5_bfcl_out.txt | tail -1 || true)
if [[ -z "$RUN" ]]; then
  RUN=$("$PY" - <<PY
from agentloom import db
c=db.open_db()
row=c.execute(
  """SELECT id, target_config FROM runs WHERE suite_slug=? AND target='local'
     ORDER BY created_at DESC LIMIT 5""",
  ("$SUITE",),
).fetchone()
# find matching
rows=c.execute(
  """SELECT id, target_config, status FROM runs WHERE suite_slug=? AND target='local'
     ORDER BY created_at DESC LIMIT 10""",
  ("$SUITE",),
).fetchall()
for r in rows:
  tc=db.loads(r["target_config"] or "{}", {})
  if tc.get("checkpoint")=="$CKPT":
    print(r["id"]); break
else:
  print(rows[0]["id"] if rows else "")
PY
)
fi
say "run=$RUN"
if [[ -n "$RUN" ]]; then
  "$AL" report --run "$RUN" 2>&1 | tee -a "$LOG" || true
  "$PY" - <<PY
from agentloom import db
import json
c=db.open_db()
r=c.execute("SELECT id,status,summary FROM runs WHERE id=?", ("$RUN",)).fetchone()
print(json.dumps({"id":r["id"],"status":r["status"],"summary":db.loads(r["summary"] or "{}", {})}, ensure_ascii=False, indent=2)[:4000])
PY
fi

say "restart demo"
bash /home/bysx/nayeli-work/_start_demo_v5.sh || true
say "done"

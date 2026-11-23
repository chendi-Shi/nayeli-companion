#!/usr/bin/env bash
# 等 HF LoRA 腾 GPU → 对 intimate agentloom checkpoint 跑 BFCL 评测（进排行榜）
set -euo pipefail
set -a
# shellcheck disable=SC1091
. /home/bysx/.agentloom.env
set +a
export PYTHONPATH=/home/bysx/agentloom/src
AL=/home/bysx/agentloom/.venv/bin/agentloom
CKPT="${CKPT:-ckpt_9a7086dcd018}"
SUITE="${SUITE:-bfcl-simple-python}"
LOG="${LOG:-/home/bysx/nayeli-work/eval_${CKPT}.log}"

say() { printf '[eval-ckpt] %s\n' "$*" | tee -a "$LOG"; }

say "waiting for run_hf_lora to release GPU..."
while pgrep -f 'train/run_hf_lora.py' >/dev/null 2>&1; do
  sleep 30
done
sleep 5
say "GPU free; starting eval ckpt=$CKPT suite=$SUITE"
nvidia-smi --query-gpu=memory.used,utilization.gpu --format=csv,noheader | tee -a "$LOG"

"$AL" eval \
  --suite "$SUITE" \
  --target local \
  --checkpoint "$CKPT" \
  --split test \
  --limit 40 \
  2>&1 | tee -a "$LOG"

say "done"
"$AL" checkpoints 2>&1 | head -8 | tee -a "$LOG"

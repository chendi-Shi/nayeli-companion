#!/usr/bin/env bash
# 加大床上数据：从 L4 重切 L5（不按 2500 截断）→ 混料 → 只重训 intimate-v3
set -euo pipefail
WORK="${WORK:-/home/bysx/nayeli-work}"
PY="${PY:-/home/bysx/chat-llm/.venv/bin/python}"
AGENTLOOM_ROOT="${AGENTLOOM_ROOT:-/home/bysx/agentloom}"
BASE="${BASE:-/home/bysx/chat-llm/outputs/en-sft-v1b-merged}"
DAILY_SRC="${DAILY_SRC:-/home/bysx/chat-llm-gf/training/sft/en_train_v1d_sel.jsonl}"
CURATED="$WORK/curated"
DATA_OUT="$WORK/train/data"
OUT="/home/bysx/chat-llm/outputs/en-sft-intimate-v3"
TAG=v3
PER_PHASE="${PER_PHASE:-20000}"          # 高于各 phase 存量 = 基本全留
DAILY_RATIO="${DAILY_RATIO:-0.10}"       # 少混日常，强化床上语域
EPOCHS="${EPOCHS:-3}"

export AGENTLOOM_ROOT AGENTLOOM_DEVICE=cuda PYTHONUNBUFFERED=1
export HF_ENDPOINT="${HF_ENDPOINT:-https://hf-mirror.com}"
export HF_HUB_DISABLE_XET=1

cd "$WORK"
echo "== phase counts L4 =="
"$PY" "$WORK/train/phase_count.py" "$CURATED/l4.jsonl"

echo "== L5 recut per-phase=$PER_PHASE =="
rm -f "$CURATED/train.jsonl" "$CURATED/dev.jsonl" "$CURATED/manual.jsonl" "$CURATED/report.md"
"$PY" "$WORK/curate_v2.py" \
  --outdir "$CURATED" \
  --resume-from L4 --until L5 \
  --per-phase "$PER_PHASE" \
  --dev 500 --manual 100

echo "== prep mix daily_ratio=$DAILY_RATIO =="
"$PY" "$WORK/train/prep_sft_mix.py" \
  --intimate "$CURATED/train.jsonl" \
  --daily "$DAILY_SRC" \
  --outdir "$DATA_OUT" \
  --intimate-name "intimate_$TAG" \
  --skip-daily \
  --daily-ratio "$DAILY_RATIO" \
  --seed 7

N=$(wc -l < "$DATA_OUT/intimate_$TAG.jsonl")
echo "== train intimate-v3 n=$N epochs=$EPOCHS =="
mkdir -p "$OUT"
"$PY" "$WORK/train/run_agentloom_lora.py" \
  --agentloom-root "$AGENTLOOM_ROOT" \
  --data "$DATA_OUT/intimate_$TAG.jsonl" \
  --base "$BASE" \
  --out "$OUT" \
  --epochs "$EPOCHS" --lr 1e-4 \
  --bs 2 --gas 8 --max-len 1536 \
  --r 16 --alpha 32 --warmup-ratio 0.03 \
  2>&1 | tee "$OUT/nohup.log"

echo "== smoke eval =="
"$PY" "$WORK/train/eval_intimate_smoke.py" \
  --base "$BASE" \
  --adapter "$OUT/final" \
  --persona "$WORK/persona_intimate.txt" \
  --out "$WORK/intimate_v3_smoke.md" \
  2>&1 | tee "$WORK/intimate_v3_smoke.log"

echo "done. adapter=$OUT/final  report=$WORK/intimate_v3_smoke.md"

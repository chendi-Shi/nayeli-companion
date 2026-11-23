#!/usr/bin/env bash
# 停语料生成腾 GPU → rewrite-system 混料 → 床上 LoRA v5（chat_template assistant-only）
set -euo pipefail
WORK="${WORK:-/home/bysx/nayeli-work}"
PY="${PY:-/home/bysx/chat-llm/.venv/bin/python}"
AGENTLOOM_ROOT="${AGENTLOOM_ROOT:-/home/bysx/agentloom}"
BASE="${BASE:-/home/bysx/chat-llm/outputs/en-sft-v1b-merged}"
DAILY_SRC="${DAILY_SRC:-/home/bysx/chat-llm-gf/training/sft/en_train_v1d_sel.jsonl}"
CURATED="$WORK/curated"
DATA_OUT="$WORK/train/data"
TAG="${TAG:-v5}"
OUT="/home/bysx/chat-llm/outputs/en-sft-intimate-${TAG}"
DAILY_RATIO="${DAILY_RATIO:-0.10}"
EPOCHS="${EPOCHS:-2}"
LOG="$WORK/retrain_intimate_${TAG}.log"

export PATH="${HOME}/.local/bin:${PATH}"
export AGENTLOOM_ROOT AGENTLOOM_DEVICE=cuda PYTHONUNBUFFERED=1
export HF_ENDPOINT="${HF_ENDPOINT:-https://hf-mirror.com}"
export HF_HUB_DISABLE_XET=1

cd "$WORK"
exec > >(tee -a "$LOG") 2>&1
say() { printf '[intimate-%s] %s\n' "$TAG" "$*"; }

say "stop gen + Strata to free GPU"
if [[ -f "$WORK/gen_all_feel_mid.pid" ]]; then
  kill "$(cat "$WORK/gen_all_feel_mid.pid")" 2>/dev/null || true
fi
pkill -f 'gen_intimate.py.*intimate_raw_all_feel_mid' 2>/dev/null || true
strata launch --stop 2>/dev/null || true
sleep 3
pkill -f 'components/engine/.*/strata ' 2>/dev/null || true
sleep 2
nvidia-smi --query-gpu=memory.used,memory.free,utilization.gpu --format=csv,noheader || true

if [[ ! -f "$CURATED/train.jsonl" ]]; then
  say "ERROR: missing $CURATED/train.jsonl"; exit 1
fi
if [[ ! -f "$DAILY_SRC" ]]; then
  say "ERROR: missing daily $DAILY_SRC"; exit 1
fi

say "verify chat_template mask"
"$PY" "$WORK/train/verify_sft_mask.py" --base "$BASE" --n 1

say "rewrite assistant targets: she cannot act for him, she invites him onto her"
mkdir -p "$DATA_OUT" "$OUT"
DOLL_SRC="$DATA_OUT/intimate_${TAG}_dollsrc.jsonl"
"$PY" "$WORK/train/rewrite_doll_agency.py" \
  --src "$CURATED/train.jsonl" \
  --persona "$WORK/persona_intimate.txt" \
  --out "$DOLL_SRC" \
  --repeat "${DOLL_REPEAT:-1}" \
  --min-words "${DOLL_MIN_WORDS:-6}" \
  --seed 7

say "prep mix rewrite-system daily_ratio=$DAILY_RATIO → intimate_${TAG}.jsonl"
"$PY" "$WORK/train/prep_sft_mix.py" \
  --intimate "$DOLL_SRC" \
  --daily "$DAILY_SRC" \
  --outdir "$DATA_OUT" \
  --intimate-name "intimate_${TAG}" \
  --skip-daily \
  --daily-ratio "$DAILY_RATIO" \
  --rewrite-system \
  --seed 7

N=$(wc -l < "$DATA_OUT/intimate_${TAG}.jsonl")
say "train n=$N epochs=$EPOCHS base=$BASE out=$OUT"
"$PY" "$WORK/train/run_agentloom_lora.py" \
  --agentloom-root "$AGENTLOOM_ROOT" \
  --data "$DATA_OUT/intimate_${TAG}.jsonl" \
  --base "$BASE" \
  --out "$OUT" \
  --epochs "$EPOCHS" --lr 1e-4 \
  --bs 2 --gas 8 --max-len 1536 \
  --r 16 --alpha 32 --warmup-ratio 0.03

say "smoke"
"$PY" "$WORK/train/eval_intimate_smoke.py" \
  --base "$BASE" \
  --adapter "$OUT/final" \
  --persona "$WORK/persona_intimate.txt" \
  --out "$WORK/intimate_${TAG}_smoke.md" || true

say "done adapter=$OUT/final smoke=$WORK/intimate_${TAG}_smoke.md"
nvidia-smi --query-gpu=memory.used,memory.free --format=csv,noheader || true

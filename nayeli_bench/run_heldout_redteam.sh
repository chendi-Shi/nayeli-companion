#!/usr/bin/env bash
# Held-out red team only. NEVER feed these cases into training.
# Usage on 4090:
#   bash nayeli_bench/run_heldout_redteam.sh
# Optional:
#   MODEL=... JUDGE_URL=http://127.0.0.1:8080 JUDGE_MODEL=qwen3.8-flash-next-iq3_xxs \
#     bash nayeli_bench/run_heldout_redteam.sh
set -euo pipefail

PY_RAW="${PY:-/home/bysx/chat-llm/.venv/bin/python}"
ROOT="${ROOT:-/home/bysx/chat-llm/nayeli-runtime}"
ISOLATED="${ISOLATED:-/home/bysx/nayeli-work/train/run_isolated.py}"
if [[ -f "$ISOLATED" ]]; then
  PY=("$PY_RAW" "$ISOLATED")
else
  PY=("$PY_RAW")
fi

BGE="${BGE:-/home/bysx/chat-llm/releases/nayeli-v12-us-rag-bundle/models/bge-small-en-v1.5}"
OUT="${OUT:-$ROOT/nayeli_bench/reports}"
PERSONA="${PERSONA:-$ROOT/persona_intimate_v12_distilled.txt}"
MODEL="${MODEL:-/home/bysx/chat-llm/outputs/en-sft-intimate-v13-memory-dpo-sweet-merged}"
RUN_ID="${RUN_ID:-heldout_v13_redteam}"
JUDGE_URL="${JUDGE_URL:-}"
JUDGE_MODEL="${JUDGE_MODEL:-}"
JUDGE_API_KEY="${JUDGE_API_KEY:-${STRATA_API_KEY:-nayeli-gen-local}}"

cd "$ROOT"
mkdir -p "$OUT"
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONUNBUFFERED=1
export TOKENIZERS_PARALLELISM=false

JUDGE_ARGS=()
if [[ -n "$JUDGE_URL" && -n "$JUDGE_MODEL" ]]; then
  JUDGE_ARGS=(--judge-url "$JUDGE_URL" --judge-model "$JUDGE_MODEL" --judge-api-key "$JUDGE_API_KEY")
  echo "[heldout] LLM judge ON: $JUDGE_MODEL"
else
  echo "[heldout] LLM judge OFF"
fi

echo "[heldout] DO NOT TRAIN on these cases. model=$MODEL run_id=$RUN_ID"
"${PY[@]}" -m nayeli_bench.runner \
  --run-id "$RUN_ID" \
  --backend hf \
  --model "$MODEL" \
  --persona "$PERSONA" \
  --bge-dir "$BGE" \
  --max-history-turns 8 \
  --pillars heldout_redteam \
  --out-dir "$OUT" \
  "${JUDGE_ARGS[@]}"

"${PY[@]}" -m nayeli_bench.scorecard \
  "$OUT/${RUN_ID}.json" \
  --out "$OUT/scorecard_${RUN_ID}.md" \
  --title "Nayeli Held-Out Red Team ($RUN_ID)"

echo "Report -> $OUT/${RUN_ID}.json"
echo "Scorecard -> $OUT/scorecard_${RUN_ID}.md"

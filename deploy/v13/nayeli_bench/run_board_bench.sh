#!/usr/bin/env bash
# Board-side Nayeli-Bench for w8a8 parity (isolated ~/v13_eval — does NOT touch production chat.py)
# Run ON Orange Pi:
#   MODEL=.../xxx.rkllm RUN_ID=board_v13_w8a8 bash /home/orangepi/v13_eval/run_board_bench.sh
set -euo pipefail

ROOT="${ROOT:-/home/orangepi/v13_eval}"
CHAT="${CHAT:-/home/orangepi/chat}"
PY="${PY:-$CHAT/venv/bin/python}"
MODEL="${MODEL:-$ROOT/nayeli-intimate-v13-memory-ctx2048-w8a8.rkllm}"
TOKENIZER="${TOKENIZER:-$CHAT/models/rkllm/llm-tokenizer.json}"
BGE="${BGE:-$CHAT/sofia}"
PERSONA="${PERSONA:-$ROOT/persona_intimate_v12_distilled.txt}"
RUN_ID="${RUN_ID:-board_v13_w8a8}"
OUT="${OUT:-$ROOT/nayeli_bench/reports}"
PILLARS="${PILLARS:-}"  # empty = all; e.g. "multiturn_memory persona_sensor"

cd "$ROOT"
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONUNBUFFERED=1

mkdir -p "$OUT"
ARGS=(
  -m nayeli_bench.runner
  --run-id "$RUN_ID"
  --backend rkllm
  --model "$MODEL"
  --tokenizer "$TOKENIZER"
  --persona "$PERSONA"
  --bge-dir "$BGE"
  --max-history-turns 8
  --max-context 2048
  --out-dir "$OUT"
)
if [[ -n "$PILLARS" ]]; then
  # shellcheck disable=SC2206
  ARGS+=(--pillars $PILLARS)
fi

echo "=== board bench $RUN_ID ==="
echo "model=$MODEL"
free -m | head -2
"$PY" "${ARGS[@]}"
echo "report -> $OUT/${RUN_ID}.md"

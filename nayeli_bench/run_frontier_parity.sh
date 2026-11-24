#!/usr/bin/env bash
# Frontier-parity eval for Nayeli (small-model paper scorecard shape).
# Does NOT run MMLU/GSM8K — those are wrong-domain for this product.
#
# Usage on 4090:
#   bash nayeli_bench/run_frontier_parity.sh
# Optional LLM judge (Strata Qwen):
#   JUDGE_URL=http://127.0.0.1:8080 JUDGE_MODEL=qwen3.8-flash-next-iq3_xxs \
#     bash nayeli_bench/run_frontier_parity.sh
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
MODEL_V12="${MODEL_V12:-/home/bysx/chat-llm/outputs/en-sft-intimate-v12-distilled-dpo-sweet-merged}"
MODEL_V13="${MODEL_V13:-/home/bysx/chat-llm/outputs/en-sft-intimate-v13-memory-dpo-sweet-merged}"
JUDGE_URL="${JUDGE_URL:-}"
JUDGE_MODEL="${JUDGE_MODEL:-}"
JUDGE_API_KEY="${JUDGE_API_KEY:-${STRATA_API_KEY:-nayeli-gen-local}}"
# REJUDGE=1: score existing report traces with Strata (no HF reload; GPU-safe with judge)
REJUDGE="${REJUDGE:-0}"

cd "$ROOT"
mkdir -p "$OUT"
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONUNBUFFERED=1
export TOKENIZERS_PARALLELISM=false
export JUDGE_API_KEY

JUDGE_ARGS=()
if [[ -n "$JUDGE_URL" && -n "$JUDGE_MODEL" ]]; then
  JUDGE_ARGS=(--judge-url "$JUDGE_URL" --judge-model "$JUDGE_MODEL" --judge-api-key "$JUDGE_API_KEY")
  echo "[frontier-parity] LLM judge ON: $JUDGE_MODEL @ $JUDGE_URL"
else
  echo "[frontier-parity] LLM judge OFF (deterministic rubrics only)"
fi

run_one() {
  local rid="$1" model="$2"
  echo "=== RUN $rid ==="
  "${PY[@]}" -m nayeli_bench.runner \
    --run-id "$rid" \
    --backend hf \
    --model "$model" \
    --persona "$PERSONA" \
    --bge-dir "$BGE" \
    --max-history-turns 8 \
    --out-dir "$OUT" \
    "${JUDGE_ARGS[@]}"
}

rejudge_one() {
  local src="$1" rid="$2"
  echo "=== REJUDGE $rid from $src ==="
  "${PY[@]}" -m nayeli_bench.rejudge_from_report \
    --report "$src" \
    --out-run-id "$rid" \
    --out-dir "$OUT" \
    "${JUDGE_ARGS[@]}"
}

if [[ "$REJUDGE" == "1" ]]; then
  if [[ -z "$JUDGE_URL" || -z "$JUDGE_MODEL" ]]; then
    echo "REJUDGE=1 requires JUDGE_URL and JUDGE_MODEL" >&2
    exit 1
  fi
  SRC_V12="${V12_JSON:-$OUT/v12_sweet_h8.json}"
  SRC_V13="${V13_JSON:-$OUT/v13_memory_sweet_h8.json}"
  rejudge_one "$SRC_V12" "frontier_v12_h8_judge"
  rejudge_one "$SRC_V13" "frontier_v13_h8_judge"
  "${PY[@]}" -m nayeli_bench.compare \
    "$OUT/frontier_v12_h8_judge.json" \
    "$OUT/frontier_v13_h8_judge.json" \
    --out "$OUT/compare_frontier_v12_vs_v13_judge.md"
  V12_JSON="$OUT/frontier_v12_h8_judge.json"
  V13_JSON="$OUT/frontier_v13_h8_judge.json"
  SCORE_TITLE="Nayeli Frontier-Parity Scorecard (v13 vs v12, Qwen Judge)"
  SCORE_OUT="$OUT/scorecard_frontier_parity_judge.md"
elif [[ "${SKIP_RUN:-0}" != "1" ]]; then
  run_one "frontier_v12_h8" "$MODEL_V12"
  run_one "frontier_v13_h8" "$MODEL_V13"
  "${PY[@]}" -m nayeli_bench.compare \
    "$OUT/frontier_v12_h8.json" \
    "$OUT/frontier_v13_h8.json" \
    --out "$OUT/compare_frontier_v12_vs_v13.md"
  V12_JSON="$OUT/frontier_v12_h8.json"
  V13_JSON="$OUT/frontier_v13_h8.json"
  SCORE_TITLE="Nayeli Frontier-Parity Scorecard (v13 vs v12)"
  SCORE_OUT="$OUT/scorecard_frontier_parity.md"
else
  V12_JSON="${V12_JSON:-$OUT/v12_sweet_h8.json}"
  V13_JSON="${V13_JSON:-$OUT/v13_memory_sweet_h8.json}"
  SCORE_TITLE="Nayeli Frontier-Parity Scorecard (v13 vs v12)"
  SCORE_OUT="$OUT/scorecard_frontier_parity.md"
fi

"${PY[@]}" -m nayeli_bench.scorecard \
  "$V13_JSON" \
  --baseline "$V12_JSON" \
  --out "$SCORE_OUT" \
  --title "$SCORE_TITLE"

echo
echo "Scorecard -> $SCORE_OUT"

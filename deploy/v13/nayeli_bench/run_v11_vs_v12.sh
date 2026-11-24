#!/usr/bin/env bash
# One-command A/B evaluation of v11-voice vs v12-distilled on Nayeli-Bench (40 cases / 4 pillars)
# Run on 4090 once GPU is free (~30s total):
#   bash /home/bysx/chat-llm/nayeli-runtime/nayeli_bench/run_v11_vs_v12.sh
set -euo pipefail

PY="${PY:-/home/bysx/chat-llm/.venv/bin/python}"
ROOT="${ROOT:-/home/bysx/chat-llm/nayeli-runtime}"
BGE="${BGE:-/home/bysx/chat-llm/models/bge-small-en-v1.5}"
OUT="${OUT:-$ROOT/nayeli_bench/reports}"

cd "$ROOT"

echo "=== [1/3] Running Nayeli-Bench on v11-voice (1267-tok prompt, max_hist=3) ==="
PYTHONPATH="$ROOT" "$PY" -m nayeli_bench.runner \
  --run-id v11_voice_h3 \
  --backend hf \
  --model /home/bysx/chat-llm/outputs/en-sft-intimate-v11-voice-merged \
  --persona "$ROOT/persona_intimate.txt" \
  --bge-dir "$BGE" \
  --max-history-turns 3 \
  --out-dir "$OUT"

echo "=== [2/3] Running Nayeli-Bench on v12-distilled (451-tok prompt, max_hist=8) ==="
PYTHONPATH="$ROOT" "$PY" -m nayeli_bench.runner \
  --run-id v12_distilled_h8 \
  --backend hf \
  --model /home/bysx/chat-llm/outputs/en-sft-intimate-v12-distilled-dpo-sweet-merged \
  --persona "$ROOT/persona_intimate_v12_distilled.txt" \
  --bge-dir "$BGE" \
  --max-history-turns 8 \
  --out-dir "$OUT"

echo "=== [3/3] Generating A/B Comparison Report ==="
PYTHONPATH="$ROOT" "$PY" -m nayeli_bench.compare \
  "$OUT/v11_voice_h3.json" \
  "$OUT/v12_distilled_h8.json" \
  --out "$OUT/compare_v11_vs_v12.md"

cat "$OUT/compare_v11_vs_v12.md"

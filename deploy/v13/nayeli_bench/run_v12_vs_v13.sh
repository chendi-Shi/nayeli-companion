#!/usr/bin/env bash
# A/B: v12 sweet DPO vs v13 memory DPO on Nayeli-Bench (54 cases / 5 pillars)
# Run on 4090:
#   bash /home/bysx/chat-llm/nayeli-runtime/nayeli_bench/run_v12_vs_v13.sh
set -euo pipefail

PY_RAW="${PY:-/home/bysx/chat-llm/.venv/bin/python}"
ROOT="${ROOT:-/home/bysx/chat-llm/nayeli-runtime}"
# Isolate anaconda site-packages (torchvision clash)
if [[ -f /home/bysx/nayeli-work/train/run_isolated.py ]]; then
  PY=("$PY_RAW" /home/bysx/nayeli-work/train/run_isolated.py)
else
  PY=("$PY_RAW")
fi
BGE="${BGE:-/home/bysx/chat-llm/releases/nayeli-v12-us-rag-bundle/models/bge-small-en-v1.5}"
OUT="${OUT:-$ROOT/nayeli_bench/reports}"
PERSONA="${PERSONA:-$ROOT/persona_intimate_v12_distilled.txt}"

cd "$ROOT"
mkdir -p "$OUT"
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONUNBUFFERED=1
export TOKENIZERS_PARALLELISM=false

echo "=== [1/3] v12 distilled + sweet DPO (baseline) ==="
"${PY[@]}" -m nayeli_bench.runner \
  --run-id v12_sweet_h8 \
  --backend hf \
  --model /home/bysx/chat-llm/outputs/en-sft-intimate-v12-distilled-dpo-sweet-merged \
  --persona "$PERSONA" \
  --bge-dir "$BGE" \
  --max-history-turns 8 \
  --out-dir "$OUT"

echo "=== [2/3] v13 memory + mild DPO ==="
"${PY[@]}" -m nayeli_bench.runner \
  --run-id v13_memory_sweet_h8 \
  --backend hf \
  --model /home/bysx/chat-llm/outputs/en-sft-intimate-v13-memory-dpo-sweet-merged \
  --persona "$PERSONA" \
  --bge-dir "$BGE" \
  --max-history-turns 8 \
  --out-dir "$OUT"

echo "=== [3/3] A/B compare ==="
"${PY[@]}" -m nayeli_bench.compare \
  "$OUT/v12_sweet_h8.json" \
  "$OUT/v13_memory_sweet_h8.json" \
  --out "$OUT/compare_v12_vs_v13.md"

echo
cat "$OUT/compare_v12_vs_v13.md"

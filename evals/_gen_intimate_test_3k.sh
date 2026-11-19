#!/usr/bin/env bash
# 生成床上测试集 ~3000 条（7 phase × 429），走 DeepSeek，不占 Strata/对话 GPU
set -euo pipefail
WORK=/home/bysx/nayeli-work
cd "$WORK"

# load DEEPSEEK_API_KEY
if [[ -f /home/bysx/llm-eval/.env ]]; then
  set -a
  # shellcheck disable=SC1091
  . /home/bysx/llm-eval/.env
  set +a
fi
: "${DEEPSEEK_API_KEY:?missing DEEPSEEK_API_KEY}"

OUT="$WORK/intimate_test_3k.jsonl"
LOG="$WORK/gen_intimate_test_3k.log"
REV="$WORK/intimate_test_3k_review.md"
PERSONA="$WORK/persona_intimate.txt"
PER_PHASE=429   # 7 × 429 = 3003

# fresh test set
: >"$OUT"
pkill -f 'gen_intimate.py.*intimate_test_3k' 2>/dev/null || true
sleep 1

nohup python3 "$WORK/gen_intimate.py" \
  --base-url https://api.deepseek.com \
  --model deepseek-chat \
  --api-key "$DEEPSEEK_API_KEY" \
  --persona "$PERSONA" \
  --phases P0 P1 P2 P3 P4 P7 PX \
  --per-phase "$PER_PHASE" \
  --workers 4 \
  --max-tokens 2048 \
  --http-timeout 180 \
  --source intimate-test-deepseek \
  --out "$OUT" \
  --review "$REV" \
  >"$LOG" 2>&1 &
echo $! >"$WORK/gen_intimate_test_3k.pid"
echo "started pid=$(cat "$WORK/gen_intimate_test_3k.pid") target=$((PER_PHASE*7)) out=$OUT"
sleep 3
tail -20 "$LOG"

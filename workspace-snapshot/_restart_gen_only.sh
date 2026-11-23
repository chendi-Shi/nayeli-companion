#!/usr/bin/env bash
set -euo pipefail
cd /home/bysx/nayeli-work
API_KEY=nayeli-gen-local
MODEL_ID=qwen3.8-flash-next-iq3_xxs
OUT=/home/bysx/nayeli-work/intimate_raw_all_feel_mid.jsonl
LOG=/home/bysx/nayeli-work/gen_all_feel_mid.log
REV=/home/bysx/nayeli-work/intimate_review_all_feel_mid.md
PERSONA=/home/bysx/nayeli-work/persona_intimate.txt

if [[ -f gen_all_feel_mid.pid ]]; then
  kill "$(cat gen_all_feel_mid.pid)" 2>/dev/null || true
fi
pkill -f 'gen_intimate.py.*intimate_raw_all_feel_mid' 2>/dev/null || true
sleep 2

# keep existing rows; continue all phases
nohup python3 /home/bysx/nayeli-work/gen_intimate.py \
  --base-url http://127.0.0.1:8080/v1 \
  --model "${MODEL_ID}" \
  --api-key "${API_KEY}" \
  --persona "${PERSONA}" \
  --phases P0 P1 P2 P3 P4 P7 PX \
  --per-phase 800 \
  --workers 2 \
  --max-tokens 1536 \
  --http-timeout 600 \
  --source qwen4090-feel-mid \
  --out "${OUT}" \
  --review "${REV}" \
  --append \
  >"${LOG}" 2>&1 &
echo $! >gen_all_feel_mid.pid
echo "restarted gen pid=$(cat gen_all_feel_mid.pid) existing=$(wc -l < "$OUT")"
sleep 2
tail -15 "$LOG"

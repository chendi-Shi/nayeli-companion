#!/usr/bin/env bash
# Launch Strata Qwen on 4090 and generate all bed phases with mid-long feel lines.
set -euo pipefail
export PATH="${HOME}/.local/bin:${PATH}"
cd /home/bysx/nayeli-work

echo "[1] free GPU (stop nayeli-demo if holding VRAM)"
if [[ -f /home/bysx/nayeli-demo/demo.pid ]]; then
  kill "$(cat /home/bysx/nayeli-demo/demo.pid)" 2>/dev/null || true
fi
pkill -f '/home/bysx/nayeli-demo/app.py' 2>/dev/null || true
sleep 2
nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv || true

echo "[2] stop any old strata"
strata launch --stop 2>/dev/null || true
sleep 2

API_KEY="${STRATA_API_KEY:-nayeli-gen-local}"
FAMILY="${FAMILY:-qwen}"
MODEL="${MODEL:-IQ3_XXS}"
CONTEXT="${CONTEXT:-32k}"

echo "[3] launch strata ${FAMILY}/${MODEL} context=${CONTEXT}"
nohup env STRATA_SOURCE="${STRATA_SOURCE:-modelscope}" \
  strata launch --family "$FAMILY" --model "$MODEL" --context "$CONTEXT" \
  --vision off --drafting off --api-key "$API_KEY" --yes --no-tui \
  >/home/bysx/strata_launch.log 2>&1 &
echo $! >/home/bysx/strata_launch.pid
echo "strata pid=$(cat /home/bysx/strata_launch.pid)"

echo "[4] wait for :8080"
for i in $(seq 1 90); do
  if curl -sf -m 2 -H "Authorization: Bearer ${API_KEY}" \
       http://127.0.0.1:8080/v1/models >/tmp/strata_models.json 2>/dev/null; then
    echo "strata up after ${i}0s"
    cat /tmp/strata_models.json | head -c 600
    echo
    break
  fi
  # also accept without auth
  if curl -sf -m 2 http://127.0.0.1:8080/v1/models >/tmp/strata_models.json 2>/dev/null; then
    echo "strata up (no auth) after ${i}0s"
    break
  fi
  sleep 10
  if [[ $i -eq 90 ]]; then
    echo "strata failed to come up; last log:"
    tail -40 /home/bysx/strata_launch.log
    exit 1
  fi
done

MODEL_ID=$(python3 - <<'PY'
import json
d=json.load(open("/tmp/strata_models.json"))
print(d["data"][0]["id"])
PY
)
echo "model_id=${MODEL_ID}"

PERSONA=/home/bysx/nayeli-work/persona_intimate.txt
if [[ ! -f "$PERSONA" ]]; then
  PERSONA=/home/bysx/llm-eval/prompts/persona_intimate.txt
fi

OUT=/home/bysx/nayeli-work/intimate_raw_all_feel_mid.jsonl
LOG=/home/bysx/nayeli-work/gen_all_feel_mid.log
REV=/home/bysx/nayeli-work/intimate_review_all_feel_mid.md

echo "[5] start gen_intimate all bed phases -> ${OUT}"
# all bed process phases simultaneously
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
echo $! >/home/bysx/nayeli-work/gen_all_feel_mid.pid
echo "gen pid=$(cat /home/bysx/nayeli-work/gen_all_feel_mid.pid) log=${LOG}"
sleep 3
tail -20 "${LOG}" || true

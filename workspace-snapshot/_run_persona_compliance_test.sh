#!/usr/bin/env bash
set -euo pipefail
export PYTHONUNBUFFERED=1
WORK=/home/bysx/nayeli-work
PY=/home/bysx/chat-llm/.venv/bin/python
API_KEY="${STRATA_API_KEY:-nayeli-gen-local}"
LOG=$WORK/persona_compliance_test.log

exec > >(tee -a "$LOG") 2>&1
echo "[compliance-test] stop Strata to free GPU"
strata launch --stop 2>/dev/null || true
pkill -9 -f 'components/engine/.*/strata ' 2>/dev/null || true
pkill -f '/home/bysx/nayeli-demo/app.py' 2>/dev/null || true
sleep 3
nvidia-smi --query-gpu=memory.used,memory.free --format=csv,noheader || true

echo "[compliance-test] run cases"
"$PY" "$WORK/_test_persona_compliance.py" \
  --root "$WORK" \
  --out "$WORK/persona_compliance_test.json"
CODE=$?

echo "[compliance-test] restart Strata judge (best-effort)"
nohup env STRATA_SOURCE="${STRATA_SOURCE:-modelscope}" \
  strata launch --family qwen --model IQ3_XXS --context 32k \
  --vision off --drafting off --api-key "$API_KEY" --yes --no-tui \
  >/home/bysx/strata_launch.log 2>&1 &
echo "[compliance-test] exit=$CODE"
exit "$CODE"

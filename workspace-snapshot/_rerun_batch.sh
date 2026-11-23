#!/usr/bin/env bash
set -euo pipefail
python3 /tmp/_patch_inference_tok.py
cp /tmp/_batch_agentloom_eval.sh /home/bysx/nayeli-work/_batch_agentloom_eval.sh
chmod +x /home/bysx/nayeli-work/_batch_agentloom_eval.sh

set -a
# shellcheck disable=SC1091
. /home/bysx/.agentloom.env
set +a
export PYTHONPATH=/home/bysx/agentloom/src
PY=/home/bysx/agentloom/.venv/bin/python

echo "=== smoke tokenizer+generate ==="
"$PY" <<'PY'
from agentloom import inference
out = inference.generate(
    [{"role":"user","content":"Say hi in one word."}],
    base_model="/home/bysx/chat-llm/outputs/en-sft-v1b-merged",
    adapter="/home/bysx/chat-llm/outputs/en-sft-intimate-v4-hf/final",
    max_new_tokens=16,
)
print("SMOKE_OK", {k: out[k] for k in ("text","tokens_in","tokens_out","latency_ms")})
inference.clear_cache()
PY

mkdir -p /home/bysx/nayeli-work/agentloom_rank
pkill -f '_batch_agentloom_eval.sh' 2>/dev/null || true
sleep 1
export LIMIT="${LIMIT:-40}"
nohup bash /home/bysx/nayeli-work/_batch_agentloom_eval.sh \
  > /home/bysx/nayeli-work/agentloom_rank/nohup_outer.log 2>&1 &
echo PID=$!
sleep 3
tail -30 /home/bysx/nayeli-work/agentloom_rank/batch_eval.log || true

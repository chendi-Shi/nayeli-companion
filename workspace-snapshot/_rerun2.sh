#!/usr/bin/env bash
set -euo pipefail
python3 /tmp/_patch_inference_tti.py
cp /tmp/_batch_agentloom_eval.sh /home/bysx/nayeli-work/_batch_agentloom_eval.sh
chmod +x /home/bysx/nayeli-work/_batch_agentloom_eval.sh
set -a; . /home/bysx/.agentloom.env; set +a
export PYTHONPATH=/home/bysx/agentloom/src
PY=/home/bysx/agentloom/.venv/bin/python

"$PY" <<'PY'
from agentloom import inference
out = inference.generate(
    [{"role":"user","content":"Say hi in one word."}],
    base_model="/home/bysx/chat-llm/outputs/en-sft-v1b-merged",
    adapter="/home/bysx/chat-llm/outputs/en-sft-intimate-v4-hf/final",
    max_new_tokens=16,
)
print("SMOKE_OK", out)
inference.clear_cache()
PY

pkill -f '_batch_agentloom_eval.sh' 2>/dev/null || true
sleep 1
export LIMIT=40
nohup bash /home/bysx/nayeli-work/_batch_agentloom_eval.sh \
  > /home/bysx/nayeli-work/agentloom_rank/nohup_outer.log 2>&1 &
echo PID=$!
sleep 5
tail -25 /home/bysx/nayeli-work/agentloom_rank/batch_eval.log || true

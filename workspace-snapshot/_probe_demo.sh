#!/usr/bin/env bash
set -uo pipefail
head -160 /home/bysx/nayeli-demo/app.py
echo '===='
if [[ -f /home/bysx/nayeli-demo/demo.pid ]]; then
  pid=$(cat /home/bysx/nayeli-demo/demo.pid)
  echo "demo.pid=$pid"
  ps -p "$pid" -o args= || true
fi
echo '==== port 8000'
curl -sS http://127.0.0.1:8000/ | head -30
echo
curl -sS http://127.0.0.1:8000/api/models 2>/dev/null | head -80
echo
echo '==== models config grep'
grep -nE 'v1d|intimate|MODELS|adapter|7860|8000|gradio' /home/bysx/nayeli-demo/app.py | head -40
ls /home/bysx/chat-llm/outputs/en-sft-v1d-merged /home/bysx/chat-llm/outputs/en-sft-intimate-v4-hf/final /home/bysx/chat-llm/outputs/en-sft-intimate-v4-agentloom/final 2>&1 | head -20
# batch eval still holding GPU?
pgrep -af 'agentloom eval|_batch_agentloom' | head -5
nvidia-smi --query-gpu=memory.used,utilization.gpu --format=csv,noheader

#!/bin/bash
cd /home/bysx/nayeli-demo
pkill -9 -f "python -u app.py"
sleep 3
export PORT=7860
export MODEL_V1D=/home/bysx/chat-llm/outputs/en-sft-v1d-merged
export MODEL_INTIMATE_V5=/home/bysx/chat-llm/outputs/en-sft-intimate-v5-merged
export MODEL_INTIMATE_V4=/home/bysx/chat-llm/outputs/en-sft-intimate-v4-agentloom-merged
export INTIMATE_CARD_PATH=/home/bysx/nayeli-demo/persona_intimate.txt
export DAILY_CARD_PATH=/home/bysx/nayeli-demo/persona_daily.txt
nohup /home/bysx/chat-llm/.venv/bin/python -u app.py > demo.log 2>&1 < /dev/null &
echo "started $!"

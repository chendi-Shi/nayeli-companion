#!/usr/bin/env bash
set -euo pipefail
pkill -f '_eval_ckpt_after_hf.sh' 2>/dev/null || true
sleep 1
ls -la /home/bysx/chat-llm/outputs/en-sft-intimate-v4-hf/final 2>&1 | head -5
# quick: use LIMIT=40 for first leaderboard pass (full later via LIMIT=0)
export LIMIT="${LIMIT:-40}"
export SUITE=bfcl-simple-python
export SPLIT=test
chmod +x /home/bysx/nayeli-work/_batch_agentloom_eval.sh
nohup bash /home/bysx/nayeli-work/_batch_agentloom_eval.sh \
  > /home/bysx/nayeli-work/agentloom_rank/nohup_outer.log 2>&1 &
echo PID=$!
sleep 2
mkdir -p /home/bysx/nayeli-work/agentloom_rank
tail -20 /home/bysx/nayeli-work/agentloom_rank/batch_eval.log 2>/dev/null || tail -20 /home/bysx/nayeli-work/agentloom_rank/nohup_outer.log 2>/dev/null || true
pgrep -af '_batch_agentloom_eval|agentloom eval' | head -10

#!/bin/bash
echo "=== log tail ==="
tail -50 /home/bysx/nayeli-work/intimate_test_3k_eval_agentloom.log 2>/dev/null || echo "(no log)"
echo "=== preds ==="
wc -l /home/bysx/nayeli-work/intimate_test_3k_preds.jsonl 2>/dev/null || echo 0
echo "=== gpu ==="
nvidia-smi --query-gpu=memory.used,memory.free --format=csv,noheader
echo "=== procs ==="
pgrep -af 'run_intimate_test_3k|_gen_intimate|intimate-v5|agentloom eval' | grep -v pgrep | head -10
echo "=== done marker ==="
tail -5 /home/bysx/nayeli-work/intimate_test_3k_last_run.txt 2>/dev/null || true
grep -E 'DONE|FAIL|Error|Traceback|gen [0-9]' /home/bysx/nayeli-work/intimate_test_3k_eval_agentloom.log 2>/dev/null | tail -15

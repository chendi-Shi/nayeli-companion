#!/bin/bash
set -euo pipefail
cd /home/orangepi/chat
echo "=== config.py ==="
cat config.py
echo
echo "=== config dir ==="
ls -la config/
for f in config/*; do echo "--- $f ---"; head -80 "$f"; done
echo
echo "=== rkllm refs in chat.py ==="
grep -n 'rkllm\|\.rkllm\|RKLLM\|model_path\|MODEL\|minicpm\|llm_path' chat.py | head -40
echo
echo "=== personas ==="
ls -la sofia/personas/
head -40 sofia/personas/nayeli_girlfriend_v2.json
echo
echo "=== convert tools? ==="
find /home/orangepi /usr/local -iname '*rkllm*' 2>/dev/null | head -40
ls runtime-1.3.0 2>/dev/null | head -20
echo DONE

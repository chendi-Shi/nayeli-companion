#!/bin/bash
set -euo pipefail
cd /home/orangepi/chat
echo "=== tree depth2 ==="
find . -maxdepth 2 -type d | head -80
echo "=== models ==="
find models -type f 2>/dev/null | head -40
ls -lh models/rkllm/ 2>/dev/null
echo "=== key scripts ==="
ls -la *.py *.sh *.json *.md 2>/dev/null | head -40
ls sofia 2>/dev/null | head -30
echo "=== grep model path ==="
rg -n 'rkllm|minicpm|\.rkllm|MODEL|daily|intimate|adapter|persona' -g '*.py' -g '*.json' -g '*.sh' -g '*.md' -g '*.yml' -g '*.yaml' 2>/dev/null | head -60
echo "=== systemd/user services ==="
ls /etc/systemd/system/*chat* /etc/systemd/system/*sofia* /etc/systemd/system/*nayeli* 2>/dev/null || true
crontab -l 2>/dev/null | head -20 || true
echo "=== running python ==="
ps aux | grep -iE 'python|rkllm|sofia|chat' | grep -v grep | head -20
echo "=== cm5_startup ==="
head -80 /home/orangepi/cm5_startup.py
echo DONE

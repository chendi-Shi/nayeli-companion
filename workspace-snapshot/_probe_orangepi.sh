#!/bin/bash
set -euo pipefail
echo "=== model ==="
cat /proc/device-tree/model 2>/dev/null; echo
echo "=== home ==="
ls -la /home/orangepi | head -50
echo "=== find models ==="
find /home/orangepi /opt /usr/local /data /mnt -maxdepth 4 \
  \( -iname '*minicpm*' -o -iname '*nayeli*' -o -iname '*lora*' -o -iname '*sft*' -o -iname '*gguf*' -o -iname '*rknn*' \) \
  2>/dev/null | head -80
echo "=== running ==="
ps aux | grep -iE 'python|llama|ollama|minicpm|demo|uvicorn|flask|gradio' | grep -v grep | head -20
echo "=== ports ==="
ss -lntp 2>/dev/null | head -30 || netstat -lntp 2>/dev/null | head -30
echo "=== systemd ==="
systemctl list-units --type=service --all 2>/dev/null | grep -iE 'minicpm|nayeli|chat|demo|llama|ollama' || true
ls /etc/systemd/system/*.service 2>/dev/null | head -40
echo "=== disk ==="
df -h / /home 2>/dev/null | head -10
echo DONE

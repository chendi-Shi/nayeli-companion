#!/usr/bin/env bash
# Run on Orange Pi (or via ssh) after the two .rkllm files are in ~/chat/models/rkllm/
set -euo pipefail
CFG=/home/orangepi/chat/config/board.local.toml
RKDIR=/home/orangepi/chat/models/rkllm
test -f "$RKDIR/nayeli-daily-v1d-w8a8.rkllm"
test -f "$RKDIR/nayeli-intimate-v5-w8a8.rkllm"
cp -a "$CFG" "$CFG.bak.$(date +%Y%m%d%H%M%S)"
# Point local NPU model at intimate-v5 (bed / offline). Daily v1d kept on disk for swap.
if grep -q '^RKLLM_MODEL' "$CFG"; then
  sed -i 's|^RKLLM_MODEL *=.*|RKLLM_MODEL = "/home/orangepi/chat/models/rkllm/nayeli-intimate-v5-w8a8.rkllm"|' "$CFG"
else
  printf '\nRKLLM_MODEL = "/home/orangepi/chat/models/rkllm/nayeli-intimate-v5-w8a8.rkllm"\n' >> "$CFG"
fi
# Ensure comments document the daily path
grep -q 'nayeli-daily-v1d-w8a8.rkllm' "$CFG" || \
  sed -i '/^RKLLM_MODEL/a # daily companion (local): /home/orangepi/chat/models/rkllm/nayeli-daily-v1d-w8a8.rkllm' "$CFG"
echo "patched $CFG"
grep -n 'RKLLM_MODEL\|nayeli-' "$CFG"
ls -lah "$RKDIR"/nayeli-*.rkllm "$RKDIR"/sofia-minicpm5-1b-v0923.rkllm 2>/dev/null || true
echo "Restart chat: cd ~/chat && ./run.sh"

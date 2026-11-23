#!/usr/bin/env bash
# Push converted Nayeli .rkllm files to Orange Pi.
# From Mac (models already in /tmp/nayeli-rkllm) OR from 4090 (models in chat-llm/rkllm).
set -euo pipefail
BOARD="${BOARD:-orangepi@192.168.1.38}"
DEST="${DEST:-/home/orangepi/chat/models/rkllm}"

if [[ -f /tmp/nayeli-rkllm/nayeli-daily-v1d-w8a8.rkllm ]]; then
  SRC=/tmp/nayeli-rkllm
elif [[ -f /home/bysx/chat-llm/rkllm/nayeli-daily-v1d-w8a8.rkllm ]]; then
  SRC=/home/bysx/chat-llm/rkllm
else
  echo "missing nayeli-*.rkllm under /tmp/nayeli-rkllm or /home/bysx/chat-llm/rkllm" >&2
  exit 1
fi

scp -o StrictHostKeyChecking=no \
  "$SRC/nayeli-daily-v1d-w8a8.rkllm" \
  "$SRC/nayeli-intimate-v5-w8a8.rkllm" \
  "$BOARD:$DEST/"
echo "PUSHED -> $BOARD:$DEST"

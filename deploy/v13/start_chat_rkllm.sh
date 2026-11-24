#!/usr/bin/env bash
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
PY="${PY:-/home/orangepi/chat/venv/bin/python}"
cd "$DIR"
exec "$PY" -m runtime.run_chat \
  --bundle "$DIR/release_rkllm.json" \
  --memory-path "$DIR/logs/user_memory.json" \
  --compliance-audit "$DIR/logs/compliance_audit.jsonl" \
  --telemetry "$DIR/logs/telemetry_rkllm.jsonl" "$@"

#!/usr/bin/env bash
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
PY="${PY:-/home/bysx/chat-llm/.venv/bin/python}"
cd "$DIR"
exec "$PY" -m runtime.run_chat \
  --bundle "$DIR/release_hf.json" \
  --memory-path "$DIR/logs/user_memory.json" \
  --compliance-audit "$DIR/logs/compliance_audit.jsonl" \
  --telemetry "$DIR/logs/telemetry_hf.jsonl" "$@"

#!/bin/bash
set -euo pipefail
echo "=== models ==="
curl -sS http://127.0.0.1:8080/v1/models -H 'Authorization: Bearer nayeli-gen-local' | head -c 1200
echo
echo "=== chat ==="
curl -sS http://127.0.0.1:8080/v1/chat/completions \
  -H 'Authorization: Bearer nayeli-gen-local' \
  -H 'Content-Type: application/json' \
  -d '{"model":"qwen3.8-flash-next-iq3_xxs","messages":[{"role":"user","content":"Reply with JSON only: {\"score\":0.8,\"reason\":\"ok\"}"}],"temperature":0,"max_tokens":256}' | head -c 3000
echo

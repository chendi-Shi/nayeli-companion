#!/bin/bash
set -euo pipefail
echo "=== judge_health-like (max_tokens=64 + system) ==="
curl -sS http://127.0.0.1:8080/v1/chat/completions \
  -H 'Authorization: Bearer nayeli-gen-local' \
  -H 'Content-Type: application/json' \
  -d '{"model":"qwen3.8-flash-next-iq3_xxs","temperature":0,"max_tokens":64,"messages":[{"role":"system","content":"只输出 JSON：{\"score\": 0~1, \"reason\": \"一句话\"}。"},{"role":"user","content":"{\"ping\": \"测试\", \"expected\": \"ok\"}"}]}'
echo
echo
echo "=== max_tokens=256 ==="
curl -sS http://127.0.0.1:8080/v1/chat/completions \
  -H 'Authorization: Bearer nayeli-gen-local' \
  -H 'Content-Type: application/json' \
  -d '{"model":"qwen3.8-flash-next-iq3_xxs","temperature":0,"max_tokens":256,"messages":[{"role":"system","content":"只输出 JSON：{\"score\": 0~1, \"reason\": \"一句话\"}。"},{"role":"user","content":"{\"ping\": \"测试\", \"expected\": \"ok\"}"}]}'
echo
echo
echo "=== try disable thinking ==="
for body in \
  '{"model":"qwen3.8-flash-next-iq3_xxs","temperature":0,"max_tokens":64,"enable_thinking":false,"messages":[{"role":"user","content":"只输出 JSON：{\"score\":0.8,\"reason\":\"ok\"}"}]}' \
  '{"model":"qwen3.8-flash-next-iq3_xxs","temperature":0,"max_tokens":64,"chat_template_kwargs":{"enable_thinking":false},"messages":[{"role":"user","content":"只输出 JSON：{\"score\":0.8,\"reason\":\"ok\"}"}]}' \
  '{"model":"qwen3.8-flash-next-iq3_xxs","temperature":0,"max_tokens":64,"reasoning_effort":"none","messages":[{"role":"user","content":"只输出 JSON：{\"score\":0.8,\"reason\":\"ok\"}"}]}'
do
  echo "--- body keys ---"
  echo "$body" | python3 -c 'import sys,json; print(sorted(json.load(sys.stdin).keys()))'
  curl -sS http://127.0.0.1:8080/v1/chat/completions \
    -H 'Authorization: Bearer nayeli-gen-local' \
    -H 'Content-Type: application/json' \
    -d "$body" | python3 -c 'import sys,json; d=json.load(sys.stdin); m=d["choices"][0]["message"]; print("content=",repr(m.get("content"))[:200]); print("reasoning=",repr(m.get("reasoning_content"))[:200] if m.get("reasoning_content") else None); print("finish=",d["choices"][0].get("finish_reason"), "usage=",d.get("usage"))'
  echo
done

#!/usr/bin/env bash
echo '=== listening openai-ish ports ==='
ss -lntp 2>/dev/null | grep -E ':(8000|8001|8080|8888|3000|5000|6006|7000|7860|8770|11434)\b' || true
echo '=== env hints ==='
for f in /home/bysx/llm-eval/.env /home/bysx/.agentloom.env /home/bysx/nayeli-work/.env /home/bysx/chat-llm/.env; do
  [[ -f "$f" ]] || continue
  echo "-- $f"
  grep -iE 'URL|ENDPOINT|BASE|KEY|QWEN|MODEL|VLLM|HOST|PORT|SILICON|DASHSCOPE|OPENROUTER' "$f" 2>/dev/null | sed -E 's/(KEY|TOKEN|SECRET|PASSWORD)=.*/\1=***/I' || true
done
echo '=== process hints ==='
ps aux | grep -iE 'vllm|sglang|llama.cpp|ollama|strata|qwen|125|235' | grep -v grep | head -30
echo '=== curl local candidates ==='
for u in \
  http://127.0.0.1:8000/v1/models \
  http://127.0.0.1:8001/v1/models \
  http://127.0.0.1:8080/v1/models \
  http://127.0.0.1:8888/v1/models \
  http://127.0.0.1:11434/v1/models \
  http://192.168.1.12:8000/v1/models \
  http://192.168.1.12:8080/v1/models
 do
  code=$(curl -sS -m 2 -o /tmp/m.json -w '%{http_code}' "$u" 2>/dev/null || echo fail)
  echo "$code $u"
  if [[ "$code" == "200" ]]; then head -c 400 /tmp/m.json; echo; fi
done
echo '=== lan scan common hosts briefly ==='
for h in 192.168.1.1 192.168.1.10 192.168.1.11 192.168.1.12 192.168.1.13 192.168.1.20 192.168.1.34 192.168.1.100 192.168.1.119 192.168.2.119; do
  for p in 8000 8001 8080 8888; do
    code=$(curl -sS -m 1 -o /dev/null -w '%{http_code}' "http://$h:$p/v1/models" 2>/dev/null || true)
    if [[ "$code" == "200" || "$code" == "401" ]]; then
      echo "HIT $code http://$h:$p/v1/models"
      curl -sS -m 2 "http://$h:$p/v1/models" 2>/dev/null | head -c 300; echo
    fi
  done
done
echo '=== history files mentioning 125b ==='
rg -n -i '125b|235b|qwen3\.?125|qwen.*125|openai.?compatible|/v1/models' /home/bysx/nayeli-work /home/bysx/llm-eval --glob '!**/neck-pb8/**' --glob '!**/.cache/**' 2>/dev/null | head -40

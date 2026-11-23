#!/usr/bin/env bash
# Merge intimate-v5 LoRA → start nayeli-demo with v1d + intimate-v5
set -euo pipefail
PY="${PY:-/home/bysx/chat-llm/.venv/bin/python}"
BASE=/home/bysx/chat-llm/outputs/en-sft-v1b-merged
ADAPTER=/home/bysx/chat-llm/outputs/en-sft-intimate-v5/final
MERGED=/home/bysx/chat-llm/outputs/en-sft-intimate-v5-merged
DEMO=/home/bysx/nayeli-demo
WORK=/home/bysx/nayeli-work

cp -f "$WORK/persona_intimate.txt" "$DEMO/persona_intimate.txt"
cp -f "$WORK/persona_daily.txt" /tmp/persona_daily.txt 2>/dev/null || true

echo "== merge intimate-v5 =="
if [[ ! -f "$MERGED/config.json" ]] || [[ "$ADAPTER/adapter_model.safetensors" -nt "$MERGED/model.safetensors" ]]; then
  "$PY" - <<PY
from pathlib import Path
import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer

base = "$BASE"
adapter = "$ADAPTER"
out = Path("$MERGED")
out.mkdir(parents=True, exist_ok=True)
print("load base", base, flush=True)
tok = AutoTokenizer.from_pretrained(base, trust_remote_code=True)
model = AutoModelForCausalLM.from_pretrained(
    base, torch_dtype=torch.bfloat16, trust_remote_code=True, device_map="cpu"
)
print("load adapter", adapter, flush=True)
model = PeftModel.from_pretrained(model, adapter)
print("merge_and_unload", flush=True)
model = model.merge_and_unload()
print("save", out, flush=True)
model.save_pretrained(out)
tok.save_pretrained(out)
print("merged ok", flush=True)
PY
else
  echo "merged already up-to-date: $MERGED"
fi

echo "== patch MODELS for intimate-v5 =="
"$PY" - <<'PY'
from pathlib import Path
p = Path('/home/bysx/nayeli-demo/app.py')
t = p.read_text(encoding='utf-8')
# ensure intimate-v5 entry near top of MODELS
needle = '("intimate-v4"'
if '("intimate-v5"' not in t:
    insert = (
        '("intimate-v5", {"label": "intimate-v5（新训 · rewrite-system）", '
        '"path": Path(os.environ.get("MODEL_INTIMATE_V5", CHAT / "outputs/en-sft-intimate-v5-merged")),\n'
        '                         "note": "v5: chat_template assistant-only + 人设变体"}),\n'
        '        ("intimate-v4"'
    )
    if needle not in t:
        raise SystemExit('intimate-v4 needle missing')
    t = t.replace(needle, insert, 1)
# INTIMATE_MODELS include v5
if '"intimate-v5"' not in t.split('INTIMATE_MODELS', 1)[-1][:200]:
    t = t.replace(
        'INTIMATE_MODELS = {"intimate-v4", "intimate-v3", "intimate-v2", "intimate-v1"}',
        'INTIMATE_MODELS = {"intimate-v5", "intimate-v4", "intimate-v3", "intimate-v2", "intimate-v1"}',
        1,
    )
p.write_text(t, encoding='utf-8')
print('app.py MODELS ok')
PY

echo "== restart demo =="
pkill -f 'nayeli-demo/app.py' 2>/dev/null || true
fuser -k 7860/tcp 2>/dev/null || true
sleep 2
cd "$DEMO"
export PORT=7860
export MODEL_V1D=/home/bysx/chat-llm/outputs/en-sft-v1d-merged
export MODEL_INTIMATE_V5=/home/bysx/chat-llm/outputs/en-sft-intimate-v5-merged
export MODEL_INTIMATE_V4=/home/bysx/chat-llm/outputs/en-sft-intimate-v4-agentloom-merged
export INTIMATE_CARD_PATH="$DEMO/persona_intimate.txt"
nohup "$PY" app.py > demo.log 2>&1 &
echo $! > demo.pid
echo pid=$(cat demo.pid)

for i in $(seq 1 30); do
  if curl -sf http://127.0.0.1:7860/api/health >/dev/null; then
    echo healthy
    break
  fi
  sleep 1
done
curl -sS http://127.0.0.1:7860/api/health; echo
"$PY" - <<'PY'
import json, urllib.request
meta=json.load(urllib.request.urlopen('http://127.0.0.1:7860/api/meta', timeout=30))
print('models:', [(m['key'], m['label']) for m in meta['models'][:6]])
for model, sess in [('v1d','open-v1d'), ('intimate-v5','open-intimate-v5')]:
    body=json.dumps({
        'model': model, 'session': sess,
        'messages':[{'role':'user','content':'hi'}],
        'temperature': 0.7, 'max_new_tokens': 32,
    }).encode()
    req=urllib.request.Request('http://127.0.0.1:7860/api/chat', data=body, headers={'Content-Type':'application/json'})
    text=''
    with urllib.request.urlopen(req, timeout=300) as r:
        for raw in r:
            line=raw.decode().strip()
            if line.startswith('data: '):
                ev=json.loads(line[6:])
                if ev.get('type')=='done':
                    text=ev.get('text','')
    print(model, '->', repr(text[:100]))
print('preload done')
PY
echo "URL: http://192.168.1.12:7860"
tail -15 "$DEMO/demo.log"

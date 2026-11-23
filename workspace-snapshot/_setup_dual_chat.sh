#!/usr/bin/env bash
set -euo pipefail
DEMO=/home/bysx/nayeli-demo
CHAT=/home/bysx/chat-llm
PY=$CHAT/.venv/bin/python

echo "=== adapters / merged ==="
ls -ld $CHAT/outputs/en-sft-v1d-merged \
  $CHAT/outputs/en-sft-intimate-v4-agentloom-merged \
  $CHAT/outputs/en-sft-intimate-v4-hf/final \
  $CHAT/outputs/en-sft-intimate-v4-agentloom/final 2>&1

# if intimate merged missing, merge agentloom adapter quickly
if [[ ! -f $CHAT/outputs/en-sft-intimate-v4-agentloom-merged/config.json ]]; then
  echo "merging intimate-v4-agentloom..."
  "$PY" - <<'PY'
from pathlib import Path
import torch
from transformers import AutoModelForCausalLM, AutoTokenizer
from peft import PeftModel
base = "/home/bysx/chat-llm/outputs/en-sft-v1b-merged"
adapter = "/home/bysx/chat-llm/outputs/en-sft-intimate-v4-agentloom/final"
out = Path("/home/bysx/chat-llm/outputs/en-sft-intimate-v4-agentloom-merged")
out.mkdir(parents=True, exist_ok=True)
tok = AutoTokenizer.from_pretrained(base, trust_remote_code=True)
model = AutoModelForCausalLM.from_pretrained(base, torch_dtype=torch.bfloat16, trust_remote_code=True)
model = PeftModel.from_pretrained(model, adapter)
model = model.merge_and_unload()
model.save_pretrained(out)
tok.save_pretrained(out)
print("merged ->", out)
PY
fi

# patch MODELS: ensure v1d + intimate-v4 present at top
python3 - <<'PY'
from pathlib import Path
p = Path("/home/bysx/nayeli-demo/app.py")
t = p.read_text(encoding="utf-8")
bak = p.with_suffix(".py.bak_dualchat")
if not bak.exists():
    bak.write_text(t, encoding="utf-8")

needle = 'MODELS = OrderedDict(\n    [\n'
insert = '''MODELS = OrderedDict(
    [
        ("v1d", {"label": "sft-v1d（日常最高 · 7.21）", "path": Path(os.environ.get("MODEL_V1D", CHAT / "outputs/en-sft-v1d-merged")),
                 "note": "判官打分精选续训；日常榜最高"}),
        ("intimate-v4", {"label": "intimate-v4（床上最好 · 7.17/P4P7 7.40）", "path": Path(os.environ.get("MODEL_INTIMATE_V4", CHAT / "outputs/en-sft-intimate-v4-agentloom-merged")),
                         "note": "intimate v4 agentloom LoRA merge；床上/P4P7 最好"}),
'''

if '("intimate-v4"' in t:
    print("intimate-v4 already in MODELS")
else:
    # remove old v1d entry later duplicate by renaming? keep both labels — duplicate key would break
    # replace MODELS start and remove the old v1d tuple
    if needle not in t:
        raise SystemExit("MODELS needle missing")
    t2 = t.replace(needle, insert, 1)
    # remove duplicate old v1d block
    import re
    t2 = re.sub(
        r'\s*\("v1d", \{"label": "sft-v1d（精选续训）".*?\},?\n',
        '\n',
        t2,
        count=1,
        flags=re.S,
    )
    p.write_text(t2, encoding="utf-8")
    print("patched MODELS with v1d + intimate-v4 first")

# verify
t = p.read_text(encoding="utf-8")
assert '("v1d"' in t and '("intimate-v4"' in t
print("ok")
PY

# stop old demo if any
if [[ -f $DEMO/demo.pid ]]; then
  old=$(cat $DEMO/demo.pid || true)
  if [[ -n "${old:-}" ]] && kill -0 "$old" 2>/dev/null; then
    kill "$old" || true
    sleep 2
  fi
fi
pkill -f 'nayeli-demo/app.py' 2>/dev/null || true
sleep 1

# free GPU from leftover eval
pkill -f 'agentloom eval' 2>/dev/null || true
sleep 1
nvidia-smi --query-gpu=memory.used --format=csv,noheader

cd "$DEMO"
export PORT=7860
export MODEL_V1D=$CHAT/outputs/en-sft-v1d-merged
export MODEL_INTIMATE_V4=$CHAT/outputs/en-sft-intimate-v4-agentloom-merged
nohup "$PY" app.py > "$DEMO/demo.log" 2>&1 &
echo $! > "$DEMO/demo.pid"
echo "demo pid=$(cat $DEMO/demo.pid)"
sleep 4
tail -30 "$DEMO/demo.log"
curl -sS http://127.0.0.1:7860/api/health || true
echo
curl -sS http://127.0.0.1:7860/api/meta | "$PY" -c 'import sys,json; d=json.load(sys.stdin); print([m["key"] for m in d["models"]])'

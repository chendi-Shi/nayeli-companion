#!/usr/bin/env bash
set -euo pipefail

# copy intimate persona next to demo for stable path
cp -f /home/bysx/nayeli-work/persona_intimate.txt /home/bysx/nayeli-demo/persona_intimate.txt

python3 - <<'PY'
from pathlib import Path
p = Path('/home/bysx/nayeli-demo/app.py')
t = p.read_text(encoding='utf-8')
bak = p.with_suffix('.py.bak_persona')
if not bak.exists():
    bak.write_text(t, encoding='utf-8')

# 1) add INTIMATE_CARD_PATH + load helpers if missing
if 'INTIMATE_CARD' not in t:
    old = '''CARD_PATH = Path(os.environ.get("CARD_PATH", DEMO / "persona_card.json"))\n'''
    new = '''CARD_PATH = Path(os.environ.get("CARD_PATH", DEMO / "persona_card.json"))
INTIMATE_CARD_PATH = Path(os.environ.get("INTIMATE_CARD_PATH", DEMO / "persona_intimate.txt"))
'''
    if old not in t:
        raise SystemExit('CARD_PATH needle missing')
    t = t.replace(old, new, 1)

    old2 = '''def load_card() -> str:
    spec = json.loads(CARD_PATH.read_text(encoding="utf-8-sig"))
    body = {k: v for k, v in spec.items() if not str(k).startswith("_")}
    return (spec.get("_instruction") or "") + "\\n" + json.dumps(body, ensure_ascii=False, sort_keys=True)


CARD = load_card()
'''
    new2 = '''def load_card() -> str:
    spec = json.loads(CARD_PATH.read_text(encoding="utf-8-sig"))
    body = {k: v for k, v in spec.items() if not str(k).startswith("_")}
    return (spec.get("_instruction") or "") + "\\n" + json.dumps(body, ensure_ascii=False, sort_keys=True)


def load_intimate_card() -> str:
    """床上人设：明确女性第一人称；优先读 txt。"""
    if INTIMATE_CARD_PATH.is_file():
        text = INTIMATE_CARD_PATH.read_text(encoding="utf-8").strip()
        # harden gender in case file is trimmed
        if "You are female" not in text and "you are female" not in text.lower():
            text = (
                "You are Nayeli, his girlfriend. You are female. "
                "Speak only as her in first person (I/my). "
                "Never speak as him. Never say my cock / I'm hard / I'm inside you.\\n\\n"
                + text
            )
        return text
    return (
        "You are Nayeli, his girlfriend, in bed with him. You are female. "
        "Write as her in English, first person (I/my). Present tense. "
        "Cock/dick/balls are HIS. Never my cock / I'm hard / I'm inside you. "
        "Short spoken lines. No AI talk."
    )


CARD = load_card()
INTIMATE_CARD = load_intimate_card()
INTIMATE_MODELS = {"intimate-v4", "intimate-v3", "intimate-v2", "intimate-v1"}
'''
    if old2 not in t:
        raise SystemExit('load_card block missing')
    t = t.replace(old2, new2, 1)

# 2) pick system card by model
old3 = 'msgs = [{"role": "system", "content": req.system or CARD}] + ['
new3 = (
    'sys_card = req.system or (INTIMATE_CARD if req.model in INTIMATE_MODELS or str(req.model).startswith("intimate") else CARD)\n'
    '                    msgs = [{"role": "system", "content": sys_card}] + ['
)
if 'sys_card = req.system' not in t:
    if old3 not in t:
        raise SystemExit('msgs system needle missing')
    t = t.replace(old3, new3, 1)

# 3) expose both cards in meta
old4 = '"card": CARD,\n'
new4 = '"card": CARD,\n        "intimate_card": INTIMATE_CARD[:500],\n        "card_for": {k: ("intimate" if k in INTIMATE_MODELS or k.startswith("intimate") else "daily") for k in MODELS},\n'
if 'intimate_card' not in t:
    t = t.replace(old4, new4, 1)

p.write_text(t, encoding='utf-8')
compile(t, str(p), 'exec')
print('app.py persona routing OK')
PY

# restart demo
fuser -k 7860/tcp 2>/dev/null || true
pkill -f 'nayeli-demo/app.py' 2>/dev/null || true
sleep 2
cd /home/bysx/nayeli-demo
export PORT=7860
export MODEL_V1D=/home/bysx/chat-llm/outputs/en-sft-v1d-merged
export MODEL_INTIMATE_V4=/home/bysx/chat-llm/outputs/en-sft-intimate-v4-agentloom-merged
export INTIMATE_CARD_PATH=/home/bysx/nayeli-demo/persona_intimate.txt
nohup /home/bysx/chat-llm/.venv/bin/python app.py > demo.log 2>&1 &
echo $! > demo.pid
for i in $(seq 1 15); do curl -sf http://127.0.0.1:7860/api/health >/dev/null && break; sleep 1; done

# smoke: intimate should answer as female
/home/bysx/chat-llm/.venv/bin/python - <<'PY'
import json, urllib.request
def chat(model, user):
    body=json.dumps({"model":model,"session":f"gender-{model}","messages":[{"role":"user","content":user}],"temperature":0.7,"max_new_tokens":48}).encode()
    req=urllib.request.Request('http://127.0.0.1:7860/api/chat', data=body, headers={'Content-Type':'application/json'})
    text=''
    with urllib.request.urlopen(req, timeout=180) as r:
        for raw in r:
            line=raw.decode().strip()
            if line.startswith('data: '):
                ev=json.loads(line[6:])
                if ev.get('type')=='done':
                    text=ev.get('text','')
    return text

for m,u in [
    ('intimate-v4', "I'm close."),
    ('intimate-v4', "Look at me."),
    ('v1d', "I'm home."),
]:
    print(m, u, '->', repr(chat(m,u)))
meta=json.load(urllib.request.urlopen('http://127.0.0.1:7860/api/meta'))
print('card_for', meta.get('card_for'))
print('intimate_card_head', (meta.get('intimate_card') or '')[:180])
PY

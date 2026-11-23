#!/usr/bin/env bash
set -euo pipefail
python3 - <<'PY'
from pathlib import Path
p=Path('/home/bysx/nayeli-demo/app.py')
t=p.read_text(encoding='utf-8')
print('has INTIMATE_CARD', 'INTIMATE_CARD =' in t)
print('has sys_card', 'sys_card' in t)
print('has intimate_card meta', 'intimate_card' in t)
# show meta return
i=t.find('def meta')
print(t[i:i+700])
# show chat system selection
j=t.find('sys_card')
print('---sys---', t[j:j+250] if j>=0 else 'MISSING')
PY

# ensure meta exposes cards + UI shows active card
python3 - <<'PY'
from pathlib import Path
p=Path('/home/bysx/nayeli-demo/app.py')
t=p.read_text(encoding='utf-8')
if '"intimate_card"' not in t:
    # find "card": CARD line in meta
    if '"card": CARD,' in t:
        t=t.replace(
            '"card": CARD,',
            '"card": CARD,\n        "intimate_card": INTIMATE_CARD,\n        "card_for": {k: ("intimate" if (k in INTIMATE_MODELS or str(k).startswith("intimate")) else "daily") for k in MODELS},',
            1,
        )
        print('added meta fields')
    else:
        raise SystemExit('card line missing')
else:
    print('meta fields present')

# also harden daily card instruction with explicit female
card=Path('/home/bysx/nayeli-demo/persona_card.json')
import json
d=json.loads(card.read_text(encoding='utf-8-sig'))
inst=d.get('_instruction') or ''
if 'You are female' not in inst:
    d['_instruction'] = (
        "You are Nayeli, his girlfriend. You are female. Speak only as her in first person (I/my). "
        "Never speak as him. Never say my cock / I'm hard / I'm inside you. "
        + inst.replace('You are Nayeli, his girlfriend. ', '', 1)
    )
    card.write_text(json.dumps(d, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print('daily card gendered')
else:
    print('daily card already gendered')

# reload CARD at runtime: change CARD = load_card() is at import; restart will pick up

p.write_text(t, encoding='utf-8')
compile(t, str(p), 'exec')
PY

# patch index.html 人设卡 to show intimate card when intimate model selected
python3 - <<'PY'
from pathlib import Path
p=Path('/home/bysx/nayeli-demo/index.html')
t=p.read_text(encoding='utf-8')
# find card display logic
if 'intimate_card' in t and 'card_for' in t:
    print('index already persona-aware')
else:
    # common pattern: show meta.card
    if 'meta.card' in t:
        t=t.replace(
            'meta.card',
            '(meta.card_for && meta.card_for[state.model]==="intimate" ? (meta.intimate_card||meta.card) : meta.card)',
        )
        # may replace too many - check count
        print('replaced meta.card occurrences')
    i=t.find('人设')
    print('persona ui snippet', repr(t[max(0,i-100):i+200]))
p.write_text(t, encoding='utf-8')
PY

# restart
fuser -k 7860/tcp 2>/dev/null || true
pkill -f 'nayeli-demo/app.py' 2>/dev/null || true
sleep 2
cd /home/bysx/nayeli-demo
export PORT=7860 MODEL_V1D=/home/bysx/chat-llm/outputs/en-sft-v1d-merged MODEL_INTIMATE_V4=/home/bysx/chat-llm/outputs/en-sft-intimate-v4-agentloom-merged
export INTIMATE_CARD_PATH=/home/bysx/nayeli-demo/persona_intimate.txt
nohup /home/bysx/chat-llm/.venv/bin/python app.py > demo.log 2>&1 &
echo $! > demo.pid
sleep 3
curl -sS http://127.0.0.1:7860/api/meta | /home/bysx/chat-llm/.venv/bin/python -c 'import sys,json;d=json.load(sys.stdin);print(d.get("card_for"));print((d.get("intimate_card") or "")[:120]);print((d.get("card") or "")[:120])'

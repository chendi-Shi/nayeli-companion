#!/usr/bin/env bash
set -euo pipefail
/home/bysx/chat-llm/.venv/bin/python - <<'PY'
import json, urllib.request

PROMPTS = [
"But look, look, I appreciate your help regardless, okay? You're so damn nice to me, I don't even really deserve it, to be completely honest.",
"Gosh, oh fuck. Fuck me, please. Fuck, fuck, fuck. Baby, please, please, please, can I come? Can I come?",
"You don't need to be... This kind of passion is totally normal, and you wanting me that desperately is totally fucking normal.",
"You're just, you're cupping your hands like that. I feel so nice to thrust into your hands here. Sorry, sorry. I know I'm leaking a little bit.",
]

def chat(model, user, temp=0.85, mx=64):
    body=json.dumps({
        "model": model,
        "session": f"collapse-{model}",
        "messages":[{"role":"user","content":user}],
        "temperature": temp,
        "max_new_tokens": mx,
    }).encode()
    req=urllib.request.Request("http://127.0.0.1:7860/api/chat", data=body, headers={"Content-Type":"application/json"})
    text=""; meta={}
    with urllib.request.urlopen(req, timeout=180) as r:
        for raw in r:
            line=raw.decode().strip()
            if line.startswith("data: "):
                ev=json.loads(line[6:])
                if ev.get("type")=="done":
                    text=ev.get("text",""); meta=ev
    return text, meta

for i,p in enumerate(PROMPTS,1):
    print("="*60)
    print("U", p[:90].replace("\n"," "), "...")
    for m in ("intimate-v4", "base", "v1d"):
        try:
            t, meta = chat(m, p)
            print(f"  [{m}] ({meta.get('words')}w/{meta.get('chars')}c) {t!r}")
        except Exception as e:
            print(f"  [{m}] ERR {e}")
PY

echo '=== train mix phases (intimate v4) ==='
python3 - <<'PY'
from collections import Counter
from pathlib import Path
import json
p=Path('/home/bysx/nayeli-work/train/data/intimate_v4.jsonl')
c=Counter(); n=0
if p.exists():
    for line in p.open():
        if not line.strip(): continue
        o=json.loads(line); n+=1
        ph=(o.get('meta') or {}).get('phase') or '?'
        c[ph]+=1
print('n', n)
print(dict(c.most_common(20)))
# how many decline-ish assistant lines
import re
dec=0; short=0
dec_re=re.compile(r'\b(not now|not tonight|please stop|stop\.|i.?m fine|skip)\b', re.I)
for line in p.open() if p.exists() else []:
    o=json.loads(line)
    msgs=o.get('messages') or []
    a=next((m['content'] for m in msgs if m.get('role')=='assistant'),'')
    if len(a.split())<=4: short+=1
    if dec_re.search(a): dec+=1
print('short<=4w', short, f'{100*short/max(n,1):.1f}%')
print('decline-ish', dec, f'{100*dec/max(n,1):.1f}%')
PY

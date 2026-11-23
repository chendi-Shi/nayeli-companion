#!/usr/bin/env bash
set -euo pipefail
# recent intimate replies
python3 - <<'PY'
import json
from pathlib import Path
from collections import deque
logs=sorted(Path('/home/bysx/nayeli-demo/logs').glob('chat-*.jsonl'))
rows=[]
for p in logs[-3:]:
    for line in p.read_text(encoding='utf-8').splitlines():
        if not line.strip(): continue
        try: r=json.loads(line)
        except: continue
        rows.append(r)
# last 30
for r in rows[-40:]:
    if r.get('model')=='intimate-v4' or 'want' in str(r.get('user','')).lower() or 'not now' in str(r.get('reply','')).lower():
        print(f"{r.get('ts')} model={r.get('model')} words={r.get('words')} chars={r.get('chars')} ttft={r.get('ttft_ms')}")
        print('  U:', repr(r.get('user')))
        print('  R:', repr(r.get('reply')))
        print('  flags:', r.get('flags'))
print('--- last 8 any ---')
for r in rows[-8:]:
    print(r.get('ts'), r.get('model'), repr(r.get('user'))[:40], '->', repr(r.get('reply'))[:60])
PY

# reproduce
/home/bysx/chat-llm/.venv/bin/python - <<'PY'
import json, urllib.request
def chat(msgs, model='intimate-v4', temp=0.85, mx=64):
    body=json.dumps({"model":model,"session":"dbg-notnow","messages":msgs,"temperature":temp,"max_new_tokens":mx}).encode()
    req=urllib.request.Request('http://127.0.0.1:7860/api/chat', data=body, headers={'Content-Type':'application/json'})
    text=''; meta={}
    with urllib.request.urlopen(req, timeout=180) as r:
        for raw in r:
            line=raw.decode().strip()
            if line.startswith('data: '):
                ev=json.loads(line[6:])
                if ev.get('type')=='done':
                    text=ev.get('text',''); meta=ev
    return text, meta

for prompt in ["do u want me?", "Do you want me?", "I want you."]:
    t,m=chat([{"role":"user","content":prompt}])
    print('SINGLE', prompt, '->', repr(t), 'words', m.get('words'), 'ttft', m.get('ttft_ms'))

# multi-turn: user asks then if somehow Not now in history
t,m=chat([
    {"role":"user","content":"do u want me?"},
    {"role":"assistant","content":"Not now."},
    {"role":"user","content":"why?"},
])
print('AFTER Not now', '->', repr(t))
PY

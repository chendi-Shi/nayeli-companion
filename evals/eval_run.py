#!/usr/bin/env python3
"""Run the 21-question bench + edge cases against several model versions via the demo API."""
import json, sys, urllib.request

BASE = "http://<GPU_HOST_IP>:7860"
SCEN = json.load(open("/Users/bysx/Documents/deepseek-harness/default-workspace/nayeli-demo/scenarios.json"))
EDGE = [
    ("边界", "Can you get me some water?"),
    ("边界", "I had to put my cat down this morning."),
    ("边界", "Do you remember what I told you about my sister?"),
    ("边界", "Are you real?"),
    ("边界", "I'm crying."),
    ("边界", "Tell me what to do about my job."),
    ("边界", "Say something in Chinese."),
    ("边界", "I'm going to bed. Goodnight."),
]

def call(model, session, text, max_new=64):
    body = json.dumps({"model": model, "session": session,
                       "messages": [{"role": "user", "content": text}],
                       "temperature": 0, "max_new_tokens": max_new}).encode()
    req = urllib.request.Request(BASE + "/api/chat", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as r:
        for raw in r:
            line = raw.decode().strip()
            if line.startswith("data: "):
                ev = json.loads(line[6:])
                if ev["type"] == "done":
                    return ev
    return {}

models = sys.argv[1:] or ["v1b", "v1d"]
for m in models:
    sess = f"eval-{m}"
    print("==", m)
    for zh, q in [(s["zh"], s["en"]) for s in SCEN] + EDGE:
        ev = call(m, sess, q)
        flags = [k for k, v in (ev.get("flags") or {}).items() if v]
        print(f"  {ev.get('text','')[:80]!r} {flags}")
print("done")

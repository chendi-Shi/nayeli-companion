#!/usr/bin/env python3
"""Board patch (logging only, no behaviour change): record a per-line
fingerprint of the volatile part of the system prompt and the history length
in each local-LLM turn record, so prefill spikes can be attributed.

Files: sofia_rag.py (build_prompt stores the signature) and chat.py
(_lat_perf copies it into the latency record for local-LLM turns only).
All anchors are checked before anything is written."""
import sys

BASE = sys.argv[1] if len(sys.argv) > 1 else "/home/orangepi/chat"
SR = BASE + "/sofia_rag.py"
CH = BASE + "/chat.py"

HELPER = '''def _prompt_sig(system):
    """Per-line fingerprint of the system block after the static persona
    (starts at the [NOW] line). Latency attribution only."""
    import hashlib as _hl
    out, started = [], False
    for ln in system.split("\\n"):
        if not started:
            if ln.startswith("[NOW]"):
                started = True
            else:
                continue
        if ln.strip():
            h = _hl.md5(ln.encode("utf-8")).hexdigest()[:6]
            out.append(f"{ln[:20]}|{h}")
    return out


'''

sr = open(SR, encoding="utf-8").read()
ch = open(CH, encoding="utf-8").read()

checks = [
    (sr, "def _load_persona():\n", 1, "sofia_rag helper anchor"),
    (sr, '        p = f"<|im_start|>system\\n{system}<|im_end|>\\n"\n', 1,
     "sofia_rag build anchor"),
    (ch, '        out["phase"] = str(getattr(sd, "current_phase", "") or "")\n', 1,
     "chat _lat_perf anchor"),
]
for text, anchor, want, name in checks:
    n = text.count(anchor)
    if n != want:
        sys.exit(f"{name}: matched {n} times, expected {want}; nothing written")

sr = sr.replace("def _load_persona():\n", HELPER + "def _load_persona():\n", 1)
sr = sr.replace(
    '        p = f"<|im_start|>system\\n{system}<|im_end|>\\n"\n',
    "        self.prompt_sig = _prompt_sig(system)\n"
    '        p = f"<|im_start|>system\\n{system}<|im_end|>\\n"\n', 1)

ch = ch.replace(
    '        out["phase"] = str(getattr(sd, "current_phase", "") or "")\n',
    '        out["phase"] = str(getattr(sd, "current_phase", "") or "")\n'
    '        if getattr(gen, "source", "") == "\u672c\u5730":\n'
    '            out["sys_sig"] = list(getattr(sd, "prompt_sig", None) or [])\n'
    '            out["hist_n"] = len(getattr(sd, "history", None) or [])\n', 1)

open(SR, "w", encoding="utf-8").write(sr)
open(CH, "w", encoding="utf-8").write(ch)
print("PATCHED", SR, CH)

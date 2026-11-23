#!/usr/bin/env python3
"""Set ENDPOINT_TAIL_KEEP 0.3 -> 0.2 so speculative partials are reusable again.

Run ON THE BOARD:  python3 _patch_tail_keep.py
At ENDPOINT_SILENCE 0.25: endpoint final trims int((0.25-0.2)*10)=0 frames
(unchanged), soft_reusable becomes True (0.2 >= 0.2). Anchor must match once.
Backup: chat.py.bak-before-tailkeep
"""
import os
import py_compile
import shutil
import sys

CHAT = os.path.expanduser("~/chat/chat.py")
src = open(CHAT, encoding="utf-8").read()
old = "ENDPOINT_TAIL_KEEP = 0.3\n"
if "ENDPOINT_TAIL_KEEP = 0.2\n" in src:
    print("already patched")
    sys.exit(0)
if src.count(old) != 1:
    sys.exit(f"ABORT: anchor matched {src.count(old)} times")
new = src.replace(old, "ENDPOINT_TAIL_KEEP = 0.2  # was 0.3; 0.2 keeps finals untrimmed at ENDPOINT_SILENCE 0.25\n")
bak = CHAT + ".bak-before-tailkeep"
if not os.path.exists(bak):
    shutil.copy2(CHAT, bak)
tmp = CHAT + ".tailkeep.tmp.py"
open(tmp, "w", encoding="utf-8").write(new)
py_compile.compile(tmp, doraise=True, cfile="/tmp/_chat_tailkeep_check.pyc")
os.replace(tmp, CHAT)
print("patched OK: ENDPOINT_TAIL_KEEP = 0.2")

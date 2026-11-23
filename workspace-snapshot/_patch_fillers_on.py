#!/usr/bin/env python3
"""Turn on instant acks and add filler takes (emm / ok / that's fine).

Run ON THE BOARD:  python3 _patch_fillers_on.py

  chat.py          ACK_BANK["soft"]: + "Emm...", "Okay...", "That's fine."
                   (rendered once with the current TTS and cached in ack_cache/)
  config/board.local.toml   SOFIA_ACK = false -> true
                   SOFIA_ACK_SKIP (board.toml, 0.2) unchanged: 20% of turns
                   still go straight to the answer.

Anchors must match exactly once or nothing is written. Idempotent.
Backups: chat.py.bak-before-ack, config/board.local.toml.bak-before-ack
"""
import os
import py_compile
import shutil
import sys

BASE = os.path.expanduser("~/chat")
CHAT = os.path.join(BASE, "chat.py")
LOCAL = os.path.join(BASE, "config", "board.local.toml")

src = open(CHAT, encoding="utf-8").read()
loc = open(LOCAL, encoding="utf-8").read()
if '("Emm...", 1.0)' in src and "SOFIA_ACK = true" in loc:
    print("already patched")
    sys.exit(0)

old_soft = '                 ("Mmm...", 0.9)],\n}'
new_soft = ('                 ("Mmm...", 0.9), ("Emm...", 1.0), ("Okay...", 1.0),\n'
            '                 ("That\'s fine.", 1.0)],\n}')
if src.count(old_soft) != 1:
    print(f"ABORT chat.py: soft-pool anchor matched {src.count(old_soft)} times")
    sys.exit(1)
new_src = src.replace(old_soft, new_soft)

old_ack = "SOFIA_ACK = false"
if loc.count(old_ack) != 1:
    print(f"ABORT board.local.toml: anchor matched {loc.count(old_ack)} times")
    sys.exit(1)
new_loc = loc.replace(old_ack, "SOFIA_ACK = true")

for path in (CHAT, LOCAL):
    bak = path + ".bak-before-ack"
    if not os.path.exists(bak):
        shutil.copy2(path, bak)

tmp = CHAT + ".ack.tmp.py"
open(tmp, "w", encoding="utf-8").write(new_src)
py_compile.compile(tmp, doraise=True, cfile="/tmp/_chat_ack_check.pyc")
os.replace(tmp, CHAT)
open(LOCAL + ".tmp", "w", encoding="utf-8").write(new_loc)
os.replace(LOCAL + ".tmp", LOCAL)
print("patched OK: fillers added to soft pool; SOFIA_ACK=true")

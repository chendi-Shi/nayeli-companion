#!/usr/bin/env python3
"""One filler sound per take (no stacked "emm... okay... that's fine").

Run ON THE BOARD:  python3 _patch_ack_single.py
Replaces the ACK_BANK literal only. Cache keys include the text, so only the
new takes are rendered at the next start. Backup: chat.py.bak-before-single
"""
import os
import py_compile
import shutil
import sys

CHAT = os.path.expanduser("~/chat/chat.py")
src = open(CHAT, encoding="utf-8").read()
if '("Emm, let me think.", 1.0)' in src:
    print("already patched")
    sys.exit(0)

start = src.index("ACK_BANK = {\n")
end = src.index("\n}\n", start) + len("\n}\n")
new_bank = '''ACK_BANK = {
    "question": [("Mm, let me think.", 1.0),
                 ("Hmm, let me see.", 1.0),
                 ("Oh, let me see.", 1.0)],
    "stop":     [("Okay.", 0.95), ("Mmm.", 1.0), ("Alright.", 1.0)],
    "keen":     [("Mm, yeah.", 1.0),
                 ("Oh, nice.", 1.0),
                 ("Mm, I like that.", 1.0)],
    "soft":     [("Emm, let me think.", 1.0),
                 ("Ok, let me see.", 1.0),
                 ("Hmm... let me think.", 1.0)],
}
'''
new = src[:start] + new_bank + src[end:]

bak = CHAT + ".bak-before-single"
if not os.path.exists(bak):
    shutil.copy2(CHAT, bak)
tmp = CHAT + ".single.tmp.py"
open(tmp, "w", encoding="utf-8").write(new)
py_compile.compile(tmp, doraise=True, cfile="/tmp/_chat_single_check.pyc")
os.replace(tmp, CHAT)
print("patched OK: one filler sound per take")

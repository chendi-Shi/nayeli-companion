#!/usr/bin/env python3
"""Drop the repeated "let me think / let me see" fillers; one filler sound each.

Run ON THE BOARD:  python3 _patch_ack_no_letme.py
Replaces the ACK_BANK literal only. Cache keys include the text, so only the
changed takes render at the next start. Backup: chat.py.bak-before-no-letme
"""
import os
import py_compile
import shutil
import sys

CHAT = os.path.expanduser("~/chat/chat.py")
src = open(CHAT, encoding="utf-8").read()
if '("Emm, okay.", 1.0)' in src:
    print("already patched")
    sys.exit(0)

start = src.index("ACK_BANK = {\n")
end = src.index("\n}\n", start) + len("\n}\n")
new_bank = '''ACK_BANK = {
    "question": [("Mm, right.", 1.0),
                 ("Hmm, okay.", 1.0),
                 ("Oh, interesting.", 1.0)],
    "stop":     [("Okay.", 0.95), ("Mmm.", 1.0), ("Alright.", 1.0)],
    "keen":     [("Mm, yeah.", 1.0),
                 ("Oh, nice.", 1.0),
                 ("Mm, I like that.", 1.0)],
    "soft":     [("Emm, okay.", 1.0),
                 ("Ok, sure.", 1.0),
                 ("Hmm, got it.", 1.0)],
}
'''
new = src[:start] + new_bank + src[end:]

bak = CHAT + ".bak-before-no-letme"
if not os.path.exists(bak):
    shutil.copy2(CHAT, bak)
tmp = CHAT + ".no_letme.tmp.py"
open(tmp, "w", encoding="utf-8").write(new)
py_compile.compile(tmp, doraise=True, cfile="/tmp/_chat_no_letme_check.pyc")
os.replace(tmp, CHAT)
print("patched OK: fillers without let-me phrasing")

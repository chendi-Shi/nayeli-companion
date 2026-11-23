#!/usr/bin/env python3
"""Forensics: dump filler takes and the first reply window for pitch analysis.

Run ON THE BOARD:  python3 _patch_reply_head_dump.py
Gated by SOFIA_REPLY_HEAD_DUMP (default off, no behaviour change). When on,
writes logs/reply_head/<ms>_ack.s16le (filler as played) and
<ms>_reply.s16le (first TTS window of each sentence), both S16 mono at
PLAY_SAMPLE_RATE. Keeps the newest 200 files. Anchors must match exactly once.
Backup: chat.py.bak-before-reply-dump
"""
import os
import py_compile
import shutil
import sys

CHAT = os.path.expanduser("~/chat/chat.py")
src = open(CHAT, encoding="utf-8").read()
if "def _dump_pcm(" in src:
    print("already patched")
    sys.exit(0)


def once(text, old):
    n = text.count(old)
    if n != 1:
        raise SystemExit(f"ABORT: anchor matched {n} times: {old[:70]!r}")
    return text


new = src

helper = '''REPLY_HEAD_DUMP = bool(config.get("SOFIA_REPLY_HEAD_DUMP", False))


def _dump_pcm(kind, pcm):
    """Forensics (SOFIA_REPLY_HEAD_DUMP): keep the played filler and the first
    reply window (PLAY_SAMPLE_RATE, S16 mono) for pitch/level analysis."""
    try:
        d = os.path.join(BASE, "logs", "reply_head")
        os.makedirs(d, exist_ok=True)
        ms = int(time.time() * 1000)
        with open(os.path.join(d, f"{ms}_{kind}.s16le"), "wb") as f:
            f.write(pcm)
        for old in sorted(os.listdir(d))[:-200]:
            os.remove(os.path.join(d, old))
    except Exception as e:
        log.err(f"[reply_head dump: {e}]")


'''
anchor = 'def _pick_ack(pool, emo="calm_neutral"):\n'
new = once(new, anchor).replace(anchor, helper + anchor)

# filler as played
a = '    log.dbg(f"[ack] {say}")\n'
new = once(new, a).replace(a, "    if REPLY_HEAD_DUMP:\n        _dump_pcm(\"ack\", pcm)\n" + a)

# first reply window of each sentence
a = ("                out = upsampler.push(pcm)\n"
     "                out_bytes += len(out)\n")
new = once(new, a).replace(a, a + (
    "                if REPLY_HEAD_DUMP and out_bytes == len(out):\n"
    "                    _dump_pcm(\"reply\", out)\n"))

bak = CHAT + ".bak-before-reply-dump"
if not os.path.exists(bak):
    shutil.copy2(CHAT, bak)
tmp = CHAT + ".reply_dump.tmp.py"
open(tmp, "w", encoding="utf-8").write(new)
py_compile.compile(tmp, doraise=True, cfile="/tmp/_chat_reply_dump_check.pyc")
os.replace(tmp, CHAT)
print("patched OK: reply-head dump available (off until SOFIA_REPLY_HEAD_DUMP=true)")

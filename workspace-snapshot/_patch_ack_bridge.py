#!/usr/bin/env python3
"""Make the filler->reply hand-off continuous.

Run ON THE BOARD:  python3 _patch_ack_bridge.py

Measured on the board (since 10:44): filler median 1.25 s long, starts
~1.05 s after the user stops, the real reply starts ~2.7 s after the user
stops -> median ~0.6 s silence after the filler (range 0.3-1.3 s) and an
abrupt onset.

Changes:
  ACK_BANK    longer takes (~1.5-2.5 s) that cover the wait; short "Okay."
              kept only for the stop pool.
  fade        every filler gets a 150 ms fade-out at its tail so it does not
              end on a hard cut.
  cache key   includes a version tag so the new takes are rendered.

Anchors must match exactly once or nothing is written. Idempotent.
Backup: chat.py.bak-before-bridge
"""
import os
import py_compile
import shutil
import sys

CHAT = os.path.expanduser("~/chat/chat.py")
src = open(CHAT, encoding="utf-8").read()
if "def _fade_out(" in src:
    print("already patched")
    sys.exit(0)

# 1) replace the whole ACK_BANK literal
start = src.index("ACK_BANK = {\n")
end = src.index("\n}\n", start) + len("\n}\n")
new_bank = '''ACK_BANK = {
    "question": [("Mm, let me think about that...", 1.0),
                 ("Hmm, what do you mean exactly...", 1.0),
                 ("Mm... good question, give me a sec...", 1.0),
                 ("Oh, let me see...", 1.0)],
    "stop":     [("Okay.", 0.95), ("Mmm, okay.", 1.0), ("Alright, baby.", 1.0)],
    "keen":     [("Mm, yeah, let me think...", 1.0),
                 ("Oh, I like that... give me a sec...", 1.0),
                 ("Mm, greedy... hold on...", 1.0)],
    "soft":     [("Emm... okay, that's fine...", 1.0),
                 ("Ok, ok, let me think...", 1.0),
                 ("Hmm, let me see...", 1.0),
                 ("Mmm, hey... hold on...", 1.0),
                 ("Mm, I'm listening... go on...", 1.0)],
}
'''
src = src[:start] + new_bank + src[end:]

edits = [
    ("fade_helper",
     "# Voice per ack pool:",
     "def _fade_out(pcm, rate, sec=0.15):\n"
     "    \"\"\"Linear fade-out over the last `sec` seconds of S16 mono PCM.\"\"\"\n"
     "    x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)\n"
     "    n = min(len(x), int(rate * sec))\n"
     "    if n > 0:\n"
     "        x[-n:] *= np.linspace(1.0, 0.0, n, dtype=np.float32)\n"
     "    return x.astype(np.int16).tobytes()\n\n\n"
     "# Voice per ack pool:"),
    ("cache_key",
     "f\"{TTS_ENGINE}|{PLAY_SAMPLE_RATE}|{say}|{KOKORO_SPEED}|{ACK_VOICE.get(pool)}\"",
     "f\"{TTS_ENGINE}|{PLAY_SAMPLE_RATE}|{say}|{KOKORO_SPEED}|{ACK_VOICE.get(pool)}|fo150\""),
    ("render_fade",
     "                    pcm = up.push(_render(say, KOKORO_SPEED, ACK_VOICE.get(pool))) + up.flush()\n",
     "                    pcm = _fade_out(up.push(_render(say, KOKORO_SPEED, ACK_VOICE.get(pool)))\n"
     "                                    + up.flush(), PLAY_SAMPLE_RATE, 0.15)\n"),
]
new = src
for name, old, repl in edits:
    n = new.count(old)
    if n != 1:
        print(f"ABORT: anchor '{name}' matched {n} times; nothing written")
        sys.exit(1)
    new = new.replace(old, repl)

bak = CHAT + ".bak-before-bridge"
if not os.path.exists(bak):
    shutil.copy2(CHAT, bak)
tmp = CHAT + ".bridge.tmp.py"
open(tmp, "w", encoding="utf-8").write(new)
py_compile.compile(tmp, doraise=True, cfile="/tmp/_chat_bridge_check.pyc")
os.replace(tmp, CHAT)
print("patched OK: longer fillers, 150 ms tail fade, cache re-keyed")

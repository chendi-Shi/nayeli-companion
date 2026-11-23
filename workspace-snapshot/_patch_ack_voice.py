#!/usr/bin/env python3
"""Make filler takes sound like the reply voice.

Run ON THE BOARD:  python3 _patch_ack_voice.py

Before: every filler was rendered with the neutral voicepack
(af_lauma_emo_v1_calm_neutral) at a random speed 0.9-1.15, while replies use
the emotion voicepack of their sentence (curious_questioning and
happy_excited dominate) at KOKORO_SPEED.

After:
  ACK_VOICE per pool picks the emotion pack replies use most for that pool;
  every take is rendered at KOKORO_SPEED; the cache key includes the voice.
Anchors must match exactly once or nothing is written. Idempotent.
Backup: chat.py.bak-before-ackvoice
"""
import os
import py_compile
import shutil
import sys

CHAT = os.path.expanduser("~/chat/chat.py")
src = open(CHAT, encoding="utf-8").read()
if "ACK_VOICE = {" in src:
    print("already patched")
    sys.exit(0)

edits = [
    ("ack_voice_table",
     "ACK_BANK = {\n",
     "# Voice per ack pool: the emotion packs replies use most for that kind of\n"
     "# turn (reply tags observed: curious_questioning, happy_excited).\n"
     "ACK_VOICE = {\"question\": \"curious_questioning\",\n"
     "             \"keen\": \"happy_excited\",\n"
     "             \"soft\": \"curious_questioning\",\n"
     "             \"stop\": \"calm_neutral\"}\n"
     "ACK_BANK = {\n"),
    ("render_signature",
     "        def _render(text, speed):\n"
     "            try:\n"
     "                return tts.say(text, speed=speed)  # kokoro: per-take tempo\n",
     "        def _render(text, speed, voice=None):\n"
     "            try:\n"
     "                return tts.say(text, speed=speed, voice=voice)  # same voicepack as replies\n"),
    ("cache_key",
     "                    f\"{TTS_ENGINE}|{PLAY_SAMPLE_RATE}|{say}|{speed}\"\n",
     "                    f\"{TTS_ENGINE}|{PLAY_SAMPLE_RATE}|{say}|{KOKORO_SPEED}|{ACK_VOICE.get(pool)}\"\n"),
    ("render_call",
     "                    pcm = up.push(_render(say, speed)) + up.flush()\n",
     "                    pcm = up.push(_render(say, KOKORO_SPEED, ACK_VOICE.get(pool))) + up.flush()\n"),
]
new = src
for name, old, repl in edits:
    n = new.count(old)
    if n != 1:
        print(f"ABORT: anchor '{name}' matched {n} times; nothing written")
        sys.exit(1)
    new = new.replace(old, repl)

bak = CHAT + ".bak-before-ackvoice"
if not os.path.exists(bak):
    shutil.copy2(CHAT, bak)
tmp = CHAT + ".ackvoice.tmp.py"
open(tmp, "w", encoding="utf-8").write(new)
py_compile.compile(tmp, doraise=True, cfile="/tmp/_chat_ackvoice_check.pyc")
os.replace(tmp, CHAT)
print("patched OK: filler takes use reply voicepacks at KOKORO_SPEED")

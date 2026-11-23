#!/usr/bin/env python3
"""Shorten end-of-utterance timing on the board (VAD + endpoint).

Run ON THE BOARD:  python3 _patch_vad_shorten.py

Changes (all reversible from the .bak-before-vad files):
  chat.py   load_vad():    sherpa min_silence_duration 0.5 -> 0.25 (the model's
                           default was not set in code; measured 0.64 s -> 0.38 s
                           hangover on a test clip)
  chat.py   SOFT_ENDPOINT: 0.3 -> 0.2 (must stay below the endpoint silence so
                           the speculative LLM start still fires before the cut)
  board.toml SOFIA_ENDPOINT_SILENCE: 0.4 -> 0.25
ENDPOINT_TAIL_KEEP stays 0.3: the kept trailing silence is min(tail, silence),
so word-final stops are still covered.

Each anchor must match exactly once or nothing is written. Idempotent.
"""
import os
import py_compile
import re
import shutil
import sys

BASE = os.path.expanduser("~/chat")
CHAT = os.path.join(BASE, "chat.py")
TOML = os.path.join(BASE, "config", "board.toml")

src = open(CHAT, encoding="utf-8").read()
toml = open(TOML, encoding="utf-8").read()

if "min_silence_duration=0.25" in src and "SOFIA_ENDPOINT_SILENCE = 0.25" in toml:
    print("already patched")
    sys.exit(0)

chat_edits = [
    ("load_vad",
     "        silero_vad=sherpa_onnx.SileroVadModelConfig(model=VAD_MODEL),\n",
     "        silero_vad=sherpa_onnx.SileroVadModelConfig(model=VAD_MODEL,\n"
     "                                                    min_silence_duration=0.25),\n"),
    ("soft_endpoint",
     "SOFT_ENDPOINT = 0.3\n",
     "SOFT_ENDPOINT = 0.2\n"),
]
new_chat = src
for name, old, repl in chat_edits:
    n = new_chat.count(old)
    if n != 1:
        print(f"ABORT chat.py: anchor '{name}' matched {n} times; nothing written")
        sys.exit(1)
    new_chat = new_chat.replace(old, repl)

m = re.findall(r"^SOFIA_ENDPOINT_SILENCE = 0\.4$", toml, flags=re.M)
if len(m) != 1:
    print(f"ABORT board.toml: SOFIA_ENDPOINT_SILENCE = 0.4 matched {len(m)} times")
    sys.exit(1)
new_toml = re.sub(r"^SOFIA_ENDPOINT_SILENCE = 0\.4$", "SOFIA_ENDPOINT_SILENCE = 0.25",
                  toml, flags=re.M)

for path, data, tag in ((CHAT, new_chat, "vad"), (TOML, new_toml, "vad")):
    bak = path + ".bak-before-" + tag
    if not os.path.exists(bak):
        shutil.copy2(path, bak)

tmp = CHAT + ".vad.tmp.py"
open(tmp, "w", encoding="utf-8").write(new_chat)
py_compile.compile(tmp, doraise=True, cfile="/tmp/_chat_vad_check.pyc")
os.replace(tmp, CHAT)
open(TOML + ".tmp", "w", encoding="utf-8").write(new_toml)
os.replace(TOML + ".tmp", TOML)
print("patched OK: chat.py + board.toml (backups: *.bak-before-vad)")

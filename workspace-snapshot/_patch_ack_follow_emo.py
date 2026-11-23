#!/usr/bin/env python3
"""Fillers follow the reply's emotion voicepack.

Run ON THE BOARD:  python3 _patch_ack_follow_emo.py

Before: filler voicepack was fixed per pool (curious / happy / calm), while the
reply picks its bucket per sentence (LLM [emo:x] tag, else state_emo()).

After:
  * once per turn, _turn_emo() = sofia_rag.state_emo() (the same fallback the
    reply uses), so the filler and the reply's opening share one bucket;
  * ReplyGen starts with that bucket, so an untagged first sentence keeps it
    (a [emo:x] tag from the LLM still switches as before);
  * every take is rendered once per EMO_BUCKETS voicepack and cached under
    (pool, emo); _pick_ack picks from the turn's bucket.

Cache: the old ack_cache/ entries are keyed without emo and are removed.
First start after this patch renders 15 takes x 8 buckets (~4-5 min once).
Anchors must match exactly once or nothing is written. Backup: chat.py.bak-before-follow
"""
import os
import py_compile
import shutil
import sys

CHAT = os.path.expanduser("~/chat/chat.py")
src = open(CHAT, encoding="utf-8").read()
if "def _turn_emo(" in src:
    print("already patched")
    sys.exit(0)


def once(text, old):
    n = text.count(old)
    if n != 1:
        raise SystemExit(f"ABORT: anchor matched {n} times: {old[:60]!r}")
    return text


new = src

# 1) ReplyGen takes the turn bucket as its starting emotion
for old, repl in [
    ("    def __init__(self, llm, text, scene_dec=None):\n",
     "    def __init__(self, llm, text, scene_dec=None, emo=\"\"):\n"),
    ("        self.emo = \"\"           # reply's current emotion bucket (hysteresis)\n",
     "        # starts at the filler's bucket; a [emo:x] tag can still switch it\n"
     "        self.emo = emo or \"\"    # reply's current emotion bucket (hysteresis)\n"),
]:
    new = once(new, old).replace(old, repl)

# 2) _pick_ack keyed by (pool, emo)
start = new.index("def _pick_ack(pool):\n")
end = new.index("    return items[i]\n", start) + len("    return items[i]\n")
new = new[:start] + '''def _pick_ack(pool, emo="calm_neutral"):
    key = (pool, emo)
    items = (ACK_PCM.get(key) or ACK_PCM.get(("soft", emo))
             or ACK_PCM.get(("soft", "calm_neutral")) or [])
    if not items:
        return "", b""
    last = ACK_LAST.get(key, -1)
    i = random.randrange(len(items))
    if len(items) > 1 and i == last:
        i = (i + 1) % len(items)
    ACK_LAST[key] = i
    return items[i]
''' + new[end:]

# 3) play_ack gets the turn bucket; _turn_emo() defined next to it
for old, repl in [
    ('def play_ack(text="", intent=""):\n',
     'def _turn_emo():\n'
     '    """Emotion bucket the reply opens with when no [emo] tag comes: the same\n'
     '    state_emo() ReplyGen falls back to, read once per turn so the filler and\n'
     '    the first sentence share a voicepack."""\n'
     '    try:\n'
     '        return sofia_rag.state_emo(sofia_rag.sofia) or "calm_neutral"\n'
     '    except Exception:\n'
     '        return "calm_neutral"\n\n\n'
     'def play_ack(text="", intent="", emo="calm_neutral"):\n'),
    ("    say, pcm = _pick_ack(_ack_pool(text, intent))\n",
     "    say, pcm = _pick_ack(_ack_pool(text, intent), emo)\n"),
    ("                play_ack(text, cls[0])  # instant ack while the reply generates\n"
     "                gen = ReplyGen(llm, text, scene_dec=scene_dec)\n",
     "                turn_emo = _turn_emo()\n"
     "                play_ack(text, cls[0], turn_emo)  # instant ack while the reply generates\n"
     "                gen = ReplyGen(llm, text, scene_dec=scene_dec, emo=turn_emo)\n"),
]:
    new = once(new, old).replace(old, repl)

# 4) render every take once per emo bucket, cached under (pool, emo)
start_anchor = "        for pool, takes in ACK_BANK.items():\n            for say, speed in takes:\n"
end_anchor = "                    ACK_PCM.setdefault(pool, []).append((say, pcm))\n"
once(new, start_anchor)
once(new, end_anchor)
s = new.index(start_anchor)
e = new.index(end_anchor, s) + len(end_anchor)
new = new[:s] + '''        for pool, takes in ACK_BANK.items():
            for say, speed in takes:
                for emo in sofia_rag.EMO_BUCKETS:
                    key = hashlib.sha1(
                        f"{TTS_ENGINE}|{PLAY_SAMPLE_RATE}|{say}|{KOKORO_SPEED}|{emo}|fo150"
                        f"|{'fir16' if PLAY_SAMPLE_RATE == 16000 else 'sinc32' if PLAY_SAMPLE_RATE == 32000 else 'direct'}"
                        .encode()).hexdigest()[:16]
                    path = os.path.join(cache_dir, f"{key}.s16le")
                    pcm = b""
                    if os.path.exists(path):
                        with open(path, "rb") as f:
                            pcm = f.read()
                    else:
                        up = Upsampler(src_rate)
                        pcm = _fade_out(up.push(_render(say, KOKORO_SPEED, emo))
                                        + up.flush(), PLAY_SAMPLE_RATE, 0.15)
                        if pcm:
                            os.makedirs(cache_dir, exist_ok=True)
                            with open(path, "wb") as f:
                                f.write(pcm)
                            n_rendered += 1
                    if pcm:
                        ACK_PCM.setdefault((pool, emo), []).append((say, pcm))
''' + new[e:]

bak = CHAT + ".bak-before-follow"
if not os.path.exists(bak):
    shutil.copy2(CHAT, bak)
tmp = CHAT + ".follow.tmp.py"
open(tmp, "w", encoding="utf-8").write(new)
py_compile.compile(tmp, doraise=True, cfile="/tmp/_chat_follow_check.pyc")
os.replace(tmp, CHAT)
print("patched OK: fillers follow the reply's emotion bucket")

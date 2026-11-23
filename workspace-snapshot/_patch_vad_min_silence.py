"""Make silero's min_silence_duration configurable (SOFIA_VAD_MIN_SILENCE).

Why: load_vad hard-coded 0.25 s. sherpa's silero keeps is_speech True for that
long after speech stops, and chat.py then counts ENDPOINT_SILENCE of
non-speech windows on top, so the trailing silence was paid twice.
Measured with _vad_probe.py: 0.25 -> 0.05 ends ~190 ms sooner.

Default stays 0.25 (no behaviour change unless the config key is set).
Run on the board from ~/chat; backs up chat.py first.
"""
import shutil

P = "chat.py"
shutil.copy(P, P + ".bak-before-vadminsil")
s = open(P, encoding="utf-8").read()

A1 = 'ENDPOINT_SILENCE = config.get(\n    "SOFIA_ENDPOINT_SILENCE", 0.5)  # trailing silence ending an utterance\n'
N1 = A1 + (
    "# silero's own hold time: is_speech stays True this long after speech\n"
    "# stops. It stacks with ENDPOINT_SILENCE (counted on top), so keep it small.\n"
    'VAD_MIN_SILENCE = float(config.get("SOFIA_VAD_MIN_SILENCE", 0.25))\n'
)
assert s.count(A1) == 1, "anchor 1"
s = s.replace(A1, N1)

A2 = "min_silence_duration=0.25),"
assert s.count(A2) == 1, "anchor 2"
s = s.replace(A2, "min_silence_duration=VAD_MIN_SILENCE),")

open(P, "w", encoding="utf-8").write(s)
print("patched OK")

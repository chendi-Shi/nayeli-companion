"""Wire turn_end.EndpointState into the endpoint decision and log it.

EOT adjusts the trailing-silence budget from the ASR partial already in
flight: a clearly finished utterance endpoints sooner, an unfinished one
waits longer. Off by default (SOFIA_EOT), so with the flag unset the budget
stays at ENDPOINT_SILENCE and behaviour is unchanged.

Logging (always, flag or not), per turn record:
  eot_budget_s   silence budget actually used for that utterance
  eot_wait_ms    energy-end -> endpoint fired (the wait this change moves)

Run on the board from ~/chat. Backs up chat.py first.
"""
import shutil

P = "chat.py"
shutil.copy(P, P + ".bak-before-eot")
s = open(P, encoding="utf-8").read()

# 1. config + shared state, next to the endpoint constants
A1 = 'ENDPOINT_TAIL_KEEP = 0.2  # was 0.3; 0.2 keeps finals untrimmed at ENDPOINT_SILENCE 0.25\n'
N1 = A1 + (
    "\n# Semantic end-of-turn (turn_end.py): the trailing-silence budget for\n"
    "# the utterance in progress. Reads the ASR partial the pipeline already\n"
    "# decoded. SOFIA_EOT off -> budget stays at ENDPOINT_SILENCE.\n"
    "import turn_end as _turn_end\n"
    'EOT_ENABLED = bool(config.get("SOFIA_EOT", False))\n'
    'EOT_MIN = float(config.get("SOFIA_EOT_MIN", 0.15))\n'
    'EOT_MAX = float(config.get("SOFIA_EOT_MAX", 1.2))\n'
    "eot_state = _turn_end.EndpointState(base=ENDPOINT_SILENCE, min_s=EOT_MIN,\n"
    "                                    max_s=EOT_MAX, enabled=EOT_ENABLED)\n"
)
assert s.count(A1) == 1, "anchor 1"
s = s.replace(A1, N1)

# 2. record the budget used and the energy-end -> endpoint wait
A2 = '                    "cfg": {"endpoint_silence": ENDPOINT_SILENCE,\n                            "soft_endpoint": SOFT_ENDPOINT,\n                            "vad_min_silence_default": 0.5},\n'
N2 = (
    '                    "eot_budget_s": m.get("eot_budget_s"),\n'
    '                    "eot_wait_ms": (int(round((m["t_endpoint"] - m["t_energy_end"]) * 1000))\n'
    '                                   if m.get("t_endpoint") is not None and m.get("t_energy_end") is not None\n'
    '                                   else None),\n'
    '                    "cfg": {"endpoint_silence": ENDPOINT_SILENCE,\n'
    '                            "soft_endpoint": SOFT_ENDPOINT,\n'
    '                            "vad_min_silence": VAD_MIN_SILENCE,\n'
    '                            "eot": EOT_ENABLED},\n'
)
assert s.count(A2) == 1, "anchor 2"
s = s.replace(A2, N2)

# 3. dynamic endpoint threshold from the budget
A3 = '    end_windows = int(ENDPOINT_SILENCE * SAMPLE_RATE / window)\n'
N3 = (
    '    # re-read every frame: EOT moves the budget as partials arrive\n'
    '    def _end_windows():\n'
    '        return max(1, int(eot_state.budget * SAMPLE_RATE / window))\n'
)
assert s.count(A3) == 1, "anchor 3"
s = s.replace(A3, N3)

# 4. reset the budget at each speech start
A4 = '                    t_speech_start = now_m\n'
N4 = (
    '                    t_speech_start = now_m\n'
    '                    eot_state.reset(uid=decode_epoch[0])\n'
)
assert s.count(A4) == 1, "anchor 4"
s = s.replace(A4, N4)

# 5. endpoint test uses the live budget
A5 = '            if silence >= end_windows or len(utt) >= max_frames:\n'
N5 = '            if silence >= _end_windows() or len(utt) >= max_frames:\n'
assert s.count(A5) == 1, "anchor 5"
s = s.replace(A5, N5)

A6 = '                endpoint_on_silence = silence >= end_windows\n'
N6 = '                endpoint_on_silence = silence >= _end_windows()\n'
assert s.count(A6) == 1, "anchor 6"
s = s.replace(A6, N6)

A7 = '                if silence >= end_windows:\n'
N7 = '                if silence >= _end_windows():\n'
assert s.count(A7) == 1, "anchor 7"
s = s.replace(A7, N7)

# 6. stamp the budget that fired this endpoint, for the log
A8 = '                          "forced": not endpoint_on_silence}\n'
N8 = (
    '                          "forced": not endpoint_on_silence,\n'
    '                          "eot_budget_s": round(float(eot_state.budget), 3)}\n'
)
assert s.count(A8) == 1, "anchor 8"
s = s.replace(A8, N8)

# 7. feed the partial text to EOT as soon as it is decoded
A9 = '                        asr_events.put(("soft_endpoint", {"text": partial}))\n'
N9 = (
    '                        eot_state.update(partial, uid=job[-1])\n'
    '                        asr_events.put(("soft_endpoint", {"text": partial}))\n'
)
assert s.count(A9) == 1, "anchor 9"
s = s.replace(A9, N9)

open(P, "w", encoding="utf-8").write(s)
print("patched OK")

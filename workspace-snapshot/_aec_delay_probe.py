"""Measure the algorithmic latency the live AEC adds to the mic signal.

Feed a known impulse through aec.process while nothing is playing (far-end
is silence) and find how many samples later it comes back out. Any shift is
latency the AEC inserts in front of the VAD.

Read-only: its own AEC instance, no service state.
Run on the board: ./venv/bin/python _aec_delay_probe.py
"""
import time

import numpy as np

import aec as _aec

SR = 16000
FRAME = SR // 10  # 100 ms, what chat.py feeds

far_end, a = _aec.create(delay_s=None, tail_ms=400.0, dtalk_gate=0.0,
                         debug_dir=None, calibrate=False, engine="auto")
print("engine:", type(a).__name__, "delay_s:", getattr(a, "delay_s", None))

impulse_at = 0.5  # seconds into the stream
total = 2.0
sig = np.zeros(int(total * SR), dtype=np.float32)
sig[int(impulse_at * SR)] = 1.0

out = []
t_end = time.monotonic()
for i in range(int(total * 10)):
    t_end += 0.1
    out.append(a.process(sig[i * FRAME:(i + 1) * FRAME], t_end))
out = np.concatenate(out)

in_peak = int(np.argmax(np.abs(sig)))
out_peak = int(np.argmax(np.abs(out)))
print(f"input peak sample : {in_peak}")
print(f"output peak sample: {out_peak}")
print(f"AEC latency: {(out_peak - in_peak) * 1000 / SR:.2f} ms")
print(f"output peak magnitude: {abs(out[out_peak]):.4f} (input was 1.0)")

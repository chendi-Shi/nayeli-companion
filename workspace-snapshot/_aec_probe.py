"""Time board/aec.py per-frame cost and report engine / algorithmic delay.
Read-only: builds its own AEC instance, touches no service state.
Run on the board: ./venv/bin/python _aec_probe.py
"""
import inspect
import time

import numpy as np

import aec as _aec

SR = 16000
FRAME = SR // 10  # chat.py feeds 100 ms frames

far_end, a = _aec.create(delay_s=None, tail_ms=400.0, dtalk_gate=0.0,
                         debug_dir=None, calibrate=True, engine="auto")
print("engine object:", type(a).__name__, "far_end:", type(far_end).__name__)
for name in ("delay_s", "delay", "_delay_s", "latency", "algo_delay_s", "engine"):
    if hasattr(a, name):
        print(f"  attr {name} = {getattr(a, name)!r}")
print("process signature:", inspect.signature(a.process))

rng = np.random.default_rng(0)
x = (rng.standard_normal(FRAME) * 0.02).astype(np.float32)
ts = []
t_end = time.monotonic()
for i in range(300):
    t_end += 0.1
    t0 = time.perf_counter()
    a.process(x, t_end)
    ts.append((time.perf_counter() - t0) * 1000)
ts = np.array(ts[20:])
print(f"AEC.process per 100 ms frame: mean={ts.mean():.2f} ms  "
      f"p95={np.percentile(ts, 95):.2f} ms  max={ts.max():.2f} ms")

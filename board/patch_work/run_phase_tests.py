import sys, time, importlib
sys.path.insert(0, "stubs")
import phase_test as ph

class S:
    def __init__(self, pressed=False, dur=0):
        self.pressed = pressed; self.duration_ms = dur
class Bus:
    def __init__(self, pressed=(), held=()):
        self.p = set(pressed); self.h = set(held)
    def get(self, n):
        return S(pressed=n in self.p, dur=0)
    def held(self, n, ms):
        return n in self.h
    def any_touch(self):
        return bool(self.p or self.h)
    imu = type("IMU", (), {"rms": 0.0, "freq_hz": 0.0, "intensity": 0.0, "depth": 0.0, "in_body": False, "peak_hz": 0.0, "stable_s": 0.0})()

def run(start, bus, label):
    r = ph.PhaseRouter(state_path="/tmp/_nope.json", log_path="/tmp/_nope.jsonl")
    r.phase = start
    r.clocks["phase_cd"] = 0.0
    dec = r.preview("", "touch_only" if False else "", None, bus, now=time.time()+100)
    print(f"{label:34s} {start} -> {dec.phase:3s} reason={dec.reason}")
    return dec.phase

cases = [
    ("P0 neck (T01) ", "P0", Bus(pressed={"T01"}), "P2"),
    ("P0 chest (T03)", "P0", Bus(pressed={"T03"}), "P2"),
    ("P1 chest (T03)", "P1", Bus(pressed={"T03"}), "P2"),
    ("P2 chest (T04)", "P2", Bus(pressed={"T04"}), "P3"),
    ("P2 neck (T02)", "P2", Bus(pressed={"T02"}), "P2"),
    ("P2 wrist (T07)", "P2", Bus(pressed={"T07"}), "P2"),
    ("P1 door (T11 tap)", "P1", Bus(pressed={"T11"}), "P3"),
    ("P1 thigh held (T09)", "P1", Bus(held={"T09"}), "P3"),
    ("P3 chest (T03)", "P3", Bus(pressed={"T03"}), "P3"),
]
bad = 0
for label, start, bus, want in cases:
    got = run(start, bus, label)
    if got != want:
        bad += 1; print("   !! expected", want)
print("FAILED" if bad else "ALL OK", bad)

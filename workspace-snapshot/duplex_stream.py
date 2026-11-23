"""Full-duplex audio pump.

One tick reads a mic frame and writes the speaker frame of the same length.
The samples just written are the AEC reference for the samples just read, so
the two sides share a frame index instead of a wall clock.

Conversation code pushes TTS into the output ring and pulls mic frames from
the input ring. abort_out() drops queued speaker audio on the next tick. The
tick itself never blocks: a slow consumer loses the oldest mic frame, and an
empty output ring plays silence.

Board hook (not wired yet): replace mic_callback plus Player.write with one
device callback that calls tick(), and pass frame.ref to the AEC as the
far-end of that same frame.
"""

from __future__ import annotations

import queue
import threading
from collections import deque
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class MicFrame:
    pcm: np.ndarray       # float32 mono, what the mic just captured
    ref: np.ndarray       # float32 mono, what the speaker was just given
    index: int            # sample index of pcm[0] / ref[0]
    underrun: bool        # speaker ring ran dry inside this frame


class DuplexPump:
    def __init__(self, rate=48000, frame_ms=20, in_queue=50):
        if rate <= 0 or frame_ms <= 0:
            raise ValueError("rate and frame_ms must be positive")
        self.rate = int(rate)
        self.frame = max(1, int(round(self.rate * frame_ms / 1000.0)))
        self._chunks = deque()
        self._off = 0
        self._lock = threading.Lock()
        self._in = queue.Queue(maxsize=max(1, int(in_queue)))
        self._index = 0
        self.ticks = 0
        self.underruns = 0
        self.aborts = 0
        self.drops = 0

    def push_out(self, samples):
        """Queue speaker audio. Non-blocking. samples is float32 mono."""
        pcm = np.ascontiguousarray(samples, dtype=np.float32).reshape(-1)
        if pcm.size == 0:
            return
        with self._lock:
            self._chunks.append(pcm)

    def abort_out(self):
        """Drop everything queued for the speaker. In-flight tick is unchanged."""
        with self._lock:
            self._chunks.clear()
            self._off = 0
            self.aborts += 1

    def queued_out(self):
        with self._lock:
            n = -self._off
            for chunk in self._chunks:
                n += len(chunk)
            return max(0, n)

    def tick(self, mic):
        """One duplex frame. Returns the speaker samples. Never blocks."""
        pcm = np.ascontiguousarray(mic, dtype=np.float32).reshape(-1)
        n = int(pcm.shape[0])
        if n == 0:
            raise ValueError("mic frame is empty")
        with self._lock:
            ref = np.zeros(n, dtype=np.float32)
            filled = 0
            while filled < n and self._chunks:
                chunk = self._chunks[0]
                avail = len(chunk) - self._off
                k = min(avail, n - filled)
                ref[filled:filled + k] = chunk[self._off:self._off + k]
                self._off += k
                filled += k
                if self._off >= len(chunk):
                    self._chunks.popleft()
                    self._off = 0
            underrun = filled < n
            if underrun:
                self.underruns += 1
            index = self._index
            self._index += n
            self.ticks += 1
        frame = MicFrame(pcm=pcm, ref=ref, index=index, underrun=underrun)
        self._emit(frame)
        return ref

    def pull_in(self, timeout=None):
        try:
            return self._in.get(timeout=timeout)
        except queue.Empty:
            return None

    def _emit(self, frame):
        try:
            self._in.put_nowait(frame)
            return
        except queue.Full:
            pass
        try:
            self._in.get_nowait()
        except queue.Empty:
            pass
        try:
            self._in.put_nowait(frame)
        except queue.Full:
            self.drops += 1
            return
        self.drops += 1


def _check(name, ok):
    print(f"{'ok' if ok else 'FAIL'}  {name}")
    if not ok:
        raise SystemExit(1)


def _self_test():
    pump = DuplexPump(rate=16000, frame_ms=20)
    ramp = np.arange(pump.frame * 3, dtype=np.float32)
    pump.push_out(ramp[:pump.frame + 10])
    mic = np.ones(pump.frame, dtype=np.float32)
    spk = pump.tick(mic)
    frame = pump.pull_in(timeout=0)
    _check("ref matches this tick",
           frame is not None and np.array_equal(frame.ref, spk)
           and np.array_equal(spk, ramp[:pump.frame]))
    _check("mic is the frame just captured", np.array_equal(frame.pcm, mic))
    _check("full frame is not an underrun", not frame.underrun)

    spk2 = pump.tick(mic)
    _check("next frame continues the ring",
           np.array_equal(spk2[:10], ramp[pump.frame:pump.frame + 10])
           and np.all(spk2[10:] == 0))
    frame2 = pump.pull_in(timeout=0)
    _check("shortfall is an underrun", frame2.underrun and pump.underruns == 1)
    _check("sample index advances", frame2.index == pump.frame)

    pump.push_out(np.ones(pump.frame * 5, dtype=np.float32))
    pump.tick(mic)
    pump.abort_out()
    spk3 = pump.tick(mic)
    _check("abort silences the next frame", np.all(spk3 == 0) and pump.queued_out() == 0)

    slow = DuplexPump(rate=16000, frame_ms=20, in_queue=2)
    for _ in range(20):
        slow.tick(mic)
    _check("a stalled consumer does not stall the tick", slow.ticks == 20 and slow.drops > 0)
    print(f"ticks={pump.ticks} underruns={pump.underruns} aborts={pump.aborts}")


if __name__ == "__main__":
    _self_test()

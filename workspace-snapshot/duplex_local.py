"""Mac full-duplex check. One PortAudio stream reads the mic and writes
the speaker. A short tone is queued; mic frames keep arriving while it plays.

    python3 duplex_local.py
    python3 duplex_local.py --seconds 2 --rate 48000

Writes /tmp/duplex_local_mic.wav and /tmp/duplex_local_spk.wav.
"""

from __future__ import annotations

import argparse
import time
import wave

import numpy as np

from duplex_stream import DuplexPump


def _write_wav(path, pcm, rate):
    clipped = np.clip(np.asarray(pcm, dtype=np.float32), -1.0, 1.0)
    ints = (clipped * 32767.0).astype(np.int16)
    with wave.open(path, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(ints.tobytes())


def _tone(rate, seconds, freq=440.0, amp=0.2):
    n = int(rate * seconds)
    t = np.arange(n, dtype=np.float32) / float(rate)
    env = np.minimum(1.0, np.minimum(t / 0.02, (seconds - t) / 0.02))
    return (amp * env * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def run(seconds, rate, freq):
    import sounddevice as sd

    pump = DuplexPump(rate=rate, frame_ms=20)
    tone = _tone(rate, seconds, freq=freq)
    pump.push_out(tone)
    mic_parts = []
    spk_parts = []
    status_lines = []

    def callback(indata, outdata, frames, time_info, status):
        if status:
            status_lines.append(str(status))
        mic = np.asarray(indata[:, 0], dtype=np.float32)
        if mic.shape[0] != frames:
            mic = np.resize(mic, frames)
        ref = pump.tick(mic)
        outdata.fill(0)
        outdata[:, 0] = ref
        if outdata.shape[1] > 1:
            outdata[:, 1] = ref

    block = pump.frame
    with sd.Stream(samplerate=rate, blocksize=block, dtype="float32",
                   channels=1, callback=callback):
        deadline = time.monotonic() + seconds + 0.4
        next_log = time.monotonic()
        while time.monotonic() < deadline:
            frame = pump.pull_in(timeout=0.05)
            if frame is None:
                continue
            mic_parts.append(frame.pcm)
            spk_parts.append(frame.ref)
            now = time.monotonic()
            if now >= next_log:
                in_rms = float(np.sqrt(np.mean(frame.pcm ** 2)))
                out_rms = float(np.sqrt(np.mean(frame.ref ** 2)))
                print(f"t={frame.index / rate:5.2f}s  in_rms={in_rms:.4f}  "
                      f"out_rms={out_rms:.4f}  queued={pump.queued_out()}")
                next_log = now + 0.2

    mic = np.concatenate(mic_parts) if mic_parts else np.zeros(0, dtype=np.float32)
    spk = np.concatenate(spk_parts) if spk_parts else np.zeros(0, dtype=np.float32)
    _write_wav("/tmp/duplex_local_mic.wav", mic, rate)
    _write_wav("/tmp/duplex_local_spk.wav", spk, rate)
    overlap = 0
    for frame_mic, frame_spk in zip(mic_parts, spk_parts):
        if float(np.max(np.abs(frame_spk))) > 1e-4:
            overlap += 1
    print(f"callbacks={pump.ticks}  mic_frames_while_playing={overlap}  "
          f"underruns={pump.underruns}  drops={pump.drops}")
    if status_lines:
        print("device status:", status_lines[0])
    print("wrote /tmp/duplex_local_mic.wav /tmp/duplex_local_spk.wav")
    if overlap == 0 or pump.ticks == 0:
        raise SystemExit("duplex stream produced no overlapping frames")


def main():
    p = argparse.ArgumentParser(description="Local full-duplex mic/speaker check")
    p.add_argument("--seconds", type=float, default=2.0)
    p.add_argument("--rate", type=int, default=48000)
    p.add_argument("--freq", type=float, default=440.0)
    args = p.parse_args()
    run(args.seconds, args.rate, args.freq)


if __name__ == "__main__":
    main()

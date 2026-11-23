"""Measure how long silero (sherpa VadModel) keeps saying "speech" after the
real end of speech, for several min_silence_duration values.

Run on the board:  ./venv/bin/python _vad_probe.py
Read-only: loads its own tiny VAD instance, touches no service state.
"""
import glob
import wave

import numpy as np
import sherpa_onnx

VAD_MODEL = "models/vad/silero_vad.onnx"
WAVS = sorted(glob.glob("models/asr-sensevoice/test_wavs/[0-9].wav"))
SR = 16000


def load(path):
    with wave.open(path, "rb") as w:
        sr, n, ch = w.getframerate(), w.getnframes(), w.getnchannels()
        x = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float32) / 32768
    if ch > 1:
        x = x.reshape(-1, ch)[:, 0]
    if sr != SR:
        idx = np.arange(0, len(x), sr / SR)
        x = np.interp(idx, np.arange(len(x)), x).astype(np.float32)
    return x


def make_vad(min_sil, thr=0.5):
    cfg = sherpa_onnx.VadModelConfig(
        silero_vad=sherpa_onnx.SileroVadModelConfig(
            model=VAD_MODEL, min_silence_duration=min_sil, threshold=thr),
        sample_rate=SR, num_threads=1)
    return sherpa_onnx.VadModel.create(cfg)


def tail_windows(x, min_sil):
    """Windows (32 ms) between the last frame with real energy and the first
    is_speech == False after it."""
    vad = make_vad(min_sil)
    win = vad.window_size()
    pad = np.zeros(int(2.0 * SR), dtype=np.float32)
    sig = np.concatenate([x, pad])
    # last 32 ms window carrying energy >= 15% of peak: the "real" end
    peak = float(np.abs(x).max())
    n_win = len(sig) // win
    last_energy = 0
    for i in range(len(x) // win):
        seg = sig[i * win:(i + 1) * win]
        if float(np.sqrt(np.mean(seg ** 2))) >= max(0.01, 0.15 * peak * 0.3):
            last_energy = i
    first_false_after = None
    last_true = None
    for i in range(n_win):
        sp = vad.is_speech(sig[i * win:(i + 1) * win].tolist())
        if sp:
            last_true = i
        elif i > last_energy and first_false_after is None:
            first_false_after = i
    return (win, last_energy, last_true, first_false_after)


if __name__ == "__main__":
    for p in WAVS:
        x = load(p)
        print(f"{p}  {len(x) / SR:.2f}s")
        for ms in (0.25, 0.15, 0.10, 0.05, 0.02):
            win, le, lt, ff = tail_windows(x, ms)
            wms = win * 1000 / SR
            print(f"  min_silence={ms:4.2f}  last_energy_win={le}  "
                  f"last_speech_win={lt}  speech->first_silent={(ff - le) * wms:.0f} ms"
                  if ff is not None else f"  min_silence={ms:4.2f}  no silence found")

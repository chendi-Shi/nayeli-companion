#!/usr/bin/env python3
"""Add per-turn latency logging to the board's chat.py (logs/latency.jsonl).

Run ON THE BOARD:  python3 _patch_latency_log.py [~/chat/chat.py]

Behaviour is not changed: only timestamps are collected and appended to
logs/latency.jsonl. Every write is wrapped in try/except. Each anchor must
match exactly once or the script aborts without writing anything. A backup
chat.py.bak-before-latency is written first. Idempotent (marker check).

Record types
  seg  : every VAD segment that reached ASR (text empty => false trigger)
  turn : every reply that started (outcome ok / cancel:<reason>)
  drop : segment decoded but filtered (echo, too quiet, ...)
All t_ms values are milliseconds relative to t_energy_end, the estimated
moment the user's voice energy actually stopped (0 = user stops).
"""
import os
import py_compile
import shutil
import sys

PATH = os.path.expanduser(sys.argv[1] if len(sys.argv) > 1 else "~/chat/chat.py")
MARK = "per-turn latency log"

src = open(PATH, encoding="utf-8").read()
if MARK in src:
    print("already patched")
    sys.exit(0)

edits = []  # (name, old, new)


def edit(name, old, new):
    edits.append((name, old, new))


# 1. helpers (after reply_active_flag definition)
edit("helpers",
     "reply_active_flag = threading.Event()  # set during a reply; gates soft-endpoint decode\n",
     '''reply_active_flag = threading.Event()  # set during a reply; gates soft-endpoint decode

# ---- per-turn latency log (logs/latency.jsonl, one JSON object per line) ----
# Marks are absolute time.monotonic() values; records store them in ms
# relative to t_energy_end (estimated real end of the user's voice).
LAT_LOG = os.path.join(BASE, "logs", "latency.jsonl")
_lat_lock = threading.Lock()


def _lat_write(rec):
    """Append one record. Must never raise into the audio pipeline."""
    try:
        rec["ts"] = time.strftime("%Y-%m-%d %H:%M:%S")
        with _lat_lock, open(LAT_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\\n")
    except Exception:
        pass


def _lat_base(m):
    return m.get("t_energy_end") or m.get("t_vad_end") or m.get("t_endpoint")


def _lat_tms(m):
    base = _lat_base(m)
    if base is None:
        return {}
    return {k[2:]: int(round((v - base) * 1000)) for k, v in m.items()
            if k.startswith("t_") and isinstance(v, float)}


def _lat_seg(m, text, utt_s, speech_s, from_play, peak):
    try:
        _lat_write({"type": "seg", "text": text or "", "utt_s": round(utt_s, 2),
                    "speech_s": speech_s, "from_play": bool(from_play),
                    "peak": round(float(peak), 4),
                    "forced": bool(m.get("forced")),
                    "decode_s": round(m.get("decode_s", 0.0), 3),
                    "t_ms": _lat_tms(m)})
    except Exception:
        pass


def _lat_drop(data, why):
    try:
        m = data.get("marks") or {}
        _lat_write({"type": "drop", "why": why, "text": data.get("text", ""),
                    "t_ms": _lat_tms(m)})
    except Exception:
        pass


def _lat_flush(outcome, gen=None):
    """Write the turn record for the reply in flight (once)."""
    try:
        m0 = turn_times.pop("marks", None)
        if not m0:
            return
        m = dict(m0)
        if gen is not None:
            m["t_gen_start"] = float(gen.t0)
            if gen.first_chunk is not None:
                m["t_first_token"] = float(gen.t0 + gen.first_chunk)
        for src_key, dst in (("t_first_sentence", "t_first_sentence"),
                             ("t_ack", "t_ack"), ("first_audio", "t_first_audio")):
            v = turn_times.get(src_key)
            if isinstance(v, float):
                m[dst] = v
        m["t_turn_end"] = time.monotonic()
        base = _lat_base(m)
        e2e = {}
        fa = m.get("t_first_audio")
        if fa is not None and base is not None:
            e2e["first_audio_from_energy_end"] = int(round((fa - base) * 1000))
            if m.get("t_vad_end") is not None:
                e2e["first_audio_from_vad_end"] = int(round((fa - m["t_vad_end"]) * 1000))
            if m.get("t_endpoint") is not None:
                e2e["first_audio_from_endpoint"] = int(round((fa - m["t_endpoint"]) * 1000))
        if m.get("t_ack") is not None and base is not None:
            e2e["ack_from_energy_end"] = int(round((m["t_ack"] - base) * 1000))
        _lat_write({"type": "turn", "outcome": outcome,
                    "text": turn_times.get("text", ""),
                    "stage": _stage_tag(),
                    "src": getattr(gen, "source", "") if gen is not None else "",
                    "spec": bool(turn_times.get("spec")),
                    "speech_s": turn_times.get("speech_s"),
                    "utt_s": turn_times.get("utt_s"),
                    "forced": bool(m.get("forced")),
                    "decode_s": round(m.get("decode_s", 0.0), 3),
                    "cfg": {"endpoint_silence": ENDPOINT_SILENCE,
                            "soft_endpoint": SOFT_ENDPOINT,
                            "vad_min_silence_default": 0.5},
                    "e2e_ms": e2e, "t_ms": _lat_tms(m)})
    except Exception:
        pass

''')

# 2. first-sentence absolute mark
edit("first_sentence",
     '''            turn_times["first_sentence"] = (time.monotonic()
                                            - turn_times["speech_end"])
''',
     '''            turn_times["first_sentence"] = (time.monotonic()
                                            - turn_times["speech_end"])
            turn_times["t_first_sentence"] = time.monotonic()
''')

# 3. ack start mark
edit("ack",
     '''            player.start()
            player.write(pcm)
            player.finish()
        except Exception as e:
            if not player.aborted:
                log.err(f"[ack error: {e}]")''',
     '''            player.start()
            turn_times["t_ack"] = time.monotonic()
            player.write(pcm)
            player.finish()
        except Exception as e:
            if not player.aborted:
                log.err(f"[ack error: {e}]")''')

# 4. cancel_reply flush
edit("cancel",
     '''    global tts_epoch
    tts_epoch += 1  # invalidates everything already in tts_q
''',
     '''    global tts_epoch
    _lat_flush("cancel:" + str(reason), gen)
    tts_epoch += 1  # invalidates everything already in tts_q
''')

# 5. vad_worker: speech start time
edit("vad_init",
     "    last_lvl_log = 0.0\n    while True:\n        frame = mic_q.get()\n",
     "    last_lvl_log = 0.0\n    t_speech_start = 0.0  # latency log: VAD speech-start time\n"
     "    while True:\n        frame = mic_q.get()\n")
edit("vad_start",
     "                    in_speech = True\n                    utt = list(pre_roll)\n",
     "                    in_speech = True\n                    t_speech_start = now_m\n"
     "                    utt = list(pre_roll)\n")

# 6. vad_worker: marks at endpoint
edit("vad_marks",
     "                endpoint_on_silence = silence >= end_windows\n",
     '''                endpoint_on_silence = silence >= end_windows
                _marks = {"t_speech_start": float(t_speech_start),
                          "t_endpoint": float(now_m),
                          "t_vad_end": float(now_m - silence * window / SAMPLE_RATE),
                          "forced": not endpoint_on_silence}
                try:
                    _thr = max(0.01, 0.15 * utt_peak)
                    for _i in range(len(utt) - 1, -1, -1):
                        if utt[_i].size and float(
                                np.sqrt(np.mean(utt[_i] ** 2))) >= _thr:
                            _marks["t_energy_end"] = float(
                                now_m - (len(utt) - 1 - _i) * 0.1)
                            break
                except Exception:
                    pass
''')
edit("vad_job",
     '''                                  decode_epoch[0], speech_frames / 10.0,
                                  (now_m - last_play) < 1.2))''',
     '''                                  decode_epoch[0], speech_frames / 10.0,
                                  (now_m - last_play) < 1.2, _marks))''')

# 7. asr worker: marks + seg record + pass to main loop
edit("asr_marks",
     "            from_play = bool(rest[0]) if rest else False\n",
     "            from_play = bool(rest[0]) if rest else False\n"
     "            marks = (dict(rest[1]) if len(rest) > 1 and isinstance(rest[1], dict)\n"
     "                     else {})\n")
edit("asr_seg",
     "            peak = peak_frame_rms(audio)\n            if not text:\n",
     '''            peak = peak_frame_rms(audio)
            marks["t_asr_start"] = float(t_dec)
            marks["t_asr_decoded"] = float(time.monotonic())
            marks["decode_s"] = float(decode_s)
            _lat_seg(marks, text, len(audio) / SAMPLE_RATE, speech_s,
                     from_play, peak)
            if not text:
''')
edit("asr_event",
     '''                    "from_play": from_play,
                    "decode_s": decode_s,
''',
     '''                    "from_play": from_play,
                    "decode_s": decode_s,
                    "marks": dict(marks, t_asr_done=float(time.monotonic())),
''')

# 8. main loop: turn begin (spec confirm, indent 24)
edit("begin_spec",
     '''                        turn_times.update(speech_end=data["speech_end"],
                                          asr_decode_s=data["decode_s"],
                                          speech_s=data.get("speech_s"),
                                          vad_wait_s=data.get("vad_wait_s"))
''',
     '''                        turn_times.update(speech_end=data["speech_end"],
                                          asr_decode_s=data["decode_s"],
                                          speech_s=data.get("speech_s"),
                                          vad_wait_s=data.get("vad_wait_s"))
                        turn_times.update(marks=data.get("marks") or {},
                                          text=data["text"], spec=True,
                                          utt_s=data.get("utt_s"))
''')
# normal begin (indent 16)
edit("begin_norm",
     '''                turn_times.update(speech_end=data["speech_end"],
                                  asr_decode_s=data["decode_s"],
                                  speech_s=data.get("speech_s"),
                                  vad_wait_s=data.get("vad_wait_s"))
                play_ack(text, cls[0])''',
     '''                turn_times.update(speech_end=data["speech_end"],
                                  asr_decode_s=data["decode_s"],
                                  speech_s=data.get("speech_s"),
                                  vad_wait_s=data.get("vad_wait_s"))
                turn_times.update(marks=data.get("marks") or {}, text=text,
                                  spec=False, utt_s=data.get("utt_s"))
                play_ack(text, cls[0])''')

# 9. turn end flush
edit("turn_end",
     '''                                        f"({tps:.1f} tok/s)]")
                            gen = None''',
     '''                                        f"({tps:.1f} tok/s)]")
                            _lat_flush("ok", gen)
                            gen = None''')

# 10. drop record
edit("drop",
     '''                        recent = " ".join(s for _, s in list(spoken_log)[-2:])
                        log.dbg(f"[asr drop: {why}] {text!r} "''',
     '''                        recent = " ".join(s for _, s in list(spoken_log)[-2:])
                        _lat_drop(data, why)
                        log.dbg(f"[asr drop: {why}] {text!r} "''')

new = src
for name, old, repl in edits:
    n = new.count(old)
    if n != 1:
        print(f"ABORT: anchor '{name}' matched {n} times (need exactly 1); nothing written")
        sys.exit(1)
    new = new.replace(old, repl)

bak = PATH + ".bak-before-latency"
if not os.path.exists(bak):
    shutil.copy2(PATH, bak)
tmp = PATH + ".latency.tmp.py"
open(tmp, "w", encoding="utf-8").write(new)
py_compile.compile(tmp, doraise=True, cfile="/tmp/_chat_latency_check.pyc")
os.replace(tmp, PATH)
print("patched OK:", PATH, "backup:", bak, "edits:", len(edits))

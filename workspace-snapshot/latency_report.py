#!/usr/bin/env python3
"""Summarise logs/latency.jsonl written by the patched chat.py.

Usage (on the board):  python3 latency_report.py [path] [-n 20] [--since "2026-11-20 09:55"]

0 ms = estimated moment the user's voice energy stopped (t_energy_end).
vad_end = last window the VAD still called speech (includes the 0.5 s
sherpa hangover); endpoint = utterance cut after ENDPOINT_SILENCE more.
"""
import argparse
import json
import os
import statistics as st

ap = argparse.ArgumentParser()
ap.add_argument("path", nargs="?", default=os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "logs", "latency.jsonl"))
ap.add_argument("-n", type=int, default=20, help="show last N turns")
ap.add_argument("--since", default="", help="only records with ts >= this")
a = ap.parse_args()

recs = []
for line in open(a.path, encoding="utf-8", errors="ignore"):
    try:
        r = json.loads(line)
    except Exception:
        continue
    if a.since and r.get("ts", "") < a.since:
        continue
    recs.append(r)

turns = [r for r in recs if r["type"] == "turn"]
segs = [r for r in recs if r["type"] == "seg"]
drops = [r for r in recs if r["type"] == "drop"]


def q(v, p):
    v = sorted(v)
    return v[min(len(v) - 1, int(len(v) * p))] if v else None


def fmt(x):
    return "   -" if x is None else f"{x:5d}"


print(f"records: {len(segs)} segments, {len(turns)} turns, {len(drops)} dropped")
empty = [s for s in segs if not s["text"]]
if segs:
    print(f"segments with no text: {len(empty)}/{len(segs)} "
          f"({100 * len(empty) // len(segs)}%), "
          f"median len {st.median(s['utt_s'] for s in segs):.1f}s, "
          f"forced-cut {sum(1 for s in segs if s.get('forced'))}")

print("\nlast turns (ms after user stops speaking; '-' = not reached)")
print(f"{'ts':19} {'stg':4} {'src':3} spec | vad_end endpt asr_dn asr_ok gen1st sent  ack  audio | e2e(from endpoint) text")
for r in turns[-a.n:]:
    t = r["t_ms"]
    e = r["e2e_ms"]
    print(f"{r['ts']:19} {r['stage'][:4]:4} {r['src'][:3]:3} {'Y' if r['spec'] else ' '}    | "
          f"{fmt(t.get('vad_end'))} {fmt(t.get('endpoint'))} {fmt(t.get('asr_decoded'))} "
          f"{fmt(t.get('asr_done'))} {fmt(t.get('first_token'))} {fmt(t.get('first_sentence'))} "
          f"{fmt(t.get('ack'))} {fmt(t.get('first_audio'))} | "
          f"{fmt(e.get('first_audio_from_endpoint'))}  {r['outcome'][:8]:8} {r['text'][:30]}")

ok = [r for r in turns if r["e2e_ms"].get("first_audio_from_energy_end") is not None]
if ok:
    print(f"\nsummary over {len(ok)} turns that produced audio (ms)")
    rows = [("user stops -> vad_end", lambda r: r["t_ms"].get("vad_end")),
            ("user stops -> endpoint", lambda r: r["t_ms"].get("endpoint")),
            ("endpoint -> asr done", lambda r: (r["t_ms"]["asr_done"] - r["t_ms"]["endpoint"]) if "asr_done" in r["t_ms"] and "endpoint" in r["t_ms"] else None),
            ("user stops -> ack heard", lambda r: r["e2e_ms"].get("ack_from_energy_end")),
            ("user stops -> first audio", lambda r: r["e2e_ms"].get("first_audio_from_energy_end")),
            ("vad_end -> first audio", lambda r: r["e2e_ms"].get("first_audio_from_vad_end")),
            ("endpoint -> first audio", lambda r: r["e2e_ms"].get("first_audio_from_endpoint"))]
    print(f"{'':28} {'n':>4} {'median':>7} {'p90':>7} {'max':>7}")
    for name, fn in rows:
        v = [x for x in (fn(r) for r in ok) if x is not None]
        if v:
            print(f"{name:28} {len(v):4d} {int(st.median(v)):7d} {q(v, .9):7d} {max(v):7d}")
    for src in sorted({r["src"] for r in ok}):
        v = [r["e2e_ms"]["first_audio_from_energy_end"] for r in ok if r["src"] == src]
        print(f"  source {src or '?':3}: n={len(v)} median {int(st.median(v))} ms")

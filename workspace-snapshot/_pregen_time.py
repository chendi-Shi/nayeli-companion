"""Time the synchronous work between ASR-done and LLM start.

Builds the same SofiaRAG + SceneRouter the service uses (no LLM, no mic)
and runs classify -> commit_route -> prepare_output -> scene route ->
bind_tier on a few texts, printing per-call milliseconds.

Read-only. Run on the board: ./venv/bin/python _pregen_time.py
"""
import time

import sofia_rag

sd = sofia_rag.sofia or sofia_rag.SofiaRAG()

TEXTS = [
    "hey how are you",
    "what are you doing tonight",
    "can you help me find my clothes",
    "i am so tired right now",
]


def t(fn):
    t0 = time.perf_counter()
    r = fn()
    return (time.perf_counter() - t0) * 1000, r


for text in TEXTS:
    ms = {}
    ms["classify"], cls = t(lambda: sd.intent.classify(text))
    ms["commit_route"], route = t(lambda: sd.commit_route(text=text, preclassified=cls[0]))
    ms["prepare_output"], _ = t(lambda: sd.prepare_output(text))
    total = sum(ms.values())
    parts = " ".join(f"{k}={v:.0f}" for k, v in ms.items())
    print(f"{text!r:34s} total={total:.0f} ms  [{parts}]")

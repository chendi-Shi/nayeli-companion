#!/usr/bin/env python3
"""Board patch: add RKLLM prefill/decode counts and dialogue branch to the
per-turn latency record (logs/latency.jsonl). Anchors are asserted; the file
is only written when all three match exactly once."""
import sys

P = sys.argv[1] if len(sys.argv) > 1 else "/home/orangepi/chat/chat.py"
s = open(P, encoding="utf-8").read()

HELPER = '''def _lat_perf(gen):
    """RKLLM prefill/decode counts + dialogue branch for a finished reply.
    Latency log only; empty when the reply was cut before generation ended."""
    out = {}
    try:
        sd = sofia_rag.sofia
        out["tier"] = str(getattr(sd, "dialogue_tier", "") or "")
        out["phase"] = str(getattr(sd, "current_phase", "") or "")
        if gen is None or not getattr(gen, "done", False):
            return out
        p = getattr(gen.llm, "last_perf", None)
        if p:
            pre_ms, pre_tok, dec_ms, dec_tok = p
            out.update({"llm_prefill_tok": int(pre_tok),
                        "llm_prefill_ms": round(float(pre_ms), 1),
                        "llm_decode_tok": int(dec_tok),
                        "llm_decode_ms": round(float(dec_ms), 1)})
    except Exception:
        pass
    return out


'''

a1 = "def _lat_flush(outcome, gen=None):\n"
a2 = '        _lat_write({"type": "turn", "outcome": outcome,\n'
a3 = '                    "e2e_ms": e2e, "t_ms": _lat_tms(m)})\n'
for name, a in (("a1", a1), ("a2", a2), ("a3", a3)):
    n = s.count(a)
    if n != 1:
        sys.exit(f"anchor {name} matched {n} times; nothing written")

s = s.replace(a1, HELPER + a1)
s = s.replace(a2, "        _pf = _lat_perf(gen)\n" + a2)
s = s.replace(a3, '                    "e2e_ms": e2e, "t_ms": _lat_tms(m), **_pf})\n')
open(P, "w", encoding="utf-8").write(s)
print("PATCHED", P)

#!/usr/bin/env python3
"""Board patch: record RKLLM prefill/decode counts only for replies that
actually ran the local LLM (source == "本地"). Scripted lines (台词), clips
and cloud replies never call llm.generate_stream, so llm.last_perf still
holds the previous generation's numbers; those must not be logged.
Anchor is asserted; the file is only written when it matches exactly once."""
import sys

P = sys.argv[1] if len(sys.argv) > 1 else "/home/orangepi/chat/chat.py"
s = open(P, encoding="utf-8").read()

OLD = (
    '        if gen is None or not getattr(gen, "done", False):\n'
    "            return out\n"
)
NEW = (
    '        if gen is None or not getattr(gen, "done", False):\n'
    "            return out\n"
    '        if getattr(gen, "source", "") != "\u672c\u5730":\n'
    "            return out  # no local LLM call -> last_perf is stale\n"
)
n = s.count(OLD)
if n != 1:
    sys.exit(f"anchor matched {n} times; nothing written")
s = s.replace(OLD, NEW)
open(P, "w", encoding="utf-8").write(s)
print("PATCHED", P)

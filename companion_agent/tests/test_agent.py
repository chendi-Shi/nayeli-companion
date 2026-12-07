#!/usr/bin/env python3
"""Unit tests for agent loop + tools."""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from companion_agent.agent import MAX_STEPS, run_agent, _strip_brief  # noqa: E402
from companion_agent import relationship as rel  # noqa: E402
from companion_agent.tools import run_tool  # noqa: E402


def _assert(c, m):
    if not c:
        raise AssertionError(m)


def test_tools():
    t = run_tool("get_time", {})
    _assert(":" in t, t)
    f = run_tool("lookup_fact", {"id": "friday"})
    _assert("19:00" in f or "Friday" in f or "dinner" in f.lower(), f)
    s = run_tool("search_notes", {"query": "快递 shipping"})
    _assert("SF123456" in s or "delivery" in s.lower(), s)
    print("ok tools")


def test_rule_loop_multistep():
    rel.save(rel._default(), chat_id="test_agent")
    log = []
    brief = run_agent(
        "what time is our friday dinner", "", log_lines=log, chat_id="test_agent"
    )
    _assert(brief.get("decision") in ("answer_direct", "none", "hold_silence"), brief)
    _assert(isinstance(brief.get("bullets"), list), brief)
    steps = [x for x in log if x.startswith("step")]
    _assert(len(steps) >= 1, log)
    _assert(len(steps) <= MAX_STEPS, log)
    _assert("reply" not in brief and "speech" not in brief, brief)
    print("ok rule_loop", brief.get("decision"), brief.get("bullets")[:2], log[:3])


def test_strip_prose():
    b = _strip_brief({
        "decision": "answer_direct",
        "bullets": ["fact a"],
        "reply": "Hi baby I love you so much forever",
        "speak_hint": "warm",
    })
    _assert("reply" not in b, b)
    _assert(b["bullets"] == ["fact a"], b)
    print("ok strip_prose")


def test_commitment_tool():
    from companion_agent.tools import set_tool_chat_id

    set_tool_chat_id("test_commit")
    out = run_tool("save_commitment", {"content": "remind me about the interview"})
    _assert("saved" in out.lower(), out)
    mile = run_tool("recall_milestone", {"query": ""})
    _assert(isinstance(mile, str), mile)
    print("ok commitment_tool", out[:60])


def main():
    test_tools()
    test_rule_loop_multistep()
    test_strip_prose()
    test_commitment_tool()
    print("ALL PASS")


if __name__ == "__main__":
    main()

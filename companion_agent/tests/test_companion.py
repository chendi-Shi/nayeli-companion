#!/usr/bin/env python3
"""Tests for relationship / memory / agenda / product thickenings."""
from __future__ import annotations

import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

os.environ.setdefault("COMPANION_DEMO_FAST", "1")

from companion_agent import agenda  # noqa: E402
from companion_agent import memory_layers as mem  # noqa: E402
from companion_agent import relationship as rel  # noqa: E402
from companion_agent.agent import run_agent  # noqa: E402
from companion_agent.persona_reply import render_reply  # noqa: E402


def _assert(c, m):
    if not c:
        raise AssertionError(m)


def test_relationship_update():
    st = rel._default()
    st, extras = rel.update_after_turn("I miss you so much", st, chat_id="t_rel")
    _assert(float(st["score"]["interest"]) > 40, st)
    _assert("presence_hint" in extras, extras)
    st2, _ = rel.update_after_turn("answer me right now damn it", st, chat_id="t_rel")
    _assert(float(st2["score"]["annoyance"]) > float(st["score"]["annoyance"]), st2)
    print("ok relationship")


def test_stage_advances():
    st = rel._default()
    st["stage"] = "cold"
    st["score"] = {
        "interest": 70, "trust": 70, "attraction": 68, "annoyance": 5, "cringe": 5
    }
    st["meters"]["turns"] = 5
    new = rel.maybe_advance_stage(st)
    _assert(new != "cold", new)
    _assert(new in rel.STAGES, new)
    # warm turns should climb from cold
    st2 = rel._default()
    st2["stage"] = "cold"
    for _ in range(8):
        st2, _ = rel.update_after_turn(
            "I miss you thank you love you sweet", st2, chat_id="t_stage"
        )
    _assert(st2["stage"] != "cold", st2["stage"])
    print("ok stage_advances", st2["stage"])


def test_memory_layers():
    data = mem._empty()
    data = mem.ingest_turn("I feel sad today and my dog is Rex", data, chat_id="t_mem")
    _assert(
        any("sad" in (r.get("content") or "").lower() for r in data["emotional"]),
        data,
    )
    _assert(
        any("dog" in (r.get("content") or "").lower() for r in data["facts"]),
        data,
    )
    data = mem.ingest_turn(
        "remind me about the interview tomorrow", data, chat_id="t_mem"
    )
    _assert(data["commitments"] or data["open_loops"], data)
    print("ok memory_layers")


def test_memory_isolation():
    mem.ingest_turn("my cat is Mochi", chat_id="alice")
    mem.ingest_turn("my cat is Whiskers", chat_id="bob")
    a = mem.load("alice")
    b = mem.load("bob")
    a_facts = " ".join(r.get("content", "") for r in a.get("facts") or [])
    b_facts = " ".join(r.get("content", "") for r in b.get("facts") or [])
    _assert("Mochi" in a_facts, a_facts)
    _assert("Whiskers" in b_facts, b_facts)
    _assert("Whiskers" not in a_facts, a_facts)
    _assert("Mochi" not in b_facts, b_facts)
    print("ok memory_isolation")


def test_hold_silence_path():
    st = rel._default()
    st["conflict"] = {"level": 2, "until": time.time() + 9999}
    rel.save(st, chat_id="t_hold")
    log = []
    brief = run_agent("hey", "", log_lines=log, chat_id="t_hold")
    mode = rel.presence_mode(rel.load("t_hold"))
    _assert(mode == "conflict_silence", mode)
    _assert(brief.get("decision") == "hold_silence", brief)
    spoken = render_reply("hey", brief, chat_id="t_hold")
    _assert(spoken == "", spoken)
    rel.save(rel._default(), chat_id="t_hold")
    print("ok hold_path")


def test_persona_no_agent_prose():
    brief = {
        "decision": "answer_direct",
        "bullets": ["Friday dinner 19:00 Harbor Table"],
        "speak_hint": "factual",
        "reply": "THIS SHOULD NEVER APPEAR",
    }
    # strip happens in agent; PersonaReply must ignore leaked keys if present
    text = render_reply("friday dinner?", brief, chat_id="t_persona")
    _assert("THIS SHOULD NEVER APPEAR" not in text, text)
    _assert(len(text) > 0, text)
    print("ok persona_no_agent_prose", text[:80])


def test_agenda_enqueue():
    agenda.enqueue(
        {
            "decision": "answer_direct",
            "bullets": ["miss you"],
            "citations": [],
            "speak_hint": "warm",
        },
        "test",
        chat_id="t_agenda",
    )
    with agenda._lock:
        q = agenda._load_q()
        q["last_push_ts"] = 0
        q["sent_today"] = 0
        agenda._save_q(q)
    item = agenda.take_proactive(chat_id="t_agenda")
    _assert(item and item.get("status") == "ready", item)
    print("ok agenda")


def test_delay_present():
    st = rel._default()
    st["presence"]["sleep_from"] = 0
    st["presence"]["sleep_to"] = 0  # never sleep by hour
    st["stage"] = "cold"
    d = rel.sample_delay_s(st, "online")
    _assert(d >= 0, d)
    d_sleep = rel.sample_delay_s(st, "sleep")
    _assert(d_sleep > d or d_sleep >= 8, (d, d_sleep))
    print("ok delay_present", d, d_sleep)


def main():
    test_relationship_update()
    test_stage_advances()
    test_memory_layers()
    test_memory_isolation()
    test_hold_silence_path()
    test_persona_no_agent_prose()
    test_agenda_enqueue()
    test_delay_present()
    print("ALL PASS")


if __name__ == "__main__":
    main()

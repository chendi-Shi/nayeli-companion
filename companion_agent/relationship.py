"""Deterministic relationship / presence state (Pulse-style: numbers in code).

Supports per-chat isolation via chat_id. Stage auto-transitions from scores.
"""
from __future__ import annotations

import json
import os
import random
import re
import time
from copy import deepcopy
from typing import Any, Dict, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
STATE_DIR = os.path.join(HERE, "state")

STAGES = (
    "met_irl",
    "cold",
    "warming",
    "convinced",
    "first_date",
    "dating_early",
    "dating_stable",
    "long_term",
)

SCORE_KEYS = ("interest", "trust", "attraction", "annoyance", "cringe")

_SPAM = re.compile(r"(?i)\b(hey){3,}|(answer me)|spam|fuck you\b")
_WARM = re.compile(r"(?i)\b(miss you|thank|love|sweet|proud|glad)\b")
_PRESSURE = re.compile(r"(?i)\b(why ignore|answer now|right now|asap)\b")
_APOLOGY = re.compile(r"(?i)\b(sorry|apologize|my bad|forgive)\b")

# Demo / interview: shorter delays (seconds). Production Telegram uses longer.
_DEMO_FAST = os.environ.get("COMPANION_DEMO_FAST", "1").strip() not in (
    "0", "false", "False", "no",
)


def _safe_chat_id(chat_id: Optional[str]) -> str:
    raw = str(chat_id or "default").strip() or "default"
    return re.sub(r"[^A-Za-z0-9_-]", "_", raw)[:64]


def state_path(chat_id: Optional[str] = None) -> str:
    cid = _safe_chat_id(chat_id)
    if cid == "default":
        return os.path.join(STATE_DIR, "relationship.json")
    return os.path.join(STATE_DIR, f"relationship_{cid}.json")


def _default() -> dict:
    return {
        "score": {k: 40 for k in SCORE_KEYS},
        "stage": "cold",
        "conflict": {"level": 0, "until": None},
        "presence": {
            "mode": "online",
            "sleep_from": 23,
            "sleep_to": 8,
            "busy_windows": [],
        },
        "meters": {"last_user_ts": 0, "last_her_ts": 0, "turns": 0},
        "log": [],
        "chat_id": "default",
    }


def load(chat_id: Optional[str] = None) -> dict:
    path = state_path(chat_id)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return _default()
        base = _default()
        base.update({k: data.get(k, base[k]) for k in base})
        base["score"] = {**_default()["score"], **(data.get("score") or {})}
        base["chat_id"] = _safe_chat_id(chat_id)
        return base
    except Exception:
        out = _default()
        out["chat_id"] = _safe_chat_id(chat_id)
        return out


def save(state: dict, chat_id: Optional[str] = None) -> None:
    cid = chat_id or state.get("chat_id") or "default"
    path = state_path(cid)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    out = deepcopy(state)
    out["chat_id"] = _safe_chat_id(cid)
    out["log"] = list(out.get("log") or [])[-40:]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)


def _clamp(v: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, v))


def _hour_local() -> int:
    return time.localtime().tm_hour


def presence_mode(state: dict, now: Optional[float] = None) -> str:
    """online | sleep | busy | conflict_silence."""
    now = now or time.time()
    conflict = state.get("conflict") or {}
    until = conflict.get("until")
    if conflict.get("level", 0) >= 2 and until and now < float(until):
        return "conflict_silence"
    pr = state.get("presence") or {}
    sf = int(pr.get("sleep_from", 23))
    st = int(pr.get("sleep_to", 8))
    h = _hour_local()
    if sf == st:
        asleep = False
    elif sf > st:
        asleep = h >= sf or h < st
    else:
        asleep = sf <= h < st
    if asleep:
        return "sleep"
    for w in pr.get("busy_windows") or []:
        try:
            if int(w["from_h"]) <= h < int(w["to_h"]):
                return "busy"
        except Exception:
            continue
    return "online"


def sample_delay_s(state: dict, mode: str) -> float:
    """Telegram-scale delays; COMPANION_DEMO_FAST shortens for demos/tests."""
    if mode == "conflict_silence":
        return 0.0
    if _DEMO_FAST:
        if mode == "sleep":
            return float(random.uniform(8, 25))
        if mode == "busy":
            return float(random.uniform(3, 12))
        stage = state.get("stage") or "cold"
        table = {
            "met_irl": (2, 8),
            "cold": (3, 10),
            "warming": (2, 7),
            "convinced": (1, 5),
            "first_date": (1, 4),
            "dating_early": (1, 4),
            "dating_stable": (0.5, 3),
            "long_term": (0.5, 2),
        }
        lo, hi = table.get(stage, (1, 5))
        return float(random.uniform(lo, hi))

    # Production Telegram delays (seconds)
    if mode == "sleep":
        return float(random.uniform(1800, 7200))
    if mode == "busy":
        return float(random.uniform(300, 1800))
    stage = state.get("stage") or "cold"
    table = {
        "met_irl": (120, 600),
        "cold": (180, 900),
        "warming": (60, 420),
        "convinced": (30, 240),
        "first_date": (20, 180),
        "dating_early": (15, 150),
        "dating_stable": (10, 90),
        "long_term": (5, 60),
    }
    lo, hi = table.get(stage, (30, 300))
    return float(random.uniform(lo, hi))


def maybe_advance_stage(state: dict) -> str:
    """Promote/demote stage from scores. Returns new stage."""
    sc = state.get("score") or {}
    interest = float(sc.get("interest", 40))
    trust = float(sc.get("trust", 40))
    attraction = float(sc.get("attraction", 40))
    annoyance = float(sc.get("annoyance", 0))
    cringe = float(sc.get("cringe", 0))
    turns = int((state.get("meters") or {}).get("turns") or 0)
    warmth = (interest + trust + attraction) / 3.0
    current = state.get("stage") or "cold"
    if current not in STAGES:
        current = "cold"

    # Demote on toxicity
    if annoyance >= 75 or cringe >= 70:
        target = "cold" if warmth < 45 else "warming"
    elif warmth < 35 and turns >= 2:
        target = "cold"
    elif warmth < 45:
        target = "warming" if turns >= 1 else "met_irl"
    elif warmth < 55:
        target = "warming"
    elif warmth < 65:
        target = "convinced"
    elif warmth < 72:
        target = "first_date" if turns >= 4 else "convinced"
    elif warmth < 80:
        target = "dating_early" if turns >= 6 else "first_date"
    elif warmth < 88:
        target = "dating_stable" if turns >= 10 else "dating_early"
    else:
        target = "long_term" if turns >= 15 else "dating_stable"

    # Only move at most one step per turn (stability)
    cur_i = STAGES.index(current)
    tgt_i = STAGES.index(target)
    if tgt_i > cur_i:
        state["stage"] = STAGES[cur_i + 1]
    elif tgt_i < cur_i:
        state["stage"] = STAGES[cur_i - 1]
    else:
        state["stage"] = current
    return state["stage"]


def update_after_turn(
    text: str,
    state: Optional[dict] = None,
    chat_id: Optional[str] = None,
) -> Tuple[dict, Dict[str, Any]]:
    """Apply deterministic score deltas; return (state, brief_extras)."""
    if state is None:
        state = load(chat_id)
    else:
        state = deepcopy(state)
    text = text or ""
    score = state["score"]
    log = list(state.get("log") or [])
    deltas = {k: 0.0 for k in SCORE_KEYS}

    if _SPAM.search(text) or _PRESSURE.search(text):
        deltas["annoyance"] += 12
        deltas["interest"] -= 6
        deltas["trust"] -= 4
        state["conflict"]["level"] = min(
            3, int(state["conflict"].get("level") or 0) + 1
        )
        if state["conflict"]["level"] >= 2:
            state["conflict"]["until"] = time.time() + random.uniform(3600, 14400)
            log.append({"ts": time.time(), "event": "conflict_up", "text": text[:80]})
    if _WARM.search(text):
        deltas["interest"] += 4
        deltas["trust"] += 3
        deltas["attraction"] += 2
        deltas["annoyance"] -= 3
    if _APOLOGY.search(text) and (state["conflict"].get("level") or 0) > 0:
        state["conflict"]["level"] = max(0, int(state["conflict"]["level"]) - 1)
        if state["conflict"]["level"] == 0:
            state["conflict"]["until"] = None
        deltas["trust"] += 5
        deltas["annoyance"] -= 8
        log.append({"ts": time.time(), "event": "apology", "text": text[:80]})

    if len(text.split()) >= 4:
        deltas["interest"] += 1

    for k, d in deltas.items():
        if d:
            score[k] = _clamp(float(score.get(k, 40)) + d)
    state["score"] = score
    state["meters"]["turns"] = int(state["meters"].get("turns") or 0) + 1
    state["meters"]["last_user_ts"] = time.time()
    state["log"] = log[-40:]
    if chat_id:
        state["chat_id"] = _safe_chat_id(chat_id)

    maybe_advance_stage(state)

    mode = presence_mode(state)
    delay = sample_delay_s(state, mode)
    hold = mode == "conflict_silence" or (
        mode == "sleep" and random.random() > 0.05
    )
    if float(score.get("annoyance", 0)) >= 70 and random.random() < 0.4:
        hold = True

    extras = {
        "presence_hint": mode,
        "reply_delay_s": round(delay, 1),
        "relationship": {
            "stage": state.get("stage"),
            "score": {k: round(float(score[k]), 1) for k in SCORE_KEYS},
            "conflict_level": int(state["conflict"].get("level") or 0),
        },
    }
    if hold:
        extras["decision_override"] = "hold_silence"

    save(state, chat_id=state.get("chat_id"))
    return state, extras


def mark_her_reply(chat_id: Optional[str] = None) -> None:
    state = load(chat_id)
    state["meters"]["last_her_ts"] = time.time()
    save(state, chat_id=chat_id)


def summary_line(state: Optional[dict] = None, chat_id: Optional[str] = None) -> str:
    state = state or load(chat_id)
    sc = state.get("score") or {}
    return (
        f"stage={state.get('stage')} "
        f"interest={sc.get('interest')} trust={sc.get('trust')} "
        f"annoyance={sc.get('annoyance')} conflict={state.get('conflict', {}).get('level')}"
    )

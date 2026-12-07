"""Proactive agenda tick — she reaches out; PersonaReply / board speaks, not Agent."""
from __future__ import annotations

import json
import os
import threading
import time
from typing import Any, Dict, List, Optional

from . import memory_layers as mem
from . import relationship as rel

HERE = os.path.dirname(os.path.abspath(__file__))
QUEUE_PATH = os.path.join(HERE, "state", "proactive_queue.json")

_lock = threading.Lock()
_tick_started = False

TICK_S = float(os.environ.get("AGENT_AGENDA_TICK_S", "45"))
COOLDOWN_S = float(os.environ.get("AGENT_PROACTIVE_COOLDOWN_S", "900"))
DAILY_CAP = int(os.environ.get("AGENT_PROACTIVE_DAILY_CAP", "6"))
IDLE_S = float(os.environ.get("AGENT_PROACTIVE_IDLE_S", "600"))


def _load_q() -> dict:
    try:
        with open(QUEUE_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {
            "pending": [],
            "sent_today": 0,
            "day": "",
            "last_push_ts": 0,
            "by_chat": {},
        }


def _save_q(q: dict) -> None:
    os.makedirs(os.path.dirname(QUEUE_PATH), exist_ok=True)
    with open(QUEUE_PATH, "w", encoding="utf-8") as f:
        json.dump(q, f, ensure_ascii=False, indent=2)


def _today() -> str:
    return time.strftime("%Y-%m-%d")


def _reset_day(q: dict) -> dict:
    d = _today()
    if q.get("day") != d:
        q["day"] = d
        q["sent_today"] = 0
        for cid, meta in list((q.get("by_chat") or {}).items()):
            if isinstance(meta, dict):
                meta["sent_today"] = 0
    return q


def enqueue(brief: dict, reason: str, chat_id: Optional[str] = None) -> None:
    with _lock:
        q = _reset_day(_load_q())
        q.setdefault("pending", []).append({
            "ts": time.time(),
            "reason": reason,
            "brief": brief,
            "chat_id": chat_id or "default",
        })
        q["pending"] = q["pending"][-10:]
        _save_q(q)


def take_proactive(chat_id: Optional[str] = None) -> Optional[dict]:
    """One pending brief or None. Optional chat filter for Telegram."""
    with _lock:
        q = _reset_day(_load_q())
        pending = list(q.get("pending") or [])
        if not pending:
            return None
        if int(q.get("sent_today") or 0) >= DAILY_CAP:
            return None
        now = time.time()
        if now - float(q.get("last_push_ts") or 0) < COOLDOWN_S:
            return None

        idx = 0
        if chat_id:
            found = None
            for i, p in enumerate(pending):
                if str(p.get("chat_id") or "default") == str(chat_id):
                    found = i
                    break
            if found is None:
                return None
            idx = found

        item = pending.pop(idx)
        q["pending"] = pending
        q["sent_today"] = int(q.get("sent_today") or 0) + 1
        q["last_push_ts"] = now
        cid = str(item.get("chat_id") or "default")
        by = q.setdefault("by_chat", {})
        meta = by.setdefault(cid, {"sent_today": 0, "last_push_ts": 0})
        meta["sent_today"] = int(meta.get("sent_today") or 0) + 1
        meta["last_push_ts"] = now
        _save_q(q)
        brief = dict(item.get("brief") or {})
        brief["proactive"] = True
        brief["reason"] = item.get("reason")
        return {
            "status": "ready",
            "brief": brief,
            "reason": item.get("reason"),
            "chat_id": cid,
        }


def _build_check_in(reason: str, bullets: List[str]) -> dict:
    return {
        "decision": "answer_direct",
        "bullets": bullets[:4],
        "citations": [f"agenda:{reason}"],
        "speak_hint": "warm",
        "presence_hint": "online",
        "action": "check_in",
    }


def tick_once(chat_id: Optional[str] = None) -> Optional[str]:
    """Evaluate whether to enqueue a proactive brief. Returns reason or None."""
    state = rel.load(chat_id)
    mode = rel.presence_mode(state)
    if mode in ("sleep", "conflict_silence", "busy"):
        return None

    meters = state.get("meters") or {}
    last_user = float(meters.get("last_user_ts") or 0)
    now = time.time()
    idle = (now - last_user) if last_user else 99999

    loop = mem.pop_open_loop(chat_id=chat_id)
    if loop and idle >= min(IDLE_S, 120):
        content = loop.get("content") or "earlier topic"
        brief = _build_check_in(
            "open_loop",
            [
                f"follow up gently on: {content[:100]}",
                "keep Nayeli voice; one short caring line",
            ],
        )
        enqueue(brief, "open_loop", chat_id=chat_id)
        return "open_loop"

    data = mem.load(chat_id)
    for c in list(data.get("commitments") or [])[-3:]:
        if c.get("status") == "open" and idle >= IDLE_S:
            brief = _build_check_in(
                "commitment",
                [
                    f"check commitment: {c.get('content', '')[:100]}",
                    "ask how it went without nagging",
                ],
            )
            enqueue(brief, "commitment", chat_id=chat_id)
            c["status"] = "nudged"
            mem.save(data, chat_id=chat_id)
            return "commitment"

    emos = list(data.get("emotional") or [])
    if emos and idle >= IDLE_S:
        last = emos[-1]
        if now - float(last.get("ts") or 0) < 86400:
            brief = _build_check_in(
                "emotional",
                [
                    f"user mood context: {last.get('content', '')[:100]}",
                    "one soft check-in only",
                ],
            )
            enqueue(brief, "emotional", chat_id=chat_id)
            return "emotional"

    sc = state.get("score") or {}
    if idle >= IDLE_S * 2 and float(sc.get("interest") or 0) >= 40:
        brief = _build_check_in(
            "idle",
            [
                "user quiet for a while",
                "light miss-you / thinking of you; no guilt trip",
            ],
        )
        enqueue(brief, "idle", chat_id=chat_id)
        return "idle"

    return None


def known_chat_ids() -> List[str]:
    """Discover chat ids that have relationship state files."""
    ids = ["default"]
    try:
        for name in os.listdir(rel.STATE_DIR):
            if name.startswith("relationship_") and name.endswith(".json"):
                ids.append(name[len("relationship_"):-len(".json")])
    except Exception:
        pass
    # unique preserve order
    seen = set()
    out = []
    for i in ids:
        if i not in seen:
            seen.add(i)
            out.append(i)
    return out


def start_background_tick() -> None:
    global _tick_started
    with _lock:
        if _tick_started:
            return
        _tick_started = True

    def loop():
        while True:
            try:
                for cid in known_chat_ids():
                    tick_once(chat_id=None if cid == "default" else cid)
            except Exception as e:
                print(f"[agenda] tick error: {e}")
            time.sleep(TICK_S)

    threading.Thread(target=loop, daemon=True, name="agenda-tick").start()

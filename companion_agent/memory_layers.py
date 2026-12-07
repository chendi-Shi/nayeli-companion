"""Layered companion memory: facts / emotional / milestones / commitments.

Per-chat isolation via chat_id → state/memory_layers_{id}.json
"""
from __future__ import annotations

import json
import os
import re
import time
import uuid
from copy import deepcopy
from typing import Any, Dict, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
STATE_DIR = os.path.join(HERE, "state")

LAYERS = ("facts", "emotional", "milestones", "commitments", "open_loops")

_COMMIT = re.compile(
    r"(?i)\b(remind me|don't forget|promise|i'll|we should|明天|记得|答应)\b"
)
_FEEL = re.compile(
    r"(?i)\b(sad|lonely|anxious|stressed|happy|excited|tired|难过|累|开心)\b"
)
_MILE = re.compile(
    r"(?i)\b(first date|anniversary|birthday|面试|搬家|graduation)\b"
)


def _safe_chat_id(chat_id: Optional[str]) -> str:
    raw = str(chat_id or "default").strip() or "default"
    return re.sub(r"[^A-Za-z0-9_-]", "_", raw)[:64]


def memory_path(chat_id: Optional[str] = None) -> str:
    cid = _safe_chat_id(chat_id)
    if cid == "default":
        return os.path.join(STATE_DIR, "memory_layers.json")
    return os.path.join(STATE_DIR, f"memory_layers_{cid}.json")


def _empty() -> dict:
    return {k: [] for k in LAYERS}


def load(chat_id: Optional[str] = None) -> dict:
    path = memory_path(chat_id)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        out = _empty()
        for k in LAYERS:
            out[k] = list(data.get(k) or [])
        return out
    except Exception:
        return _empty()


def save(data: dict, chat_id: Optional[str] = None) -> None:
    path = memory_path(chat_id)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    trimmed = {}
    for k in LAYERS:
        trimmed[k] = list(data.get(k) or [])[-80:]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(trimmed, f, ensure_ascii=False, indent=2)


def _add(
    layer: str,
    content: str,
    data: dict,
    meta: Optional[dict] = None,
):
    content = re.sub(r"\s+", " ", (content or "")).strip()
    if not content or len(content) < 3:
        return
    for row in data.get(layer) or []:
        if (row.get("content") or "").lower() == content.lower():
            return
    row = {
        "id": uuid.uuid4().hex[:10],
        "content": content[:200],
        "ts": time.time(),
    }
    if meta:
        row.update(meta)
    data.setdefault(layer, []).append(row)


def ingest_turn(
    text: str,
    data: Optional[dict] = None,
    chat_id: Optional[str] = None,
) -> dict:
    """Extract lightweight layered notes from user text (deterministic)."""
    data = deepcopy(data or load(chat_id))
    text = (text or "").strip()
    if not text:
        return data

    if _FEEL.search(text):
        m = _FEEL.search(text)
        _add("emotional", f"user felt {m.group(0)}: {text[:120]}", data)
    if _MILE.search(text):
        _add("milestones", text[:160], data)
    if _COMMIT.search(text):
        _add("commitments", text[:160], data, {"status": "open"})
        _add("open_loops", text[:120], data, {"kind": "commitment"})

    m = re.search(r"(?i)\bmy (\w+) is ([^.!?,]{2,40})", text)
    if m:
        _add("facts", f"{m.group(1)}={m.group(2).strip()}", data)

    if "?" in text and len(text) < 160:
        _add("open_loops", text[:120], data, {"kind": "question"})

    save(data, chat_id=chat_id)
    return data


def sync_shareable_from_board(
    shareable_facts: List[dict],
    data: Optional[dict] = None,
    chat_id: Optional[str] = None,
) -> dict:
    """Merge board SHAREABLE-style {type,content} into facts/milestones."""
    data = deepcopy(data or load(chat_id))
    for f in shareable_facts or []:
        typ = (f.get("type") or "profile").lower()
        content = (f.get("content") or "").strip()
        if not content:
            continue
        layer = "milestones" if typ == "milestone" else "facts"
        _add(layer, f"[{typ}] {content}", data)
    save(data, chat_id=chat_id)
    return data


def context_block(
    data: Optional[dict] = None,
    limit: int = 6,
    chat_id: Optional[str] = None,
) -> str:
    data = data or load(chat_id)
    lines = []
    for layer in LAYERS:
        rows = list(data.get(layer) or [])[-limit:]
        for r in rows:
            lines.append(f"{layer}: {r.get('content')}")
    return "\n".join(lines[-24:])


def shareable_facts(
    data: Optional[dict] = None,
    chat_id: Optional[str] = None,
    limit: int = 8,
) -> List[str]:
    """Short facts for PersonaReply injection."""
    data = data or load(chat_id)
    out: List[str] = []
    for layer in ("facts", "milestones", "commitments", "emotional"):
        for r in list(data.get(layer) or [])[-limit:]:
            c = (r.get("content") or "").strip()
            if c:
                out.append(f"{layer}:{c[:100]}")
        if len(out) >= limit:
            break
    return out[:limit]


def save_commitment(
    content: str,
    chat_id: Optional[str] = None,
    data: Optional[dict] = None,
) -> str:
    data = deepcopy(data or load(chat_id))
    content = (content or "").strip()
    if not content:
        return "save_commitment needs content"
    _add("commitments", content[:160], data, {"status": "open"})
    _add("open_loops", content[:120], data, {"kind": "commitment"})
    save(data, chat_id=chat_id)
    return f"saved commitment: {content[:120]}"


def recall_milestone(
    query: str = "",
    chat_id: Optional[str] = None,
    data: Optional[dict] = None,
) -> str:
    data = data or load(chat_id)
    q = (query or "").strip().lower()
    rows = list(data.get("milestones") or [])
    if not rows:
        return "no milestones stored"
    if not q:
        return " | ".join(r.get("content", "")[:80] for r in rows[-3:])
    hits = [
        r.get("content", "")
        for r in rows
        if q in (r.get("content") or "").lower()
    ]
    if not hits:
        return f"no milestone matched {query!r}"
    return " | ".join(hits[:3])


def pop_open_loop(
    data: Optional[dict] = None,
    chat_id: Optional[str] = None,
) -> Optional[dict]:
    data = deepcopy(data or load(chat_id))
    loops = list(data.get("open_loops") or [])
    if not loops:
        return None
    item = loops.pop(0)
    data["open_loops"] = loops
    save(data, chat_id=chat_id)
    return item

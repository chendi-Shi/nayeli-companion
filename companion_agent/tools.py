"""Tools for the demo agent loop. Swap implementations later; keep names stable."""
from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from . import memory_layers as mem

HERE = os.path.dirname(os.path.abspath(__file__))
_KB_PATH = os.path.join(HERE, "knowledge.json")

# Thread-local chat scope so tools see the active Telegram chat.
_tls = threading.local()


def set_tool_chat_id(chat_id: Optional[str]) -> None:
    _tls.chat_id = chat_id


def get_tool_chat_id() -> Optional[str]:
    return getattr(_tls, "chat_id", None)


def _load_kb() -> List[dict]:
    try:
        with open(_KB_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def get_time(_args: Dict[str, Any] | None = None) -> str:
    now = datetime.now(timezone.utc).astimezone()
    return now.strftime("%Y-%m-%d %H:%M %Z (weekday %A)")


def lookup_fact(args: Dict[str, Any] | None = None) -> str:
    args = args or {}
    key = str(args.get("id") or args.get("key") or "").strip().lower()
    if not key:
        return "lookup_fact needs id"
    for row in _load_kb():
        if str(row.get("id", "")).lower() == key:
            return str(row.get("fact") or "")
        tags = [str(t).lower() for t in (row.get("tags") or [])]
        if key in tags:
            return str(row.get("fact") or "")
    return f"no fact for {key!r}"


def search_notes(args: Dict[str, Any] | None = None) -> str:
    args = args or {}
    q = str(args.get("query") or args.get("q") or "").strip().lower()
    if not q:
        return "search_notes needs query"
    tokens = [t for t in re.split(r"[^a-z0-9\u4e00-\u9fff]+", q) if t]
    hits = []
    for row in _load_kb():
        blob = " ".join(
            [str(row.get("id", ""))]
            + [str(t) for t in (row.get("tags") or [])]
            + [str(row.get("fact", ""))]
        ).lower()
        if any(t in blob for t in tokens):
            hits.append(str(row.get("fact") or ""))
    if not hits:
        return "no notes matched"
    return " | ".join(hits[:3])


def save_commitment(args: Dict[str, Any] | None = None) -> str:
    args = args or {}
    content = str(args.get("content") or args.get("text") or args.get("query") or "").strip()
    if not content:
        return "save_commitment needs content"
    return mem.save_commitment(content, chat_id=get_tool_chat_id())


def recall_milestone(args: Dict[str, Any] | None = None) -> str:
    args = args or {}
    query = str(args.get("query") or args.get("q") or args.get("id") or "").strip()
    return mem.recall_milestone(query, chat_id=get_tool_chat_id())


TOOLS = {
    "get_time": {
        "fn": get_time,
        "desc": "Return the current local date/time string.",
    },
    "lookup_fact": {
        "fn": lookup_fact,
        "desc": "Lookup a fact by id or tag (leave, friday, shipping, wifi, nayeli).",
    },
    "search_notes": {
        "fn": search_notes,
        "desc": "Keyword search over the local knowledge notes.",
    },
    "save_commitment": {
        "fn": save_commitment,
        "desc": "Persist a user commitment / reminder into layered memory.",
    },
    "recall_milestone": {
        "fn": recall_milestone,
        "desc": "Recall stored milestones (interview, birthday, etc).",
    },
}


def run_tool(name: str, args: Dict[str, Any] | None = None) -> str:
    spec = TOOLS.get(name)
    if not spec:
        return f"unknown tool {name}"
    try:
        return str(spec["fn"](args or {}))
    except Exception as e:
        return f"tool error: {e}"

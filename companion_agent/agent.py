"""ReAct-style tool loop → brief JSON only (never spoken prose)."""
from __future__ import annotations

import json
import os
import re
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from . import memory_layers as mem_layers
from . import relationship as rel
from .tools import TOOLS, run_tool, set_tool_chat_id

MAX_STEPS = 4
_PROSE_KEYS = frozenset({
    "reply", "message", "speech", "utterance", "assistant", "say",
    "spoken", "dialogue", "response", "text", "content",
})

_RULES: List[Tuple[re.Pattern, List[Tuple[str, dict]]]] = [
    (re.compile(r"(?i)\b(leave|pto|vacation|请假)\b"),
     [("lookup_fact", {"id": "leave"}), ("search_notes", {"query": "leave"})]),
    (re.compile(r"(?i)\b(friday|周五|dinner|约会)\b"),
     [("lookup_fact", {"id": "friday"}), ("get_time", {})]),
    (re.compile(r"(?i)\b(shipping|parcel|快递|tracking)\b"),
     [("lookup_fact", {"id": "shipping"}), ("search_notes", {"query": "shipping"})]),
    (re.compile(r"(?i)\b(wifi|password|guest)\b"),
     [("lookup_fact", {"id": "wifi"})]),
    (re.compile(r"(?i)\b(who are you|your name|nayeli)\b"),
     [("lookup_fact", {"id": "nayeli"})]),
    (re.compile(r"(?i)\b(remind me|don't forget|promise|记得|答应|commitment)\b"),
     [("save_commitment", {"content": ""}), ("search_notes", {"query": "remind"})]),
    (re.compile(r"(?i)\b(milestone|anniversary|birthday|面试|graduation|remember when)\b"),
     [("recall_milestone", {"query": ""}), ("search_notes", {"query": "milestone"})]),
    (re.compile(r"(?i)\b(time|clock|几点|现在几点|what time)\b"),
     [("get_time", {})]),
]


def _cloud_cfg() -> Optional[Tuple[str, str, str]]:
    url = (os.environ.get("SOFIA_CLOUD_URL") or os.environ.get("LLM_BASE_URL")
           or "").strip().rstrip("/")
    key = (os.environ.get("SOFIA_CLOUD_KEY") or os.environ.get("LLM_API_KEY")
           or "").strip()
    model = (os.environ.get("SOFIA_CLOUD_MODEL") or os.environ.get("LLM_MODEL")
             or "gpt-4o-mini").strip()
    if not url or not key:
        return None
    return url, key, model


def _chat(messages: list, tools: list | None = None) -> Optional[dict]:
    cfg = _cloud_cfg()
    if cfg is None:
        return None
    url, key, model = cfg
    body: Dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": 0.2,
        "max_tokens": 400,
    }
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"
    req = urllib.request.Request(
        url + "/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:
        return None


def _openai_tools() -> list:
    return [
        {
            "type": "function",
            "function": {
                "name": name,
                "description": spec["desc"],
                "parameters": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "key": {"type": "string"},
                        "query": {"type": "string"},
                        "q": {"type": "string"},
                        "content": {"type": "string"},
                        "text": {"type": "string"},
                    },
                },
            },
        }
        for name, spec in TOOLS.items()
    ]


def _rule_plan(text: str) -> List[Tuple[str, dict]]:
    for pat, steps in _RULES:
        if pat.search(text or ""):
            out = []
            for name, args in steps:
                a = dict(args)
                if name == "save_commitment" and not a.get("content"):
                    a["content"] = text
                if name == "recall_milestone" and not a.get("query"):
                    a["query"] = text
                out.append((name, a))
            return out
    return [("search_notes", {"query": text or ""}), ("get_time", {})]


def _strip_brief(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return {
                "decision": "none",
                "bullets": [],
                "citations": [],
                "speak_hint": "short",
            }
    if not isinstance(raw, dict):
        raw = {}
    cleaned = {k: v for k, v in raw.items() if k not in _PROSE_KEYS}
    decision = str(cleaned.get("decision") or "answer_direct").strip()
    hint = str(cleaned.get("speak_hint") or "factual").strip().lower()
    if hint not in ("short", "warm", "factual"):
        hint = "factual"
    bullets = cleaned.get("bullets") or []
    if isinstance(bullets, str):
        bullets = [bullets]
    if not isinstance(bullets, list):
        bullets = []
    bullets = [re.sub(r"\s+", " ", str(b)).strip()[:120]
               for b in bullets if str(b).strip()][:6]
    cites = cleaned.get("citations") or []
    if not isinstance(cites, list):
        cites = []
    cites = [str(c)[:80] for c in cites if str(c).strip()][:4]
    if decision not in ("answer_direct", "need_clarify", "none", "hold_silence") \
            and not re.match(r"^use_scene_[A-Za-z0-9_]{1,40}$", decision):
        decision = "answer_direct" if bullets else "none"
    out = {
        "decision": decision,
        "bullets": [] if decision == "hold_silence" else bullets,
        "citations": cites,
        "speak_hint": hint,
    }
    for k in ("presence_hint", "reply_delay_s", "relationship", "action",
              "job_id", "proactive", "reason"):
        if k in cleaned:
            out[k] = cleaned[k]
    return out


def _brief_from_observations(text: str, obs: List[str]) -> Dict[str, Any]:
    bullets = []
    for o in obs:
        s = re.sub(r"\s+", " ", o).strip()
        if not s or s.startswith("no ") or s.startswith("unknown"):
            continue
        if ": " in s and s.split(": ", 1)[0] in TOOLS:
            s = s.split(": ", 1)[1]
        for part in s.split(" | "):
            part = part.strip()
            if part and part not in bullets:
                bullets.append(part[:120])
        if len(bullets) >= 4:
            break
    if not bullets:
        return {
            "decision": "none",
            "bullets": [],
            "citations": ["agent:no_hit"],
            "speak_hint": "short",
        }
    return {
        "decision": "answer_direct",
        "bullets": bullets[:4],
        "citations": ["agent:tools"],
        "speak_hint": "factual",
    }


def _finalize_brief(
    text: str,
    brief: Dict[str, Any],
    log_lines: List[str],
    chat_id: Optional[str] = None,
) -> Dict[str, Any]:
    mem_layers.ingest_turn(text, chat_id=chat_id)
    _state, extras = rel.update_after_turn(text, chat_id=chat_id)
    log_lines.append(f"rel: {rel.summary_line(_state)}")
    brief = dict(brief or {})
    if extras.get("decision_override") == "hold_silence":
        brief["decision"] = "hold_silence"
        brief["bullets"] = []
        brief["speak_hint"] = "short"
        log_lines.append("action: hold_silence")
    brief["presence_hint"] = extras.get("presence_hint")
    brief["reply_delay_s"] = extras.get("reply_delay_s")
    brief["relationship"] = extras.get("relationship")
    layer_ctx = mem_layers.context_block(limit=2, chat_id=chat_id)
    if layer_ctx and brief.get("decision") != "hold_silence":
        extra_bits = [ln.split(": ", 1)[-1][:100]
                      for ln in layer_ctx.splitlines()[-2:]]
        bullets = list(brief.get("bullets") or [])
        for b in extra_bits:
            if b and b not in bullets:
                bullets.append(b)
        brief["bullets"] = bullets[:6]
    return _strip_brief(brief)


def run_agent(
    text: str,
    memory_context: str = "",
    log_lines: Optional[List[str]] = None,
    chat_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Run up to MAX_STEPS tool calls; return brief JSON only."""
    log_lines = log_lines if log_lines is not None else []
    observations: List[str] = []
    text = (text or "").strip()
    set_tool_chat_id(chat_id)
    layered = mem_layers.context_block(chat_id=chat_id)
    memory_blob = "\n".join(
        x for x in (memory_context or "", layered, rel.summary_line(chat_id=chat_id)) if x
    )

    cfg = _cloud_cfg()
    brief: Optional[Dict[str, Any]] = None
    if cfg is not None:
        messages = [
            {
                "role": "system",
                "content": (
                    "You are a tool-using research agent for a companion robot. "
                    "Use tools to gather facts. Never speak as the companion. "
                    "When done, reply with JSON only: "
                    '{"decision":"answer_direct|need_clarify|none|hold_silence",'
                    '"bullets":["..."],"citations":[],"speak_hint":"factual"}'
                ),
            },
            {
                "role": "user",
                "content": f"User said: {text}\nMemory:\n{memory_blob or '(none)'}",
            },
        ]
        tools = _openai_tools()
        for step in range(MAX_STEPS):
            data = _chat(messages, tools=tools)
            if not data:
                log_lines.append(f"step{step}: cloud fail → rules")
                break
            msg = data["choices"][0]["message"]
            tool_calls = msg.get("tool_calls") or []
            if not tool_calls:
                content = msg.get("content") or ""
                log_lines.append(f"step{step}: final")
                brief = _strip_brief(content)
                if brief.get("bullets") or brief.get("decision") != "none":
                    break
                brief = None
                break
            messages.append(msg)
            for tc in tool_calls[:2]:
                fn = tc.get("function") or {}
                name = fn.get("name") or ""
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except json.JSONDecodeError:
                    args = {}
                out = run_tool(name, args)
                log_lines.append(f"step{step}: {name}({args}) → {out[:80]}")
                observations.append(f"{name}: {out}")
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.get("id") or name,
                    "content": out,
                })
        if brief is None and observations:
            brief = _brief_from_observations(text, observations)

    if brief is None:
        plan = _rule_plan(text)
        log_lines.append(f"rules: {[p[0] for p in plan]}")
        for i, (name, args) in enumerate(plan[:MAX_STEPS]):
            out = run_tool(name, args)
            log_lines.append(f"step{i}: {name}({args}) → {out[:80]}")
            observations.append(f"{name}: {out}")
        brief = _strip_brief(_brief_from_observations(text, observations))

    return _finalize_brief(text, brief, log_lines, chat_id=chat_id)

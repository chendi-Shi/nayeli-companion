"""PersonaReply — the only mouth for Telegram text (Agent never speaks prose)."""
from __future__ import annotations

import json
import os
import random
import urllib.request
from typing import Any, Dict, List, Optional

from . import memory_layers as mem
from . import relationship as rel

_PERSONA = (
    "You are Nayeli, a warm, concise companion. "
    "Speak in short natural lines (1-3 sentences). "
    "Use NOTES bullets as facts only; do not invent tool results. "
    "Never claim you called a tool unless NOTES say so. "
    "Stay in character; no system jargon."
)


def _cloud_cfg():
    url = (os.environ.get("SOFIA_CLOUD_URL") or os.environ.get("LLM_BASE_URL")
           or "").strip().rstrip("/")
    key = (os.environ.get("SOFIA_CLOUD_KEY") or os.environ.get("LLM_API_KEY")
           or "").strip()
    model = (os.environ.get("SOFIA_CLOUD_MODEL") or os.environ.get("LLM_MODEL")
             or "gpt-4o-mini").strip()
    if not url or not key:
        return None
    return url, key, model


def _llm(messages: list) -> Optional[str]:
    cfg = _cloud_cfg()
    if cfg is None:
        return None
    url, key, model = cfg
    body = {
        "model": model,
        "messages": messages,
        "temperature": 0.7,
        "max_tokens": 180,
    }
    req = urllib.request.Request(
        url + "/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + key,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            data = json.loads(r.read().decode("utf-8"))
        return (data["choices"][0]["message"].get("content") or "").strip()
    except Exception:
        return None


def _template_reply(
    user_text: str,
    brief: Dict[str, Any],
    facts: List[str],
) -> str:
    """Offline / no-key fallback — still not Agent prose from brief.reply."""
    hint = str(brief.get("speak_hint") or "factual")
    bullets = [str(b).strip() for b in (brief.get("bullets") or []) if str(b).strip()]
    action = brief.get("action")
    if brief.get("proactive") or action == "check_in":
        if bullets:
            return f"hey — just thinking of you. {bullets[0]}"
        return "hey, you've been quiet — hope you're okay."

    if not bullets:
        warm = [
            "mm, I'm here.",
            "tell me more?",
            "okay, I'm listening.",
        ]
        return random.choice(warm)

    lead = {
        "warm": "aww — ",
        "short": "",
        "factual": "",
    }.get(hint, "")

    # Prefer first factual bullet; lightly weave one memory crumb
    core = bullets[0]
    if len(bullets) > 1 and hint == "factual":
        return f"{lead}{core} Also: {bullets[1]}"
    if facts and hint == "warm":
        return f"{lead}{core}"
    return f"{lead}{core}"


def render_reply(
    user_text: str,
    brief: Dict[str, Any],
    chat_id: Optional[str] = None,
) -> str:
    """Turn sanitized brief + memory into user-facing text."""
    if not brief or brief.get("decision") == "hold_silence":
        return ""

    facts = mem.shareable_facts(chat_id=chat_id, limit=6)
    rel_line = rel.summary_line(chat_id=chat_id)
    bullets = brief.get("bullets") or []
    notes = "\n".join(f"- {b}" for b in bullets)
    mem_block = "\n".join(f"- {f}" for f in facts)

    messages = [
        {"role": "system", "content": _PERSONA},
        {
            "role": "user",
            "content": (
                f"Relationship: {rel_line}\n"
                f"speak_hint: {brief.get('speak_hint')}\n"
                f"NOTES:\n{notes or '(none)'}\n"
                f"MEMORY:\n{mem_block or '(none)'}\n"
                f"User: {user_text}\n"
                "Write Nayeli's reply only."
            ),
        },
    ]
    out = _llm(messages)
    if out:
        # safety: drop if model leaked JSON-ish prose keys
        low = out.lower()
        if '"bullets"' in low or out.strip().startswith("{"):
            return _template_reply(user_text, brief, facts)
        return out[:500]
    return _template_reply(user_text, brief, facts)

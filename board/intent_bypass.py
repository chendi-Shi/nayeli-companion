"""On-board light intent bypass (frontier pattern B).

Produces a validated-shaped agent_brief dict WITHOUT waiting on Mac HTTP.
Never speaks / never TTS — chat.py injects via sofia.set_agent_brief → v13.

Enable: SOFIA_AGENT_INTENT_BYPASS = true (default true when module used).
"""
from __future__ import annotations

import re
import time
from datetime import datetime
from typing import Any, Dict, Optional

# (pattern, builder) — first match wins
_STOP = re.compile(
    r"(?i)\b(stop|quiet|shut up|be quiet|别说了|闭嘴|停)\b"
)
_TIME = re.compile(
    r"(?i)\b(what time|current time|几点|现在几点|what'?s the time)\b"
)
_WIFI = re.compile(r"(?i)\b(wifi|wi-?fi|guest password|guest wifi)\b")
_WHO = re.compile(r"(?i)\b(who are you|your name|你是谁|叫什么)\b")
_STATUS = re.compile(
    r"(?i)\b(are you (there|ok|online)|还能听|在吗|you there)\b"
)


def _brief(decision: str, bullets: list, hint: str = "factual",
           cite: str = "bypass") -> Dict[str, Any]:
    return {
        "decision": decision,
        "bullets": bullets[:4],
        "citations": [f"bypass:{cite}"],
        "speak_hint": hint,
        "presence_hint": "online",
        "action": "intent_bypass",
    }


def try_bypass(text: str) -> Optional[Dict[str, Any]]:
    """Return brief dict or None if no local shortcut."""
    t = (text or "").strip()
    if not t or len(t) > 200:
        return None

    if _STOP.search(t):
        return _brief("hold_silence", [], "short", "stop")

    if _TIME.search(t):
        now = datetime.now().astimezone()
        line = now.strftime("%Y-%m-%d %H:%M %Z (weekday %A)")
        return _brief("answer_direct", [f"local time: {line}"], "factual", "time")

    if _WIFI.search(t):
        return _brief(
            "answer_direct",
            ["Guest WiFi SSID NayeliGuest; password on the fridge card."],
            "factual",
            "wifi",
        )

    if _WHO.search(t):
        return _brief(
            "answer_direct",
            ["Companion name is Nayeli; spoken voice is on-device v13 only."],
            "warm",
            "who",
        )

    if _STATUS.search(t):
        return _brief(
            "answer_direct",
            ["I'm here and listening."],
            "warm",
            "presence",
        )

    return None


def enabled(config_get=None) -> bool:
    """Default on; set SOFIA_AGENT_INTENT_BYPASS=false to disable."""
    if config_get is None:
        try:
            import config
            config_get = config.get
        except Exception:
            return True
    v = config_get("SOFIA_AGENT_INTENT_BYPASS", True)
    if isinstance(v, str):
        return v.strip().lower() not in ("0", "false", "no", "off")
    return bool(v)

#!/usr/bin/env python3
"""Build lean 4-block system prompts + optional structured-output contract for MiniCPM."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
DEFAULT_CARDS = {
    "daily": ROOT.parent / "llm-eval/prompts/persona.txt",
    "intimate": ROOT / "persona_intimate.txt",
}

OUTPUT_CONTRACT = """[Output]
Return one JSON object only, no markdown fences:
{"say":"<her spoken reply only>","mem":{"phase":"<P0|P1|P2|P3|P4|P7|PX|daily|unknown>","facts":["<short fact>"]}}
say = what the user hears. mem = next-turn session state (facts <= 3, short)."""


def format_session(session: dict[str, Any] | None) -> str:
    if not session:
        return "phase=unknown; facts=none; note=none"
    phase = session.get("phase") or "unknown"
    facts = session.get("facts") or []
    if isinstance(facts, str):
        facts = [facts] if facts.strip() else []
    facts = [str(f).strip() for f in facts if str(f).strip()][:5]
    note = (session.get("note") or "").strip() or "none"
    fact_s = "; ".join(facts) if facts else "none"
    extra = {
        k: v
        for k, v in session.items()
        if k not in {"phase", "facts", "note"} and v not in (None, "", [])
    }
    line = f"phase={phase}; facts={fact_s}; note={note}"
    if extra:
        line += "; " + json.dumps(extra, ensure_ascii=False, separators=(",", ":"))
    return line


def load_card(kind: str = "daily", path: str | Path | None = None) -> str:
    p = Path(path) if path else DEFAULT_CARDS[kind]
    return p.read_text(encoding="utf-8").strip()


def build_system(
    kind: str = "daily",
    session: dict[str, Any] | None = None,
    *,
    path: str | Path | None = None,
    structured: bool = True,
) -> str:
    """Assemble system prompt: 4 blocks + optional JSON output contract."""
    card = load_card(kind, path)
    sess = format_session(session)
    if "{{SESSION}}" in card:
        text = card.replace("{{SESSION}}", sess)
    else:
        text = card.rstrip() + "\n\n[Session]\n" + sess
    if structured:
        text = text.rstrip() + "\n\n" + OUTPUT_CONTRACT
    return text


def parse_model_json(raw: str) -> dict[str, Any]:
    """Extract {say, mem} from model output; fall back to plain text as say."""
    s = (raw or "").strip()
    if not s:
        return {"say": "", "mem": {"phase": "unknown", "facts": []}, "raw": raw}
    if s.startswith("```"):
        s = s.strip("`")
        if s.lower().startswith("json"):
            s = s[4:].lstrip()
    start, end = s.find("{"), s.rfind("}")
    if start >= 0 and end > start:
        try:
            obj = json.loads(s[start : end + 1])
            say = obj.get("say") or obj.get("reply") or obj.get("content") or ""
            mem = obj.get("mem") or obj.get("state") or {}
            if not isinstance(mem, dict):
                mem = {"phase": "unknown", "facts": []}
            mem.setdefault("phase", "unknown")
            mem.setdefault("facts", [])
            return {"say": str(say).strip(), "mem": mem, "raw": raw}
        except json.JSONDecodeError:
            pass
    return {"say": s, "mem": {"phase": "unknown", "facts": []}, "raw": raw}


if __name__ == "__main__":
    print("--- daily ---")
    print(build_system("daily", {"phase": "daily", "facts": ["he had a long meeting"], "note": "evening"}))
    print("\n--- intimate ---")
    print(build_system("intimate", {"phase": "P3", "facts": ["he said he's close"], "note": "stay"}))

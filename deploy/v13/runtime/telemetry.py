#!/usr/bin/env python3
"""第 6 块：每轮结构化遥测日志（JSONL）。

每轮固定记录：
  release_id, turn_id, ts, ttft_ms, total_ms, tok_s,
  gate_in, state_before, state_after, state_diag,
  gate_out, fallback_used, decode_profile,
  tokens_in, tokens_out, user_preview, reply_preview
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class TelemetryLogger:
    def __init__(self, log_path: str | Path | None, release_id: str) -> None:
        self.release_id = release_id
        self.log_path = Path(log_path).expanduser().resolve() if log_path else None
        if self.log_path is not None:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.records: list[dict[str, Any]] = []

    def log_turn(
        self,
        *,
        turn_id: int,
        ttft_ms: float,
        total_ms: float,
        tok_s: float,
        gate_in: dict[str, Any],
        state_before: dict[str, Any],
        state_after: dict[str, Any],
        state_diag: dict[str, Any],
        gate_out: dict[str, Any],
        fallback_used: bool,
        fallback_reason: str,
        decode_profile: str,
        tokens_in: int,
        tokens_out: int,
        user_text: str,
        reply_text: str,
    ) -> dict[str, Any]:
        rec = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "release_id": self.release_id,
            "turn_id": turn_id,
            "ttft_ms": round(ttft_ms, 2),
            "total_ms": round(total_ms, 2),
            "tok_s": round(tok_s, 2),
            "gate_in": gate_in,
            "state_before": state_before,
            "state_after": state_after,
            "state_diag": state_diag,
            "gate_out": gate_out,
            "fallback_used": fallback_used,
            "fallback_reason": fallback_reason,
            "decode_profile": decode_profile,
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "user_preview": (user_text or "")[:160],
            "reply_preview": (reply_text or "")[:200],
        }
        self.records.append(rec)
        if self.log_path is not None:
            with self.log_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return rec

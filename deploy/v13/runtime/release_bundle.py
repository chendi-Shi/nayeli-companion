#!/usr/bin/env python3
"""第 6 块：不可变发布包（Release Bundle）+ SHA-256 启动强校验。

把上线必须绑定的 5 样东西写进同一份 release.json：
  1. model（.rkllm 文件或 merged/adapter 权重文件）
  2. tokenizer（llm-tokenizer.json / tokenizer.json）
  3. personas（persona_intimate.txt + persona_daily.txt）
  4. gates（safety_gate.py + doll_gate.py）
  5. decode_config（解码参数 + max_context）

启动时 verify_bundle() 重算每个文件的 sha256；有任何漂移或缺失直接拒绝启动，
彻底杜绝「权重是 v10/v11，板子或 demo 却还在读旧人设/旧门控」。
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .decoding import CALM_DECODE, INTERACTIVE_DECODE, LOGIC_JSON_DECODE


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            buf = fh.read(chunk_size)
            if not buf:
                break
            h.update(buf)
    return h.hexdigest()


def _artifact_entry(path: str | Path) -> dict[str, Any]:
    p = Path(path).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError(f"release artifact missing: {p}")
    return {
        "path": str(p),
        "size_bytes": p.stat().st_size,
        "sha256": sha256_file(p),
    }


@dataclass(frozen=True)
class ReleaseBundle:
    release_id: str
    created_at: str
    backend: str
    max_context: int
    artifacts: dict[str, dict[str, Any]]
    decode_config: dict[str, Any]
    bundle_path: Path | None = None

    def path_of(self, key: str) -> Path:
        raw = Path(self.artifacts[key]["path"])
        if raw.is_absolute() or self.bundle_path is None:
            return raw
        return (self.bundle_path.parent / raw).resolve()


def create_bundle(
    out_path: str | Path,
    *,
    release_id: str,
    backend: str,
    model_path: str | Path,
    tokenizer_path: str | Path,
    persona_intimate_path: str | Path,
    persona_daily_path: str | Path | None,
    safety_gate_path: str | Path,
    doll_gate_path: str | Path,
    max_context: int = 2048,
    max_history_turns: int = 3,
    extra_artifacts: dict[str, str | Path] | None = None,
) -> ReleaseBundle:
    artifacts: dict[str, dict[str, Any]] = {
        "model": _artifact_entry(model_path),
        "tokenizer": _artifact_entry(tokenizer_path),
        "persona_intimate": _artifact_entry(persona_intimate_path),
        "safety_gate": _artifact_entry(safety_gate_path),
        "doll_gate": _artifact_entry(doll_gate_path),
    }
    if persona_daily_path is not None:
        artifacts["persona_daily"] = _artifact_entry(persona_daily_path)
    if extra_artifacts:
        for k, v in extra_artifacts.items():
            artifacts[k] = _artifact_entry(v)

    decode_config = {
        "max_context": max_context,
        "max_history_turns": max_history_turns,
        "budget_ratio": 0.80,
        "profiles": {
            "calm": CALM_DECODE.to_dict(),
            "interactive": INTERACTIVE_DECODE.to_dict(),
            "logic_json": LOGIC_JSON_DECODE.to_dict(),
        },
    }
    payload = {
        "schema_version": "1.0",
        "release_id": release_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "backend": backend,
        "max_context": max_context,
        "artifacts": artifacts,
        "decode_config": decode_config,
    }
    out = Path(out_path).expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return ReleaseBundle(
        release_id=payload["release_id"],
        created_at=payload["created_at"],
        backend=backend,
        max_context=max_context,
        artifacts=artifacts,
        decode_config=decode_config,
        bundle_path=out,
    )


def verify_bundle(bundle_path: str | Path, *, verify_hashes: bool = True) -> ReleaseBundle:
    """校验 release.json 里所有绑定文件的 sha256，任何漂移都抛 RuntimeError。"""
    p = Path(bundle_path).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError(f"release bundle not found: {p}")
    data = json.loads(p.read_text(encoding="utf-8"))
    required_keys = ("model", "tokenizer", "persona_intimate", "safety_gate", "doll_gate")
    artifacts = data.get("artifacts") or {}
    errors: list[str] = []
    for key in required_keys:
        if key not in artifacts:
            errors.append(f"missing required artifact key: {key}")
    for key, meta in artifacts.items():
        raw_p = Path(meta["path"])
        ap = raw_p if raw_p.is_absolute() else (p.parent / raw_p).resolve()
        if not ap.is_file():
            errors.append(f"{key}: file missing ({ap})")
            continue
        if verify_hashes:
            actual = sha256_file(ap)
            expected = meta.get("sha256", "")
            if actual != expected:
                errors.append(
                    f"{key}: sha256 mismatch ({ap}) expected={expected[:12]} actual={actual[:12]}"
                )
    if errors:
        raise RuntimeError("Release bundle verification failed:\n  - " + "\n  - ".join(errors))
    return ReleaseBundle(
        release_id=str(data["release_id"]),
        created_at=str(data.get("created_at", "")),
        backend=str(data.get("backend", "unknown")),
        max_context=int(data.get("max_context", 2048)),
        artifacts=artifacts,
        decode_config=data.get("decode_config") or {},
        bundle_path=p,
    )

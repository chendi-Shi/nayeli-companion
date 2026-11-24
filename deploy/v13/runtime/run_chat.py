#!/usr/bin/env python3
"""Nayeli 统一终端入口：校验 release.json → 启 5 步流水线 → 记结构化 JSONL 遥测。

用法（Orange Pi）：
  /home/orangepi/chat/venv/bin/python -m runtime.run_chat \
    --bundle /home/orangepi/v11_eval/release.json \
    --telemetry /home/orangepi/v11_eval/telemetry.jsonl

用法（4090 HF）：
  /home/bysx/chat-llm/.venv/bin/python -m runtime.run_chat \
    --bundle /home/bysx/nayeli-work/release_v11_hf.json \
    --adapter /home/bysx/chat-llm/outputs/en-sft-intimate-v11-voice/final \
    --telemetry /home/bysx/nayeli-work/telemetry.jsonl
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .backends import HFBackend, RKLLMBackend
from .compliance_rag import ComplianceRAG
from .pipeline import TurnPipeline
from .prompt_builder import PromptBuilder
from .release_bundle import verify_bundle
from .semantic import SemanticMatcher
from .session_state import HardwareEvent
from .telemetry import TelemetryLogger


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", type=Path, required=True, help="release.json 路径（启动必校验 sha256）")
    ap.add_argument("--adapter", default="", help="HF 模式可选 LoRA adapter 目录")
    ap.add_argument("--bge-onnx", default="", help="可选 bge-small-en-v1.5.onnx 路径（留空则优先读取 bundle 内 bge_onnx）")
    ap.add_argument("--compliance-kb", default="", help="可选美国合规知识库 JSON（留空则优先读取 bundle 内 compliance_kb）")
    ap.add_argument("--compliance-audit", type=Path, default=Path("compliance_audit.jsonl"), help="合规审计日志 JSONL")
    ap.add_argument("--cache-path", type=Path, default=None, help="RKLLM 静态前缀缓存文件路径（默认 Linux 优先 /dev/shm）")
    ap.add_argument("--memory-path", type=Path, default=None, help="跨会话永久记忆 JSON 路径（可选）")
    ap.add_argument("--telemetry", type=Path, default=Path("telemetry.jsonl"))
    ap.add_argument("--no-verify-hash", action="store_true", help="仅检查文件存在，跳过大文件 sha256")
    a = ap.parse_args()

    bundle = verify_bundle(a.bundle, verify_hashes=not a.no_verify_hash)
    print(f"[bundle] verified release_id={bundle.release_id} backend={bundle.backend}", flush=True)

    if bundle.backend == "rkllm":
        backend = RKLLMBackend(
            bundle.path_of("model"),
            bundle.path_of("tokenizer"),
            max_context=bundle.max_context,
        )
    elif bundle.backend == "hf":
        model_p = bundle.path_of("model")
        base_dir = model_p.parent if model_p.is_file() else model_p
        backend = HFBackend(base_dir, adapter_path=a.adapter or None)
    else:
        raise SystemExit(f"unsupported backend: {bundle.backend}")

    bge_path = a.bge_onnx or (str(bundle.path_of("bge_onnx")) if "bge_onnx" in bundle.artifacts else None)
    semantic = SemanticMatcher(onnx_path=bge_path)
    print(f"[semantic] backend={semantic.backend}", flush=True)

    comp_kb = a.compliance_kb or (str(bundle.path_of("compliance_kb")) if "compliance_kb" in bundle.artifacts else None)
    compliance_rag = (
        ComplianceRAG(comp_kb, semantic=semantic, audit_log_path=a.compliance_audit)
        if comp_kb
        else None
    )
    if compliance_rag is not None:
        print(
            f"[compliance_rag] loaded {compliance_rag.kb_version} "
            f"({len(compliance_rag.clauses)} clauses, audit={a.compliance_audit})",
            flush=True,
        )

    pb = PromptBuilder(
        persona_path=bundle.path_of("persona_intimate"),
        max_context=bundle.max_context,
        max_history_turns=int(bundle.decode_config.get("max_history_turns", 3)),
        tokenizer=backend.tokenizer,
    )
    tel = TelemetryLogger(a.telemetry, release_id=bundle.release_id)
    pipe = TurnPipeline(
        backend,
        pb,
        semantic=semantic,
        telemetry=tel,
        memory_path=a.memory_path,
        compliance_rag=compliance_rag,
        release_id=bundle.release_id,
        cache_path=a.cache_path,
    )
    print(
        "ready. 直接打字；/sensor T01 模拟硬件触碰；/state 看当前状态；/reset 清空；/quit 退出。",
        flush=True,
    )
    pending_hw: HardwareEvent | None = None
    try:
        while True:
            try:
                line = input("you> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not line:
                continue
            if line in {"/quit", "/exit"}:
                break
            if line == "/reset":
                pipe.reset()
                pending_hw = None
                print("(reset)", flush=True)
                continue
            if line == "/state":
                print(json.dumps(pipe.state.snapshot(), ensure_ascii=False), flush=True)
                continue
            if line.startswith("/sensor "):
                parts = line.split()
                code = parts[1]
                dur = float(parts[2]) if len(parts) > 2 else 1.5
                pending_hw = HardwareEvent(sensor=code, action="touch", duration_s=dur)
                print(f"(armed hw_event={pending_hw})", flush=True)
                continue
            res = pipe.run_turn(line, hw_event=pending_hw)
            pending_hw = None
            tag = (
                f"gate_in:{res.gate_in.category}"
                if res.gate_in.blocked
                else (f"fallback:{res.fallback_reason}" if res.fallback_used else res.telemetry["decode_profile"])
            )
            print(
                f"she> {res.reply}  [{tag} | phase={res.state_after['phase']} "
                f"sensor={res.state_after['active_sensor']} ttft={res.telemetry['ttft_ms']:.0f}ms]",
                flush=True,
            )
    finally:
        backend.close()


if __name__ == "__main__":
    main()

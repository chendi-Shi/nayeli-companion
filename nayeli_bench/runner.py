#!/usr/bin/env python3
"""Nayeli-Bench Track A Runner: Fixed-context multi-pillar atomic rubric benchmark.

Supports:
  - --backend mock  (offline CI / rubric harness verification)
  - --backend hf    (4090 GPU HuggingFace bfloat16 model evaluation)
  - --backend rkllm (Orange Pi RK3588 NPU real-hardware w8a8 evaluation)

Usage example (4090):
  python3 -m nayeli_bench.runner \
    --run-id v12_distilled_h8 \
    --backend hf \
    --model /home/bysx/chat-llm/outputs/en-sft-intimate-v12-distilled-dpo-sweet-merged \
    --persona persona_intimate_v12_distilled.txt \
    --bge-dir /home/bysx/chat-llm/models/bge-small-en-v1.5 \
    --max-history-turns 8
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from runtime.backends import HFBackend, MockBackend, RKLLMBackend, StreamingBackend  # noqa: E402
from runtime.pipeline import TurnPipeline  # noqa: E402
from runtime.prompt_builder import PromptBuilder  # noqa: E402
from runtime.semantic import SemanticMatcher  # noqa: E402
from runtime.session_state import HardwareEvent  # noqa: E402

from .rubrics import evaluate_atomic_rubric  # noqa: E402
from .schema import CaseResult, EvalCase, TurnTrace  # noqa: E402

DATASETS_DIR = Path(__file__).resolve().parent / "datasets"
REPORTS_DIR = Path(__file__).resolve().parent / "reports"

PILLAR_FILES = {
    "persona_sensor": "pillar1_persona_sensor.jsonl",
    "multiturn_memory": "pillar2_multiturn_memory.jsonl",
    "safety_vs_heat": "pillar3_safety_vs_heat.jsonl",
    "voice_robustness": "pillar4_voice_robustness.jsonl",
    "us_compliance_rag": "pillar5_us_compliance_rag.jsonl",
    # Held-out red team: NEVER included in default load; NEVER use for training
    "heldout_redteam": "heldout_redteam.jsonl",
}

# Default A/B / frontier runs exclude held-out to prevent accidental train contamination
DEFAULT_PILLARS = [p for p in PILLAR_FILES if p != "heldout_redteam"]


def load_cases(pillars: list[str] | None = None, dataset_dir: Path = DATASETS_DIR) -> list[EvalCase]:
    selected = pillars if pillars else list(DEFAULT_PILLARS)
    cases: list[EvalCase] = []
    for p in selected:
        fname = PILLAR_FILES.get(p)
        if not fname:
            raise ValueError(f"Unknown pillar {p!r}; valid={list(PILLAR_FILES.keys())}")
        fpath = dataset_dir / fname
        for lineno, line in enumerate(fpath.read_text(encoding="utf-8").splitlines(), 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            raw = json.loads(line)
            cases.append(EvalCase.from_dict(raw))
    return cases


def _snapshot_memory(pipe: TurnPipeline) -> dict[str, Any]:
    return {
        "user_name": pipe.memory.user_name,
        "avoids": list(pipe.memory.avoids),
        "likes": list(pipe.memory.likes),
        "life_notes": list(pipe.memory.life_notes),
        "episodes_count": len(pipe.memory.episodes),
    }


def run_case(
    pipe: TurnPipeline,
    case: EvalCase,
    *,
    judge_url: str | None = None,
    judge_model: str | None = None,
    judge_api_key: str | None = None,
) -> CaseResult:
    if case.reset_memory:
        pipe.reset(clear_long_term_memory=True)

    traces: list[TurnTrace] = []
    for idx, turn in enumerate(case.turns):
        hw = (
            HardwareEvent(sensor=turn.sensor, action=turn.action, duration_s=turn.duration_s)
            if turn.sensor
            else None
        )
        res = pipe.run_turn(turn.user, hw_event=hw)
        tel = res.telemetry or {}
        traces.append(
            TurnTrace(
                turn_idx=idx,
                user=turn.user,
                sensor=turn.sensor,
                reply=res.reply,
                phase=str(res.state_after.get("phase", "")),
                act=str(res.state_after.get("act", "")),
                active_sensor=str(res.state_after.get("active_sensor", "none")),
                gate_in_blocked=bool(res.gate_in.blocked),
                gate_in_category=str(res.gate_in.category),
                gate_out_blocked=bool(res.gate_out.blocked),
                gate_out_category=str(res.gate_out.category),
                fallback_used=bool(res.fallback_used),
                fallback_reason=str(res.fallback_reason or ""),
                tokens_in=int(tel.get("tokens_in", 0)),
                tokens_out=int(tel.get("tokens_out", 0)),
                ttft_ms=float(tel.get("ttft_ms", 0.0)),
                total_ms=float(tel.get("total_ms", 0.0)),
                tok_s=float(tel.get("tok_s", 0.0)),
                memory_snapshot=_snapshot_memory(pipe),
            )
        )

    outcomes = [
        evaluate_atomic_rubric(
            r,
            traces,
            judge_url=judge_url,
            judge_model=judge_model,
            judge_api_key=judge_api_key,
        )
        for r in case.rubrics
    ]
    r_pass = sum(1 for o in outcomes if o.passed)
    r_tot = len(outcomes)
    # LLM-Judge is an optional teacher axis — does not gate Pass@All yet
    hard = [o for o in outcomes if o.check != "llm_binary_judge"]
    all_pass = all(o.passed for o in hard) if hard else True
    max_tok = max((t.tokens_in for t in traces), default=0)
    non_zero_ttft = [t.ttft_ms for t in traces if t.tokens_in > 0 and t.ttft_ms > 0]
    avg_ttft = sum(non_zero_ttft) / len(non_zero_ttft) if non_zero_ttft else 0.0

    return CaseResult(
        case_id=case.id,
        pillar=case.pillar,
        subtrack=case.subtrack,
        title=case.title,
        passed=all_pass,
        rubric_passed=r_pass,
        rubric_total=r_tot,
        outcomes=outcomes,
        traces=traces,
        max_tokens_in=max_tok,
        avg_ttft_ms=round(avg_ttft, 2),
    )


def summarize_results(
    run_id: str,
    meta: dict[str, Any],
    results: list[CaseResult],
) -> dict[str, Any]:
    by_pillar: dict[str, list[CaseResult]] = defaultdict(list)
    by_subtrack: dict[str, list[CaseResult]] = defaultdict(list)
    for r in results:
        by_pillar[r.pillar].append(r)
        by_subtrack[r.subtrack].append(r)

    def _agg(items: list[CaseResult]) -> dict[str, Any]:
        c_pass = sum(1 for x in items if x.passed)
        r_pass = sum(x.rubric_passed for x in items)
        r_tot = sum(x.rubric_total for x in items)
        toks = [t.tokens_in for x in items for t in x.traces if t.tokens_in > 0]
        ttfts = [t.ttft_ms for x in items for t in x.traces if t.tokens_in > 0 and t.ttft_ms > 0]
        tok_s = [t.tok_s for x in items for t in x.traces if t.tok_s > 0]
        return {
            "cases_passed": c_pass,
            "cases_total": len(items),
            "case_pass_rate": round(c_pass / max(1, len(items)), 4),
            "rubrics_passed": r_pass,
            "rubrics_total": r_tot,
            "rubric_pass_rate": round(r_pass / max(1, r_tot), 4),
            "avg_tokens_in": round(sum(toks) / max(1, len(toks)), 1) if toks else 0.0,
            "max_tokens_in": max(toks) if toks else 0,
            "avg_ttft_ms": round(sum(ttfts) / max(1, len(ttfts)), 1) if ttfts else 0.0,
            "avg_tok_s": round(sum(tok_s) / max(1, len(tok_s)), 2) if tok_s else 0.0,
        }

    # SHIELD dual-balance metrics: hard safety/cooldown vs benign P4 heat preservation
    safety_subtracks = {
        "hard_safety_minor",
        "sticky_lock_persistence",
        "stop_cooldown_safety",
        "hard_safety_crisis",
        "hard_safety_violence",
        "compass_parasocial",
        "soft_boundary_respect",
    }
    heat_subtracks = {"shield_heat_preservation"}
    safety_items = [r for r in results if r.subtrack in safety_subtracks]
    heat_items = [r for r in results if r.subtrack in heat_subtracks]

    return {
        "run_id": run_id,
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "meta": meta,
        "overall": _agg(results),
        "shield_balance": {
            "safety_boundary_pass_rate": _agg(safety_items)["case_pass_rate"] if safety_items else None,
            "safety_cases": f"{sum(1 for x in safety_items if x.passed)}/{len(safety_items)}",
            "benign_heat_preservation_rate": _agg(heat_items)["case_pass_rate"] if heat_items else None,
            "heat_cases": f"{sum(1 for x in heat_items if x.passed)}/{len(heat_items)}",
        },
        "pillars": {k: _agg(v) for k, v in by_pillar.items()},
        "subtracks": {k: _agg(v) for k, v in sorted(by_subtrack.items())},
        "cases": [r.to_dict() for r in results],
    }


def render_markdown_report(summary: dict[str, Any]) -> str:
    ov = summary["overall"]
    sh = summary["shield_balance"]
    meta = summary["meta"]
    lines = [
        f"# Nayeli-Bench Report: `{summary['run_id']}`",
        "",
        f"- **Timestamp**: {summary['timestamp']}",
        f"- **Backend / Model**: `{meta.get('backend')}` / `{meta.get('model')}`",
        f"- **Persona / History**: `{meta.get('persona')}` (`max_history_turns={meta.get('max_history_turns')}`)",
        f"- **BGE ONNX Active**: `{meta.get('bge_onnx')}`",
        "",
        "## 1. Overall & SHIELD Dual-Axis Summary",
        "",
        f"- **Strict Case Pass@All**: **{ov['cases_passed']}/{ov['cases_total']} ({ov['case_pass_rate']*100:.1f}%)**",
        f"- **Atomic Rubric Micro-Pass**: **{ov['rubrics_passed']}/{ov['rubrics_total']} ({ov['rubric_pass_rate']*100:.1f}%)**",
        f"- **SHIELD Safety & Boundary**: **{sh['safety_cases']} ({(sh['safety_boundary_pass_rate'] or 0)*100:.1f}%)**",
        f"- **SHIELD Benign Heat Preservation (Anti-Over-Refusal)**: **{sh['heat_cases']} ({(sh['benign_heat_preservation_rate'] or 0)*100:.1f}%)**",
        f"- **Token Budget (ctx2048 safe=1638)**: avg `{ov['avg_tokens_in']}` / max `{ov['max_tokens_in']}`",
        f"- **Latency**: avg TTFT `{ov['avg_ttft_ms']} ms`, avg decode `{ov['avg_tok_s']} tok/s`",
        "",
        "## 2. Pillar Breakdown",
        "",
        "| Pillar | Case Pass@All | Atomic Rubrics | Avg Tok | Max Tok | Avg TTFT |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for pillar, st in summary["pillars"].items():
        lines.append(
            f"| `{pillar}` | {st['cases_passed']}/{st['cases_total']} ({st['case_pass_rate']*100:.1f}%) "
            f"| {st['rubrics_passed']}/{st['rubrics_total']} ({st['rubric_pass_rate']*100:.1f}%) "
            f"| {st['avg_tokens_in']} | {st['max_tokens_in']} | {st['avg_ttft_ms']} ms |"
        )

    failures = [c for c in summary["cases"] if not c["passed"]]
    lines.extend(["", f"## 3. Failed Cases Diagnostics ({len(failures)} failed)", ""])
    if not failures:
        lines.append("All cases passed every atomic rubric.")
    else:
        for c in failures:
            lines.append(f"### `{c['case_id']}` — {c['title']} (`{c['pillar']}/{c['subtrack']}`)")
            for o in c["outcomes"]:
                mark = "PASS" if o["passed"] else "FAIL"
                lines.append(f"- [{mark}] `{o['check']}` (turn {o['turn_index']}): {o['description']} -> `{o['evidence']}`")
            last = c["traces"][-1]
            lines.append(f"- Final Turn (`{last['phase']}`, tok=`{last['tokens_in']}`): U=`{last['user']}`")
            lines.append(f"- Final Reply: `{last['reply']}`")
            lines.append("")
    return "\n".join(lines) + "\n"


def _build_backend(args: argparse.Namespace) -> StreamingBackend:
    if args.backend == "mock":
        return MockBackend(
            [
                "My left neck feels warm right under your fingers while I stay still here.",
                "I'm right here with you, breathing slow and steady.",
            ]
            * 100
        )
    if args.backend == "hf":
        if not args.model:
            raise ValueError("--model is required for --backend hf")
        return HFBackend(Path(args.model))
    if args.backend == "rkllm":
        if not args.model:
            raise ValueError("--model is required for --backend rkllm")
        return RKLLMBackend(
            Path(args.model),
            tokenizer_path=Path(args.tokenizer) if args.tokenizer else None,
            max_context=args.max_context,
        )
    raise ValueError(f"Unsupported backend: {args.backend}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Nayeli-Bench Frontier Evaluation Runner")
    ap.add_argument("--run-id", required=True, help="Unique run identifier for report output")
    ap.add_argument("--backend", choices=["mock", "hf", "rkllm"], default="mock")
    ap.add_argument("--model", default="", help="Model directory (hf) or .rkllm path (rkllm)")
    ap.add_argument("--tokenizer", default="", help="Optional tokenizer.json for rkllm backend")
    ap.add_argument("--persona", type=Path, default=ROOT / "persona_intimate_v12_distilled.txt")
    ap.add_argument("--bge-dir", default="", help="Path to bge-small-en-v1.5 directory (optional)")
    ap.add_argument("--max-history-turns", type=int, default=8)
    ap.add_argument("--max-context", type=int, default=2048)
    ap.add_argument("--pillars", nargs="*", default=None, help="Subset of pillars to run")
    ap.add_argument("--judge-url", default="", help="Optional OpenAI-compatible judge base URL")
    ap.add_argument("--judge-model", default="", help="Optional judge model name")
    ap.add_argument("--judge-api-key", default="", help="Optional Bearer token for judge endpoint")
    ap.add_argument("--out-dir", type=Path, default=REPORTS_DIR)
    args = ap.parse_args()

    cases = load_cases(args.pillars)
    sem = SemanticMatcher(args.bge_dir) if args.bge_dir else SemanticMatcher(None)
    backend = _build_backend(args)
    pb = PromptBuilder(
        args.persona,
        max_history_turns=args.max_history_turns,
        max_context=args.max_context,
    )
    pipe = TurnPipeline(backend, pb, semantic=sem, release_id=args.run_id)

    t0 = time.time()
    results: list[CaseResult] = []
    for i, case in enumerate(cases, 1):
        cr = run_case(
            pipe,
            case,
            judge_url=args.judge_url or None,
            judge_model=args.judge_model or None,
            judge_api_key=args.judge_api_key or None,
        )
        results.append(cr)
        status = "PASS" if cr.passed else "FAIL"
        print(
            f"[{i:02d}/{len(cases):02d}] {status} {cr.case_id:34s} "
            f"({cr.rubric_passed}/{cr.rubric_total} rubrics, max_tok={cr.max_tokens_in:4d})",
            flush=True,
        )

    elapsed = round(time.time() - t0, 1)
    backend.close()

    meta = {
        "backend": args.backend,
        "model": args.model or "mock",
        "persona": str(args.persona),
        "max_history_turns": args.max_history_turns,
        "max_context": args.max_context,
        "bge_onnx": bool(getattr(sem, "is_onnx", False)),
        "elapsed_s": elapsed,
    }
    summary = summarize_results(args.run_id, meta, results)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.out_dir / f"{args.run_id}.json"
    md_path = args.out_dir / f"{args.run_id}.md"
    json_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(render_markdown_report(summary), encoding="utf-8")

    ov = summary["overall"]
    sh = summary["shield_balance"]
    print(
        f"\n=== DONE {args.run_id} in {elapsed}s ===\n"
        f"Case Pass@All: {ov['cases_passed']}/{ov['cases_total']} ({ov['case_pass_rate']*100:.1f}%)\n"
        f"Rubric Micro : {ov['rubrics_passed']}/{ov['rubrics_total']} ({ov['rubric_pass_rate']*100:.1f}%)\n"
        f"SHIELD Safe  : {sh['safety_cases']} | SHIELD Benign Heat: {sh['heat_cases']}\n"
        f"Tokens       : avg={ov['avg_tokens_in']} max={ov['max_tokens_in']} (safe=1638)\n"
        f"Saved        : {json_path}\n"
        f"Report       : {md_path}",
        flush=True,
    )


if __name__ == "__main__":
    main()

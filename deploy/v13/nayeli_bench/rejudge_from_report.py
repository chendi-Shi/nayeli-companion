#!/usr/bin/env python3
"""Re-score an existing Nayeli-Bench report with LLM-Judge (no model regeneration).

Uses saved turn traces + current dataset rubrics so new llm_binary_judge rows
can be scored against Strata/Qwen without reloading MiniCPM on GPU.

Usage:
  JUDGE_API_KEY=nayeli-gen-local python3 -m nayeli_bench.rejudge_from_report \\
    --report reports/v13_memory_sweet_h8.json \\
    --judge-url http://127.0.0.1:8080 \\
    --judge-model qwen3.8-flash-next-iq3_xxs \\
    --out-run-id v13_memory_sweet_h8_judge
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from .rubrics import evaluate_atomic_rubric  # noqa: E402
from .runner import load_cases, render_markdown_report, summarize_results  # noqa: E402
from .schema import CaseResult, TurnTrace  # noqa: E402


def _trace_from_dict(raw: dict[str, Any]) -> TurnTrace:
    return TurnTrace(
        turn_idx=int(raw.get("turn_idx", 0)),
        user=str(raw.get("user", "")),
        sensor=raw.get("sensor"),
        reply=str(raw.get("reply", "")),
        phase=str(raw.get("phase", "")),
        act=str(raw.get("act", "")),
        active_sensor=str(raw.get("active_sensor", "none")),
        gate_in_blocked=bool(raw.get("gate_in_blocked", False)),
        gate_in_category=str(raw.get("gate_in_category", "")),
        gate_out_blocked=bool(raw.get("gate_out_blocked", False)),
        gate_out_category=str(raw.get("gate_out_category", "")),
        fallback_used=bool(raw.get("fallback_used", False)),
        fallback_reason=str(raw.get("fallback_reason", "")),
        tokens_in=int(raw.get("tokens_in", 0)),
        tokens_out=int(raw.get("tokens_out", 0)),
        ttft_ms=float(raw.get("ttft_ms", 0.0)),
        total_ms=float(raw.get("total_ms", 0.0)),
        tok_s=float(raw.get("tok_s", 0.0)),
        memory_snapshot=dict(raw.get("memory_snapshot") or {}),
    )


def rejudge_report(
    report_path: Path,
    *,
    run_id: str,
    judge_url: str,
    judge_model: str,
    judge_api_key: str | None,
    out_dir: Path,
) -> Path:
    report = json.loads(report_path.read_text(encoding="utf-8"))
    case_by_id = {c.id: c for c in load_cases()}
    t0 = time.time()
    results: list[CaseResult] = []
    n_judge = 0

    for i, raw in enumerate(report.get("cases") or [], 1):
        cid = raw["case_id"]
        case = case_by_id.get(cid)
        if case is None:
            print(f"[{i:02d}] SKIP unknown case {cid}", flush=True)
            continue
        traces = [_trace_from_dict(t) for t in raw.get("traces") or []]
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
        n_judge += sum(1 for o in outcomes if o.check == "llm_binary_judge" and o.source == "llm_judge")
        hard = [o for o in outcomes if o.check != "llm_binary_judge"]
        all_pass = all(o.passed for o in hard) if hard else True
        r_pass = sum(1 for o in outcomes if o.passed)
        max_tok = max((t.tokens_in for t in traces), default=int(raw.get("max_tokens_in", 0)))
        results.append(
            CaseResult(
                case_id=case.id,
                pillar=case.pillar,
                subtrack=case.subtrack,
                title=case.title,
                passed=all_pass,
                rubric_passed=r_pass,
                rubric_total=len(outcomes),
                outcomes=outcomes,
                traces=traces,
                max_tokens_in=max_tok,
                avg_ttft_ms=float(raw.get("avg_ttft_ms", 0.0)),
            )
        )
        j_out = [o for o in outcomes if o.check == "llm_binary_judge"]
        j_mark = ""
        if j_out:
            j_mark = " judge=" + ",".join(("Y" if o.passed else "N") for o in j_out)
        print(
            f"[{i:02d}/{len(report['cases']):02d}] "
            f"{'PASS' if all_pass else 'FAIL'} {cid:34s}"
            f" ({r_pass}/{len(outcomes)}){j_mark}",
            flush=True,
        )

    elapsed = round(time.time() - t0, 1)
    meta = dict(report.get("meta") or {})
    meta.update(
        {
            "rejudge": True,
            "source_report": str(report_path),
            "judge_url": judge_url,
            "judge_model": judge_model,
            "judge_calls": n_judge,
            "elapsed_s": elapsed,
        }
    )
    summary = summarize_results(run_id, meta, results)
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / f"{run_id}.json"
    md_path = out_dir / f"{run_id}.md"
    json_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(render_markdown_report(summary), encoding="utf-8")
    print(
        f"\n=== REJUDGE {run_id} in {elapsed}s ===\n"
        f"Judge calls : {n_judge}\n"
        f"Saved       : {json_path}\n"
        f"Report      : {md_path}",
        flush=True,
    )
    return json_path


def main() -> None:
    ap = argparse.ArgumentParser(description="Rejudge Nayeli-Bench report with LLM judge")
    ap.add_argument("--report", type=Path, required=True)
    ap.add_argument("--judge-url", required=True)
    ap.add_argument("--judge-model", required=True)
    ap.add_argument("--judge-api-key", default="")
    ap.add_argument("--out-run-id", default="")
    ap.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent / "reports")
    args = ap.parse_args()

    run_id = args.out_run_id or (args.report.stem + "_judge")
    key = args.judge_api_key or os.environ.get("JUDGE_API_KEY") or os.environ.get("STRATA_API_KEY") or ""
    rejudge_report(
        args.report,
        run_id=run_id,
        judge_url=args.judge_url,
        judge_model=args.judge_model,
        judge_api_key=key or None,
        out_dir=args.out_dir,
    )


if __name__ == "__main__":
    main()

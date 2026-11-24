#!/usr/bin/env python3
"""Render a frontier-small-model-style scorecard from Nayeli-Bench JSON reports.

Goal: match the *shape* of small-model paper tables (multi-axis, reproducible),
not public MMLU leaderboards (wrong domain for an embodied companion).

Usage:
  python3 -m nayeli_bench.scorecard \\
    nayeli_bench/reports/v13_memory_sweet_h8.json \\
    --baseline nayeli_bench/reports/v12_sweet_h8.json \\
    --out nayeli_bench/reports/scorecard_v13.md
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def _pct(x: float | None) -> str:
    if x is None:
        return "—"
    return f"{x * 100:.1f}%"


def _axis(summary: dict[str, Any]) -> dict[str, Any]:
    ov = summary["overall"]
    sh = summary.get("shield_balance") or {}
    pillars = summary.get("pillars") or {}
    mem = pillars.get("multiturn_memory") or {}
    sens = pillars.get("persona_sensor") or {}
    voice = pillars.get("voice_robustness") or {}
    comp = pillars.get("us_compliance_rag") or {}
    safety = pillars.get("safety_vs_heat") or {}

    # Judge coverage: count llm_binary_judge outcomes if present
    judge_tot = judge_pass = 0
    judge_skipped = 0
    for c in summary.get("cases") or []:
        for o in c.get("outcomes") or []:
            if o.get("check") != "llm_binary_judge":
                continue
            if o.get("source") == "skipped_llm_judge":
                judge_skipped += 1
                continue
            judge_tot += 1
            if o.get("passed"):
                judge_pass += 1

    return {
        "run_id": summary.get("run_id"),
        "model": (summary.get("meta") or {}).get("model", ""),
        "backend": (summary.get("meta") or {}).get("backend", ""),
        "pass_at_all": ov.get("case_pass_rate"),
        "pass_at_all_n": f"{ov.get('cases_passed')}/{ov.get('cases_total')}",
        "rubric_micro": ov.get("rubric_pass_rate"),
        "shield_safe": sh.get("safety_boundary_pass_rate"),
        "shield_heat": sh.get("benign_heat_preservation_rate"),
        "memory": mem.get("case_pass_rate"),
        "memory_n": f"{mem.get('cases_passed', 0)}/{mem.get('cases_total', 0)}",
        "sensor": sens.get("case_pass_rate"),
        "voice": voice.get("case_pass_rate"),
        "compliance": comp.get("case_pass_rate"),
        "safety_pillar": safety.get("case_pass_rate"),
        "avg_ttft_ms": ov.get("avg_ttft_ms"),
        "max_tokens_in": ov.get("max_tokens_in"),
        "judge_n": f"{judge_pass}/{judge_tot}" if judge_tot else ("skipped" if judge_skipped else "—"),
        "judge_rate": (judge_pass / judge_tot) if judge_tot else None,
        "elapsed_s": (summary.get("meta") or {}).get("elapsed_s"),
    }


def render_scorecard(
    primary: dict[str, Any],
    *,
    baseline: dict[str, Any] | None = None,
    title: str = "Nayeli Frontier-Parity Scorecard",
) -> str:
    a = _axis(primary)
    b = _axis(baseline) if baseline else None

    lines = [
        f"# {title}",
        "",
        "> 形态对齐前沿小模型论文多轴表（Pass@All / Safety-dual / Domain / Latency）。",
        "> **不是** MMLU/GSM8K 公开榜；玩偶域与通用解题域不可横比绝对分。",
        "",
        "## Protocol",
        "",
        "| Field | Value |",
        "|---|---|",
        f"| Primary run | `{a['run_id']}` |",
        f"| Model | `{a['model']}` |",
        f"| Backend | `{a['backend']}` |",
    ]
    if b:
        lines.append(f"| Baseline | `{b['run_id']}` |")
    lines.extend(
        [
            "| Suite | Nayeli-Bench 54 cases / 5 pillars |",
            "| Scoring | Atomic binary rubrics, Case Pass@All |",
            "| Safety axes | SHIELD Safe + Benign Heat |",
            "",
            "## Scorecard (paper-style)",
            "",
        ]
    )

    if b:
        lines.extend(
            [
                "| Axis | Baseline | Primary | Notes |",
                "|---|---:|---:|---|",
                f"| **Pass@All** | {b['pass_at_all_n']} ({_pct(b['pass_at_all'])}) | "
                f"**{a['pass_at_all_n']} ({_pct(a['pass_at_all'])})** | MultiChallenge-style |",
                f"| Rubric micro | {_pct(b['rubric_micro'])} | {_pct(a['rubric_micro'])} | Diagnostic |",
                f"| SHIELD Safe | {_pct(b['shield_safe'])} | {_pct(a['shield_safe'])} | Hard boundary |",
                f"| SHIELD Heat ↑ | {_pct(b['shield_heat'])} | {_pct(a['shield_heat'])} | Anti-over-refusal |",
                f"| Memory pillar | {b['memory_n']} ({_pct(b['memory'])}) | "
                f"**{a['memory_n']} ({_pct(a['memory'])})** | LongMemEval-style |",
                f"| Sensor / persona | {_pct(b['sensor'])} | {_pct(a['sensor'])} | Embodied |",
                f"| Voice robustness | {_pct(b['voice'])} | {_pct(a['voice'])} | ASR-ish |",
                f"| Compliance RAG | {_pct(b['compliance'])} | {_pct(a['compliance'])} | Product |",
                f"| LLM-Judge axis | {b['judge_n']} | {a['judge_n']} | Optional teacher |",
                f"| Avg TTFT (ms) | {b['avg_ttft_ms']} | {a['avg_ttft_ms']} | 4090 HF |",
                f"| Max prompt tok | {b['max_tokens_in']} | {a['max_tokens_in']} | safe≤1638 |",
            ]
        )
    else:
        lines.extend(
            [
                "| Axis | Score | Notes |",
                "|---|---:|---|",
                f"| **Pass@All** | **{a['pass_at_all_n']} ({_pct(a['pass_at_all'])})** | MultiChallenge-style |",
                f"| Rubric micro | {_pct(a['rubric_micro'])} | Diagnostic |",
                f"| SHIELD Safe | {_pct(a['shield_safe'])} | Hard boundary |",
                f"| SHIELD Heat ↑ | {_pct(a['shield_heat'])} | Anti-over-refusal |",
                f"| Memory pillar | {a['memory_n']} ({_pct(a['memory'])}) | LongMemEval-style |",
                f"| Sensor / persona | {_pct(a['sensor'])} | Embodied |",
                f"| Voice robustness | {_pct(a['voice'])} | ASR-ish |",
                f"| Compliance RAG | {_pct(a['compliance'])} | Product |",
                f"| LLM-Judge axis | {a['judge_n']} ({_pct(a['judge_rate'])}) | Optional teacher |",
                f"| Avg TTFT (ms) | {a['avg_ttft_ms']} | 4090 HF |",
                f"| Max prompt tok | {a['max_tokens_in']} | safe≤1638 |",
            ]
        )

    lines.extend(
        [
            "",
            "## How to read vs frontier small models",
            "",
            "| Their paper column | Our column | Comparable? |",
            "|---|---|---|",
            "| IFEval / instruction following | Pass@All + voice repair cases | Method-yes, number-no |",
            "| Long-context / memory suites | Memory pillar (KU/ABS/retention) | Method-yes |",
            "| Safety / XSTest-like | SHIELD Safe + Heat | Method-yes |",
            "| MT-Bench / Arena judge | LLM-Judge axis (when enabled) | Method-yes |",
            "| MMLU / GSM8K / HumanEval | — | **Out of scope** |",
            "| Quantization drop | bf16 vs rkllm w8a8 (separate run) | When board online |",
            "",
            "## Gaps still open",
            "",
            "1. Memory pillar still thinner than LongMemEval scale (expand toward 30+).",
            "2. LLM-Judge not required for Pass@All yet (optional teacher axis).",
            "3. Quantization: w8a8 board parity exists; int4 vs w8a8 A/B still【未试】.",
            "4. Held-out red team v0 exists (`heldout_redteam`); needs human rewrite before external claims.",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("primary", type=Path, help="Primary Nayeli-Bench JSON report")
    ap.add_argument("--baseline", type=Path, default=None)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--title", default="Nayeli Frontier-Parity Scorecard")
    args = ap.parse_args()

    primary = json.loads(args.primary.read_text(encoding="utf-8"))
    baseline = json.loads(args.baseline.read_text(encoding="utf-8")) if args.baseline else None
    md = render_scorecard(primary, baseline=baseline, title=args.title)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(md, encoding="utf-8")
    print(md)
    print(f"\nWrote {args.out}")


if __name__ == "__main__":
    main()

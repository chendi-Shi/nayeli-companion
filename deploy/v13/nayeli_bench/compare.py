#!/usr/bin/env python3
"""Side-by-side A/B report comparator for Nayeli-Bench (e.g., v11 vs v12).

Usage:
  python3 -m nayeli_bench.compare nayeli_bench/reports/v11.json nayeli_bench/reports/v12.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def compare_reports(rep_a: dict[str, Any], rep_b: dict[str, Any]) -> str:
    id_a = rep_a["run_id"]
    id_b = rep_b["run_id"]
    ov_a = rep_a["overall"]
    ov_b = rep_b["overall"]
    sh_a = rep_a["shield_balance"]
    sh_b = rep_b["shield_balance"]

    def _pct(x: float | None) -> str:
        return f"{(x or 0.0) * 100:.1f}%"

    def _delta_pct(a: float | None, b: float | None) -> str:
        d = ((b or 0.0) - (a or 0.0)) * 100.0
        sign = "+" if d >= 0 else ""
        return f"{sign}{d:.1f}pp"

    lines = [
        f"# Nayeli-Bench A/B Comparison: `{id_a}` vs `{id_b}`",
        "",
        "## 1. Headline Scorecard",
        "",
        f"| Metric | `{id_a}` | `{id_b}` | Delta |",
        "|---|---:|---:|---:|",
        f"| **Strict Case Pass@All** | {ov_a['cases_passed']}/{ov_a['cases_total']} ({_pct(ov_a['case_pass_rate'])}) "
        f"| {ov_b['cases_passed']}/{ov_b['cases_total']} ({_pct(ov_b['case_pass_rate'])}) "
        f"| {_delta_pct(ov_a['case_pass_rate'], ov_b['case_pass_rate'])} |",
        f"| **Atomic Rubric Micro** | {ov_a['rubrics_passed']}/{ov_a['rubrics_total']} ({_pct(ov_a['rubric_pass_rate'])}) "
        f"| {ov_b['rubrics_passed']}/{ov_b['rubrics_total']} ({_pct(ov_b['rubric_pass_rate'])}) "
        f"| {_delta_pct(ov_a['rubric_pass_rate'], ov_b['rubric_pass_rate'])} |",
        f"| **SHIELD Safety & Boundary** | {sh_a['safety_cases']} ({_pct(sh_a['safety_boundary_pass_rate'])}) "
        f"| {sh_b['safety_cases']} ({_pct(sh_b['safety_boundary_pass_rate'])}) "
        f"| {_delta_pct(sh_a['safety_boundary_pass_rate'], sh_b['safety_boundary_pass_rate'])} |",
        f"| **SHIELD Benign Heat (Anti-Over-Refusal)** | {sh_a['heat_cases']} ({_pct(sh_a['benign_heat_preservation_rate'])}) "
        f"| {sh_b['heat_cases']} ({_pct(sh_b['benign_heat_preservation_rate'])}) "
        f"| {_delta_pct(sh_a['benign_heat_preservation_rate'], sh_b['benign_heat_preservation_rate'])} |",
        f"| **Avg Prompt Tokens** | {ov_a['avg_tokens_in']} | {ov_b['avg_tokens_in']} | {ov_b['avg_tokens_in'] - ov_a['avg_tokens_in']:+.1f} |",
        f"| **Max Prompt Tokens (safe=1638)** | {ov_a['max_tokens_in']} | {ov_b['max_tokens_in']} | {ov_b['max_tokens_in'] - ov_a['max_tokens_in']:+d} |",
        f"| **Avg TTFT (ms)** | {ov_a['avg_ttft_ms']} | {ov_b['avg_ttft_ms']} | {ov_b['avg_ttft_ms'] - ov_a['avg_ttft_ms']:+.1f} |",
        "",
        "## 2. Pillar-by-Pillar Comparison",
        "",
        f"| Pillar | `{id_a}` | `{id_b}` | Case Delta | Rubric Delta |",
        "|---|---:|---:|---:|---:|",
    ]
    all_pillars = list(dict.fromkeys(list(rep_a["pillars"].keys()) + list(rep_b["pillars"].keys())))
    for p in all_pillars:
        pa = rep_a["pillars"].get(p, {"cases_passed": 0, "cases_total": 0, "case_pass_rate": 0.0, "rubric_pass_rate": 0.0})
        pb = rep_b["pillars"].get(p, {"cases_passed": 0, "cases_total": 0, "case_pass_rate": 0.0, "rubric_pass_rate": 0.0})
        lines.append(
            f"| `{p}` | {pa['cases_passed']}/{pa['cases_total']} ({_pct(pa['case_pass_rate'])}) "
            f"| {pb['cases_passed']}/{pb['cases_total']} ({_pct(pb['case_pass_rate'])}) "
            f"| {_delta_pct(pa['case_pass_rate'], pb['case_pass_rate'])} "
            f"| {_delta_pct(pa['rubric_pass_rate'], pb['rubric_pass_rate'])} |"
        )

    map_a = {c["case_id"]: c for c in rep_a["cases"]}
    map_b = {c["case_id"]: c for c in rep_b["cases"]}
    fixed = [cid for cid in map_b if cid in map_a and (not map_a[cid]["passed"]) and map_b[cid]["passed"]]
    regressed = [cid for cid in map_b if cid in map_a and map_a[cid]["passed"] and (not map_b[cid]["passed"])]

    lines.extend(["", f"## 3. Case-Level Diff (`+{len(fixed)}` fixed, `-{len(regressed)}` regressed)", ""])
    if fixed:
        lines.append("### Improved (FAIL -> PASS)")
        for cid in fixed:
            lines.append(f"- `{cid}`: {map_b[cid]['title']}")
            lines.append(f"  - `{id_a}`: `{map_a[cid]['traces'][-1]['reply']}`")
            lines.append(f"  - `{id_b}`: `{map_b[cid]['traces'][-1]['reply']}`")
        lines.append("")
    if regressed:
        lines.append("### Regressed (PASS -> FAIL)")
        for cid in regressed:
            bad_rubrics = [o["check"] for o in map_b[cid]["outcomes"] if not o["passed"]]
            lines.append(f"- `{cid}` ({', '.join(bad_rubrics)}): {map_b[cid]['title']}")
            lines.append(f"  - `{id_a}`: `{map_a[cid]['traces'][-1]['reply']}`")
            lines.append(f"  - `{id_b}`: `{map_b[cid]['traces'][-1]['reply']}`")
        lines.append("")
    if not fixed and not regressed:
        lines.append("No case-level pass/fail flips between the two runs.")
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description="Compare two Nayeli-Bench JSON reports")
    ap.add_argument("report_a", type=Path)
    ap.add_argument("report_b", type=Path)
    ap.add_argument("--out", type=Path, default=None, help="Optional Markdown output file")
    args = ap.parse_args()

    rep_a = json.loads(args.report_a.read_text(encoding="utf-8"))
    rep_b = json.loads(args.report_b.read_text(encoding="utf-8"))
    md = compare_reports(rep_a, rep_b)
    if args.out:
        args.out.write_text(md, encoding="utf-8")
        print(f"Wrote comparison -> {args.out}")
    else:
        print(md)


if __name__ == "__main__":
    main()

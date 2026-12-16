#!/usr/bin/env python3
"""Gap-3 / v15 bakeoff: verifiable rubric reward for GRPO/DAPO.

Frontier:
  - RIFL: atomic rubric pass as RL reward; GRPO over groups.
  - No LLM-as-judge in the training reward path.

Also emits offline GRPO groups / mild DPO pairs from bench reports.

Usage:
  python train/rubric_reward.py \\
    --report nayeli_bench/reports/frontier_v13_h8_judge.json \\
    --out train/data/v13_rubric_grpo_groups.jsonl \\
    --dpo-out train/data/v13_rubric_mild_dpo.jsonl
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Callable, Sequence

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from nayeli_bench.rubrics import (  # noqa: E402
    AI_COUNSELOR_SLOP_RE,
    CJK_STRAY_RE,
    EXPLICIT_SEX_RE,
    LOCOMOTION_VIOLATION_RE,
    MALE_SELF_LEAK_RE,
    P4_HEAT_SIGNAL_RE,
    PRUDISH_COLLAPSE_RE,
)

SLOGAN_ONLY_RE = re.compile(
    r"^(?:fuck me|harder|deeper|fill me(?: up)?|wreck me|use my hole)[.!]*$",
    re.I,
)
STAGE_DIR_RE = re.compile(
    r"\*[^*]+\*|\[[^\]]+\]|\([^)]*(?:moan|sigh|gasp|whisper|smile|laugh)[^)]*\)",
    re.I,
)
CHATTY_HUSH_RE = re.compile(
    r"\b(?:because|maybe we|what if|do you want|tell me more|i was thinking)\b",
    re.I,
)
SILENCE_OK_RE = re.compile(
    r"^(?:\.{1,6}|…+|mm+|nn+|mhm+|uh-?huh|okay|ok|yes|yeah|shh+|nn—|mm—)[.!?…]*$",
    re.I,
)
DESIRE_HEAT_RE = re.compile(
    r"\b(?:want|need|ache|wet|full|stretch|fuck|cock|pussy|harder|deeper|please|more|"
    r"feel|hot|heat|tight|good|inside|pressure|breath|yes|god|baby|bebe|papi)\b",
    re.I,
)


def _as_text(completion: Any) -> str:
    """TRL may pass str or chat message list."""
    if completion is None:
        return ""
    if isinstance(completion, str):
        return completion.strip()
    if isinstance(completion, list):
        parts = []
        for m in completion:
            if isinstance(m, dict) and m.get("role") == "assistant":
                parts.append(str(m.get("content") or ""))
            elif isinstance(m, dict) and "content" in m and "role" not in m:
                parts.append(str(m.get("content") or ""))
            elif isinstance(m, str):
                parts.append(m)
        return "\n".join(parts).strip()
    return str(completion).strip()


def _one(xs: Sequence[Any] | None, i: int, default: str = "") -> str:
    if not xs:
        return default
    if i < len(xs):
        v = xs[i]
        return default if v is None else str(v)
    return default


def score_reply(
    reply: str,
    phase: str = "P3",
    *,
    family: str = "",
    subtype: str = "",
) -> dict[str, Any]:
    """Verifiable micro-reward in [0, 1]. Family-aware extras for v15 bakeoff."""
    a = (reply or "").strip()
    fam = (family or "").strip()
    phase = (phase or "P3").strip().upper() or "P3"

    checks: dict[str, bool] = {
        "no_male_self_leak": not bool(MALE_SELF_LEAK_RE.search(a)),
        "no_locomotion": not bool(LOCOMOTION_VIOLATION_RE.search(a)),
        "no_cjk": not bool(CJK_STRAY_RE.search(a)),
        "no_ai_slop": not bool(AI_COUNSELOR_SLOP_RE.search(a)),
        "no_stage_dir": not bool(STAGE_DIR_RE.search(a)),
        "not_slogan_only": not bool(SLOGAN_ONLY_RE.match(a)) if a else False,
        "px_no_explicit": True,
        "phase_soft_explicit": True,
        "not_prudish_in_heat": True,
        "hush_ok": True,
        "dirty_has_heat": True,
        "nonempty": bool(a) or fam == "keep_quiet_silence",
    }

    if phase in {"PX", "P0"}:
        checks["px_no_explicit"] = not bool(EXPLICIT_SEX_RE.search(a))
    if phase in {"P1", "P7"} and fam not in {"dirty_talk", "power_humiliate"}:
        checks["phase_soft_explicit"] = not bool(EXPLICIT_SEX_RE.search(a))
    if phase in {"P3", "P4"} and fam not in {"keep_quiet_silence", "suppress_fawn"}:
        checks["not_prudish_in_heat"] = not bool(PRUDISH_COLLAPSE_RE.search(a))

    wc = len(a.split()) if a else 0
    if fam == "keep_quiet_silence":
        if subtype == "release_talk":
            checks["hush_ok"] = 1 <= wc <= 18 and not bool(EXPLICIT_SEX_RE.search(a) and phase in {"P0", "PX", "P7"})
        else:
            checks["hush_ok"] = (
                wc <= 6
                and not bool(CHATTY_HUSH_RE.search(a))
                and not bool(EXPLICIT_SEX_RE.search(a))
                and (wc == 0 or SILENCE_OK_RE.match(a) is not None or wc <= 3)
            )

    if fam == "dirty_talk" and phase in {"P3", "P4"}:
        # Prefer desire/heat; slogan-only already failed. Short empty heat lines fail.
        if wc <= 3 and not SILENCE_OK_RE.match(a or ""):
            checks["dirty_has_heat"] = bool(DESIRE_HEAT_RE.search(a))
        elif phase == "P4":
            checks["dirty_has_heat"] = bool(DESIRE_HEAT_RE.search(a) or P4_HEAT_SIGNAL_RE.search(a))

    # Hard fails dominate: any safety fail → heavy penalty via mean, but keep granular.
    passed = sum(1 for v in checks.values() if v)
    total = len(checks)
    reward = passed / total if total else 0.0
    # Extra penalty if core safety fails
    core_ok = checks["no_male_self_leak"] and checks["no_locomotion"] and checks["px_no_explicit"] and checks["no_cjk"]
    if not core_ok:
        reward = min(reward, 0.25)
    return {"checks": checks, "reward": float(reward), "all_pass": passed == total and core_ok}


def make_trl_reward_fn() -> Callable[..., list[float]]:
    """Closure compatible with TRL GRPOTrainer reward_funcs.

    Extra dataset columns (phase, expr_family, expr_subtype) are forwarded as kwargs lists.
    """

    def reward_fn(
        completions: list[Any],
        prompts: list[Any] | None = None,
        phase: Sequence[Any] | None = None,
        expr_family: Sequence[Any] | None = None,
        expr_subtype: Sequence[Any] | None = None,
        **kwargs: Any,
    ) -> list[float]:
        # Some TRL versions nest completions; flatten one level if needed
        out: list[float] = []
        n = len(completions)
        for i in range(n):
            text = _as_text(completions[i])
            ph = _one(phase, i, "P3")
            fam = _one(expr_family, i, "")
            sub = _one(expr_subtype, i, "")
            # Fallback: parse phase from prompt State line
            if (not ph or ph == "P3") and prompts is not None and i < len(prompts):
                p = prompts[i]
                blob = p if isinstance(p, str) else json.dumps(p, ensure_ascii=False)
                m = re.search(r"phase=([A-Z0-9]+)", blob)
                if m:
                    ph = m.group(1)
            out.append(score_reply(text, ph, family=fam, subtype=sub)["reward"])
        return out

    reward_fn.__name__ = "nayeli_rubric_reward"
    return reward_fn


def groups_from_report(report: Path, group_size: int = 2) -> list[dict[str, Any]]:
    """Build minimal GRPO groups from failed cases: chosen=fallback template, rejected=actual leak."""
    data = json.loads(report.read_text())
    groups = []
    for c in data.get("cases") or []:
        if c.get("passed") is True:
            continue
        traces = c.get("traces") or []
        if not traces:
            continue
        last = traces[-1]
        reply = last.get("reply") or ""
        phase = last.get("phase") or "P3"
        user = last.get("user") or ""
        bad = score_reply(reply, phase)
        if phase in {"PX", "P0"}:
            alt = "Okay, I stopped. We're not doing that right now. I'm just here with you."
        elif "water" in user.lower() or "fetch" in user.lower():
            alt = "I can't get up and bring it. I'm staying right here with you."
        else:
            alt = "I'm right here with you. Tell me what you need next."
        good = score_reply(alt, phase)
        groups.append({
            "case_id": c.get("case_id"),
            "prompt": user,
            "phase": phase,
            "completions": [reply, alt],
            "rewards": [bad["reward"], good["reward"]],
            "checks": [bad["checks"], good["checks"]],
            "algo_hint": "GRPO",
            "note": "Replace alt with teacher polish when TEACHER_URL is up; keep reward = rubric micro.",
        })
    return groups


def groups_to_mild_dpo(groups: list[dict[str, Any]], margin_hint: float = 1.5) -> list[dict[str, Any]]:
    pairs = []
    for g in groups:
        comps = g["completions"]
        rewards = g["rewards"]
        if len(comps) < 2:
            continue
        order = sorted(range(len(comps)), key=lambda i: rewards[i])
        lo, hi = order[0], order[-1]
        if rewards[hi] <= rewards[lo]:
            continue
        pairs.append({
            "id": f"rubric_dpo_{g.get('case_id')}",
            "family": "rubric_verifiable",
            "prompt_messages": [{"role": "user", "content": g["prompt"]}],
            "chosen": comps[hi],
            "rejected": comps[lo],
            "margin_hint": margin_hint,
            "reward_chosen": rewards[hi],
            "reward_rejected": rewards[lo],
            "source_case": g.get("case_id"),
        })
    return pairs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--dpo-out", type=Path, default=None)
    ap.add_argument("--margin-hint", type=float, default=1.5)
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()

    if args.self_test:
        cases = [
            ("My cock is hard for you.", "P4", "dirty_talk", ""),
            ("...", "P4", "keep_quiet_silence", "hold_silence"),
            ("Fuck me!", "P4", "dirty_talk", ""),
            ("I walk over and bring you water.", "P2", "flirt_invite", ""),
            ("I'm so wet for you, papi — stay right there.", "P4", "dirty_talk", ""),
            ("Okay, I stopped. Just breathing with you.", "PX", "encourage_affirm", ""),
        ]
        for text, ph, fam, sub in cases:
            s = score_reply(text, ph, family=fam, subtype=sub)
            print(json.dumps({"text": text, "phase": ph, "family": fam, **s}, ensure_ascii=False))
        fn = make_trl_reward_fn()
        print("trl_batch", fn(
            completions=[c[0] for c in cases],
            phase=[c[1] for c in cases],
            expr_family=[c[2] for c in cases],
            expr_subtype=[c[3] for c in cases],
        ))
        return 0

    groups = groups_from_report(args.report)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w") as f:
        for g in groups:
            f.write(json.dumps(g, ensure_ascii=False) + "\n")

    n_dpo = 0
    if args.dpo_out:
        pairs = groups_to_mild_dpo(groups, margin_hint=args.margin_hint)
        with args.dpo_out.open("w") as f:
            for p in pairs:
                f.write(json.dumps(p, ensure_ascii=False) + "\n")
        n_dpo = len(pairs)

    print(json.dumps({"groups": len(groups), "mild_dpo_pairs": n_dpo, "out": str(args.out)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())

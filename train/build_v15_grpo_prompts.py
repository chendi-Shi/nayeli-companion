#!/usr/bin/env python3
"""Build GRPO/DAPO prompt pool for v15 bakeoff from SFT mix (+ optional failure seeds).

Each row:
  prompt: chat messages up to (and including) the last user turn
  phase / expr_family / expr_subtype: forwarded to TRL reward kwargs
"""
from __future__ import annotations

import argparse
import json
import random
import re
from collections import Counter
from pathlib import Path
from typing import Any


STATE_PHASE_RE = re.compile(r"phase=([A-Z0-9]+)")


def strip_to_prompt(messages: list[dict[str, Any]]) -> list[dict[str, str]] | None:
    """Keep system + turns through last user (drop trailing assistant)."""
    if not messages:
        return None
    out: list[dict[str, str]] = []
    last_user_i = -1
    for i, m in enumerate(messages):
        role = m.get("role")
        if role not in {"system", "user", "assistant"}:
            continue
        content = str(m.get("content") or "")
        if role == "assistant" and i == len(messages) - 1:
            break
        out.append({"role": str(role), "content": content})
        if role == "user":
            last_user_i = len(out) - 1
    if last_user_i < 0:
        return None
    # Drop any assistant after last user (shouldn't remain)
    while out and out[-1]["role"] == "assistant":
        out.pop()
    if not out or out[-1]["role"] != "user":
        return None
    return out


def phase_of(meta: dict[str, Any], prompt: list[dict[str, str]]) -> str:
    ph = str(meta.get("phase") or "").strip()
    if ph:
        return ph
    for m in reversed(prompt):
        if m["role"] == "user":
            hit = STATE_PHASE_RE.search(m["content"])
            if hit:
                return hit.group(1)
    return "P3"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mix", required=True, help="SFT mix jsonl (v12+v15)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--max", type=int, default=1600, help="max prompts to keep")
    ap.add_argument("--per-family", type=int, default=180)
    ap.add_argument("--seed", type=int, default=15)
    ap.add_argument("--v15-only", action="store_true", help="only rows with expr_family")
    args = ap.parse_args()

    rng = random.Random(args.seed)
    mix_path = Path(args.mix).expanduser()
    rows = [json.loads(l) for l in mix_path.read_text(encoding="utf-8").splitlines() if l.strip()]

    by_fam: dict[str, list[dict[str, Any]]] = {}
    skipped = 0
    for r in rows:
        meta = r.get("meta") or {}
        fam = str(meta.get("expr_family") or "")
        if args.v15_only and not fam:
            skipped += 1
            continue
        if str(meta.get("train_role") or "gold") == "contrast":
            skipped += 1
            continue
        prompt = strip_to_prompt(r.get("messages") or [])
        if not prompt:
            skipped += 1
            continue
        key = fam or "v12_anchor"
        by_fam.setdefault(key, []).append({
            "prompt": prompt,
            "phase": phase_of(meta, prompt),
            "expr_family": fam,
            "expr_subtype": str(meta.get("expr_subtype") or ""),
            "mix_source": str(meta.get("mix_source") or meta.get("source") or ""),
            "id": f"{key}:{len(by_fam.get(key, []))}",
        })

    picked: list[dict[str, Any]] = []
    fam_counts: Counter[str] = Counter()
    for fam, lst in by_fam.items():
        rng.shuffle(lst)
        take = lst[: args.per_family]
        picked.extend(take)
        fam_counts[fam] = len(take)

    rng.shuffle(picked)
    if len(picked) > args.max:
        picked = picked[: args.max]

    out = Path(args.out).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as fh:
        for row in picked:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    report = out.with_suffix(".md")
    lines = [
        "# v15 GRPO prompt pool",
        "",
        f"- mix: `{mix_path}`",
        f"- out: `{out}` → **{len(picked)}**",
        f"- skipped: {skipped}",
        f"- per_family_cap: {args.per_family}",
        "",
        "## Family counts",
        "",
    ]
    for k, n in fam_counts.most_common():
        lines.append(f"- `{k}`: {n}")
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"[prompts] wrote {len(picked)} -> {out}", flush=True)
    print(f"[report] {report}", flush=True)


if __name__ == "__main__":
    main()

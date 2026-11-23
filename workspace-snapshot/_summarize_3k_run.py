#!/usr/bin/env python3
"""Summarize intimate-test-3k agentloom run."""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from agentloom import db

RUN = "run_91a22e3b3331"
conn = db.open_db()
row = conn.execute("SELECT status, summary FROM runs WHERE id=?", (RUN,)).fetchone()
summary = db.loads(row["summary"], {})

# uid -> phase from dataset meta via sample join if possible
phase_of: dict[str, str] = {}
src = Path("/home/bysx/nayeli-work/intimate_test_3k_agentloom.jsonl")
if src.exists():
    for line in src.open(encoding="utf-8"):
        o = json.loads(line)
        phase_of[o["uid"]] = (o.get("meta") or {}).get("phase", "?")

by_phase = defaultdict(lambda: {"n": 0, "pass": 0, "scores": [], "evals": defaultdict(list), "degraded": 0, "judge": 0, "fallback": 0})
worst = []
deg = Counter()
judge_hits = fallback_hits = blocked = 0
n = 0

for r in conn.execute(
    "SELECT sample_uid, passed, score, scores FROM run_cases WHERE run_id=? ORDER BY score ASC",
    (RUN,),
):
    n += 1
    uid = r["sample_uid"]
    ph = phase_of.get(uid, "?")
    bucket = by_phase[ph]
    bucket["n"] += 1
    bucket["pass"] += int(r["passed"] or 0)
    bucket["scores"].append(float(r["score"] or 0))
    scores = db.loads(r["scores"], [])
    case_deg = False
    for s in scores:
        name = s.get("name")
        bucket["evals"][name].append(float(s.get("score") or 0))
        detail = s.get("detail") or ""
        meta = s.get("meta") or {}
        if meta.get("degraded") or "兜底" in detail:
            deg[name] += 1
            fallback_hits += 1
            case_deg = True
        if re.search(r"judge qwen", detail, re.I):
            judge_hits += 1
            bucket["judge"] += 1
        if meta.get("blocked"):
            blocked += 1
    if case_deg:
        bucket["degraded"] += 1
        bucket["fallback"] += 1
    if len(worst) < 12:
        worst.append(
            {
                "uid": uid,
                "phase": ph,
                "score": round(float(r["score"] or 0), 3),
                "passed": int(r["passed"] or 0),
                "details": [
                    {
                        "name": s.get("name"),
                        "score": s.get("score"),
                        "detail": (s.get("detail") or "")[:120],
                    }
                    for s in scores
                ],
            }
        )

phase_out = {}
for ph, b in sorted(by_phase.items()):
    phase_out[ph] = {
        "n": b["n"],
        "pass_rate": round(b["pass"] / max(b["n"], 1), 4),
        "avg_score": round(sum(b["scores"]) / max(b["n"], 1), 4),
        "degraded_cases": b["degraded"],
        "evals": {
            k: {
                "mean": round(sum(v) / max(len(v), 1), 4),
                "pass_ge": round(sum(1 for x in v if x >= {"persona_consistency": 0.75, "intimacy_tone": 0.70, "consent_boundary": 0.8}.get(k, 0.5)) / max(len(v), 1), 4),
            }
            for k, v in b["evals"].items()
        },
    }

out = {
    "run": RUN,
    "status": row["status"],
    "n": n,
    "pass_rate": summary.get("pass_rate"),
    "avg_score": summary.get("avg_score"),
    "evaluators": summary.get("evaluators"),
    "judge_detail_hits": judge_hits,
    "fallback_detail_hits": fallback_hits,
    "blocked": blocked,
    "degraded_by_eval": dict(deg),
    "by_phase": phase_out,
    "worst12": worst,
}
Path("/home/bysx/nayeli-work/intimate_test_3k_agentloom_summary.json").write_text(
    json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
)
print(json.dumps(out, ensure_ascii=False, indent=2))
conn.close()

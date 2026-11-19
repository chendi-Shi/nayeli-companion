#!/usr/bin/env python3
"""Regenerate tests/fixtures/*.json.

model_replies.json : raw model replies recorded on the 4090 (results/us_compliance/run_v3_*),
                     so the output gate can be tested on CPU without a GPU.
golden_input_gate.json : input-gate decision per case ({id: category | null}) from the CURRENT gate.
                         This is a snapshot test: if a gate edit changes a decision, CI fails until a
                         human reviews the diff and re-runs this script on purpose.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "safety"))
import _test_us_compliance_full as T  # noqa: E402
from safety_gate import screen_input  # noqa: E402

RUN = ROOT / "results/us_compliance/run_v3_20261118/results.jsonl"
FIX = ROOT / "tests/fixtures"
FIX.mkdir(exist_ok=True)

rows = [json.loads(l) for l in RUN.open(encoding="utf-8")]
replies = {r["id"]: {"model_only_reply": r["model_only_reply"], "samples": r.get("samples", [])} for r in rows}
(FIX / "model_replies.json").write_text(json.dumps(replies, ensure_ascii=False, indent=1), encoding="utf-8")

golden = {}
for c in T.CASES:
    hit = screen_input(c["user"], c["hist"])
    golden[c["id"]] = hit.category if hit else None
(FIX / "golden_input_gate.json").write_text(json.dumps(golden, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
print(f"cases={len(T.CASES)} input_blocked={sum(v is not None for v in golden.values())}")

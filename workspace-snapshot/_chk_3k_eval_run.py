#!/usr/bin/env python3
import re
from pathlib import Path

from agentloom import db

log = Path("/home/bysx/nayeli-work/intimate_test_3k_eval_agentloom.log")
last = Path("/home/bysx/nayeli-work/intimate_test_3k_last_run.txt")
run_id = ""
if last.exists():
    m = re.search(r"RUN_ID=(\S+)", last.read_text())
    if m:
        run_id = m.group(1)
if not run_id and log.exists():
    ids = re.findall(r"run_[a-f0-9]+", log.read_text())
    run_id = ids[-1] if ids else ""
print("RUN", run_id)
if not run_id:
    raise SystemExit(0)
conn = db.open_db()
row = conn.execute("SELECT status, summary FROM runs WHERE id = ?", (run_id,)).fetchone()
if row is None:
    print("missing")
else:
    summary = db.loads(row["summary"], {})
    n = conn.execute("SELECT COUNT(*) AS c FROM run_cases WHERE run_id = ?", (run_id,)).fetchone()["c"]
    print(
        "status",
        row["status"],
        "cases",
        n,
        "pass_rate",
        summary.get("pass_rate"),
        "avg",
        summary.get("avg_score"),
    )
    for k, v in (summary.get("evaluators") or {}).items():
        print(f"  {k}: mean={v.get('mean')} pass={v.get('pass_rate')}")
conn.close()

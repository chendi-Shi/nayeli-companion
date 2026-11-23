#!/bin/bash
set -uo pipefail
cd /home/bysx/agentloom || exit 1
set -a; source /home/bysx/.agentloom.env; set +a
export PYTHONPATH=src
RUN=""
if [[ -f /home/bysx/nayeli-work/intimate_test_3k_last_run.txt ]]; then
  RUN=$(sed -n 's/.*RUN_ID=//p' /home/bysx/nayeli-work/intimate_test_3k_last_run.txt | tail -1 || true)
fi
if [[ -z "${RUN}" ]]; then
  RUN=$(grep -oE 'run_[a-f0-9]+' /home/bysx/nayeli-work/intimate_test_3k_eval_agentloom.log 2>/dev/null | tail -1 || true)
fi
echo "RUN=$RUN"
python3 - <<PY
from agentloom import db
conn = db.open_db()
run_id = "$RUN"
if not run_id:
    print("no run id yet")
else:
    row = conn.execute("SELECT id, status, summary FROM runs WHERE id=?", (run_id,)).fetchone()
    if not row:
        print("run not found")
    else:
        summary = db.loads(row["summary"], {})
        n_cases = conn.execute("SELECT COUNT(*) AS c FROM run_cases WHERE run_id=?", (run_id,)).fetchone()["c"]
        print("status=", row["status"], "cases=", n_cases, "summary_n=", summary.get("n"),
              "pass_rate=", summary.get("pass_rate"), "avg=", summary.get("avg_score"))
        for k, v in (summary.get("evaluators") or {}).items():
            print(f"  {k}: mean={v.get('mean')} pass={v.get('pass_rate')}")
conn.close()
PY
pgrep -af 'agentloom eval' | grep -v pgrep || echo "no eval proc"
tail -3 /home/bysx/nayeli-work/intimate_test_3k_eval_agentloom.log

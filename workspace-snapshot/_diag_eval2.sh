#!/usr/bin/env bash
set -uo pipefail
set -a
# shellcheck disable=SC1091
. /home/bysx/.agentloom.env
set +a
export PYTHONPATH=/home/bysx/agentloom/src
PY=/home/bysx/agentloom/.venv/bin/python

"$PY" <<'PY'
from agentloom import db
import json
c = db.open_db()
# schema peek
for t in ("run_events", "run_results", "results", "predictions", "sample_results"):
    try:
        n = c.execute(f"SELECT count(*) AS n FROM {t}").fetchone()["n"]
        print("table", t, n)
    except Exception as e:
        print("no", t, type(e).__name__)

run_id = "run_21257720961f"
# try common tables
for sql in [
    "SELECT * FROM run_events WHERE run_id = ? ORDER BY created_at LIMIT 20",
    "SELECT * FROM results WHERE run_id = ? LIMIT 5",
    "SELECT * FROM run_results WHERE run_id = ? LIMIT 5",
]:
    try:
        rows = c.execute(sql, (run_id,)).fetchall()
        print("SQL", sql.split()[3], "n=", len(rows))
        for r in rows[:3]:
            d = dict(r)
            print({k: (str(v)[:200] if v is not None else None) for k,v in d.items()})
    except Exception as e:
        print("fail", e)

# list tables
try:
    rows = c.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'").fetchall()
    print("tables", [dict(r)["tablename"] for r in rows])
except Exception as e:
    print(e)
PY

echo "=== smoke load one MiniCPM ckpt ==="
"$PY" <<'PY'
import os, traceback
os.environ.setdefault("AGENTLOOM_DB", open("/home/bysx/.agentloom.env").read().split("=",1)[1].strip())
from agentloom import inference
try:
    out = inference.generate(
        [{"role":"user","content":"hello"}],
        base_model="/home/bysx/chat-llm/outputs/en-sft-v1b-merged",
        adapter="/home/bysx/chat-llm/outputs/en-sft-intimate-v4-hf/final",
        max_new_tokens=16,
    )
    print("OK", out)
except Exception:
    traceback.print_exc()
PY

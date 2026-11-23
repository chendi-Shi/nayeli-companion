#!/usr/bin/env bash
set -euo pipefail
set -a
# shellcheck disable=SC1091
. /home/bysx/.agentloom.env
set +a
export PYTHONPATH=/home/bysx/agentloom/src
AL=/home/bysx/agentloom/.venv/bin/agentloom
"$AL" checkpoints 2>&1 | head -12
/home/bysx/agentloom/.venv/bin/python <<'PY'
from agentloom import db
c = db.open_db()
for cid in ("ckpt_9a7086dcd018", "ckpt_030ec755fbb7"):
    row = c.execute("SELECT id, params, train_samples, note FROM checkpoints WHERE id = ?", (cid,)).fetchone()
    print(dict(row) if row else {"missing": cid})
print("runs", c.execute("SELECT count(*) AS n FROM runs").fetchone()["n"])
print("suites:")
for s in c.execute("SELECT slug, name FROM suites ORDER BY slug"):
    print(" ", dict(s))
# how many evals per ckpt
for cid in ("ckpt_9a7086dcd018", "ckpt_030ec755fbb7"):
    n = c.execute(
        "SELECT count(*) AS n FROM runs WHERE target_config LIKE ?",
        (f"%{cid}%",),
    ).fetchone()["n"]
    print(f"evals for {cid}: {n}")
PY

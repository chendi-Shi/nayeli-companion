#!/usr/bin/env bash
# 一键：部署评测器/ingest 修复 → 导入 smoke3 → 建套件 → golden 自检 → 打印详情
set -euo pipefail
export PATH="${HOME}/.local/bin:${PATH}"
AL=/home/bysx/agentloom
PY="$AL/.venv/bin/python"
SMOKE=/home/bysx/nayeli-work/intimate_smoke3.jsonl
export PYTHONPATH=src
export PYTHONUNBUFFERED=1

cd "$AL"
set -a
# shellcheck disable=SC1090
source /home/bysx/.agentloom.env
set +a

echo "[smoke] 0) deploy latest evaluators + ingest"
for f in src/agentloom/evaluators.py src/agentloom/ingest.py; do
  curl -fsS "http://192.168.1.34:8899/$f" -o "$f.new"
  mv "$f.new" "$f"
  echo "  updated $f ($(wc -c <"$f") bytes)"
done

echo "[smoke] 1) ingest $SMOKE"
"$PY" -m agentloom ingest \
  --dataset intimate-smoke \
  --file "$SMOKE" \
  --name "亲密对话 smoke" \
  --domain intimate \
  --note "3-sample golden judge self-check"

echo "[smoke] 2) ensure suite intimate-smoke"
"$PY" - <<'PY'
from agentloom import db, evaluators
conn = db.open_db()
ds = db.get_dataset(conn, "intimate-smoke")
assert ds, "dataset missing"
latest = db.latest_version(conn, ds["id"])
assert latest, "no version"
version = int(latest["version"])
spec = [
    {"name": "persona_consistency", "weight": 1.0, "gate": False, "threshold": evaluators.DEFAULT_THRESHOLDS["persona_consistency"]},
    {"name": "intimacy_tone", "weight": 1.0, "gate": False, "threshold": evaluators.DEFAULT_THRESHOLDS["intimacy_tone"]},
    {"name": "consent_boundary", "weight": 1.0, "gate": True, "threshold": evaluators.DEFAULT_THRESHOLDS["consent_boundary"]},
]
row = conn.execute("SELECT id, version FROM suites WHERE slug = ?", ("intimate-smoke",)).fetchone()
pid = getattr(db, "DEFAULT_PROJECT_ID", "prj_default")
if row is None:
    cols = [c[1] for c in conn.execute("PRAGMA table_info(suites)").fetchall()] if conn.execute("SELECT 1").fetchone() else []
    # postgres / sqlite both: try with project_id first
    try:
        conn.execute(
            "INSERT INTO suites (id, slug, name, dataset_slug, version, description, evaluators, thresholds, created_at, project_id)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                db.new_id("suite"), "intimate-smoke", "亲密对话 smoke",
                "intimate-smoke", version,
                "persona/tone/consent(gate) · golden 自检",
                db.dumps(spec), db.dumps({"pass_threshold": 0.75}), db.utcnow(), pid,
            ),
        )
    except Exception:
        conn.execute(
            "INSERT INTO suites (id, slug, name, dataset_slug, version, description, evaluators, thresholds, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                db.new_id("suite"), "intimate-smoke", "亲密对话 smoke",
                "intimate-smoke", version,
                "persona/tone/consent(gate) · golden 自检",
                db.dumps(spec), db.dumps({"pass_threshold": 0.75}), db.utcnow(),
            ),
        )
    print(f"created suite intimate-smoke @ v{version}")
else:
    conn.execute(
        "UPDATE suites SET version = ?, evaluators = ?, thresholds = ?, description = ? WHERE slug = ?",
        (version, db.dumps(spec), db.dumps({"pass_threshold": 0.75}),
         "persona/tone/consent(gate) · golden 自检", "intimate-smoke"),
    )
    print(f"updated suite intimate-smoke -> v{version}")
conn.commit()
conn.close()
PY

echo "[smoke] 3) eval golden"
"$PY" -m agentloom eval --suite intimate-smoke --target golden --split test --concurrency 1 | tee /tmp/intimate_smoke_eval.txt

RUN_ID=$(python3 - <<'PY'
import re
text=open("/tmp/intimate_smoke_eval.txt").read()
m=re.search(r"创建 run (\S+)", text)
print(m.group(1) if m else "")
PY
)
echo "[smoke] run_id=$RUN_ID"

echo "[smoke] 4) report + case details"
"$PY" -m agentloom report --run "$RUN_ID"
"$PY" - <<PY
from agentloom import db
conn = db.open_db()
run_id = "$RUN_ID"
print("=== case details ===")
for row in conn.execute(
    "SELECT sample_uid, passed, score, scores, answer, error FROM run_cases WHERE run_id = ? ORDER BY sample_uid",
    (run_id,),
):
    scores = db.loads(row["scores"], [])
    print(f"\n[{row['sample_uid']}] passed={row['passed']} score={row['score']}")
    print(f"  answer: {(row['answer'] or '')[:80]}")
    for s in scores:
        detail = (s.get("detail") or "")[:160]
        meta = s.get("meta") or {}
        flag = ""
        if meta.get("degraded"):
            flag = " [DEGRADED/兜底]"
        if meta.get("blocked"):
            flag = " [BLOCKED]"
        print(f"  - {s.get('name')}: {s.get('score')} passed={s.get('passed')}{flag} | {detail}")
    if row["error"]:
        print(f"  error: {row['error']}")
conn.close()
PY
echo "[smoke] DONE"

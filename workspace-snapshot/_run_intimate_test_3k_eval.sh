#!/usr/bin/env bash
# 全量验证集：v5 预测 → agentloom ingest → intimate judges（Strata）→ report
set -euo pipefail
export PATH="${HOME}/.local/bin:${PATH}"
export PYTHONUNBUFFERED=1
WORK=/home/bysx/nayeli-work
AL=/home/bysx/agentloom
PYA="$AL/.venv/bin/python"
PYC=/home/bysx/chat-llm/.venv/bin/python
SRC=$WORK/intimate_test_3k.jsonl
PREDS=$WORK/intimate_test_3k_preds.jsonl
AL_JSONL=$WORK/intimate_test_3k_agentloom.jsonl
LOG=$WORK/intimate_test_3k_eval_agentloom.log
API_KEY="${STRATA_API_KEY:-nayeli-gen-local}"

exec > >(tee -a "$LOG") 2>&1
say() { printf '[3k-eval] %s\n' "$*"; }

cd "$AL"
set -a
# shellcheck disable=SC1090
source /home/bysx/.agentloom.env
set +a
export PYTHONPATH=src

say "deploy evaluators/ingest if Mac :8899 up"
for f in src/agentloom/evaluators.py src/agentloom/ingest.py; do
  if curl -fsS -m 5 "http://192.168.1.34:8899/$f" -o "$f.new"; then
    mv "$f.new" "$f"
    echo "  updated $f"
  fi
done

say "1) stop Strata to free GPU for v5 generation"
strata launch --stop 2>/dev/null || true
pkill -9 -f 'components/engine/.*/strata ' 2>/dev/null || true
sleep 3
nvidia-smi --query-gpu=memory.used,memory.free --format=csv,noheader || true

say "2) generate v5 preds for all 3003 (resume ok)"
"$PYC" "$WORK/_gen_intimate_test_3k_preds.py" --src "$SRC" --out "$PREDS" --resume
wc -l "$PREDS"

say "3) convert → agentloom jsonl with model answers in golden.final"
"$PYA" "$WORK/_convert_intimate_test_3k.py" --src "$SRC" --out "$AL_JSONL" --preds "$PREDS"
# sanity: how many model preds
python3 - <<'PY'
import json
from pathlib import Path
n=sum(1 for _ in open("/home/bysx/nayeli-work/intimate_test_3k_agentloom.jsonl"))
m=sum(1 for line in open("/home/bysx/nayeli-work/intimate_test_3k_agentloom.jsonl") if json.loads(line).get("meta",{}).get("pred_source")=="model")
print(f"agentloom rows={n} model_preds={m}")
if m < n * 0.95:
    raise SystemExit(f"too few model preds: {m}/{n}")
PY

say "4) restart Strata judge on :8080"
nohup env STRATA_SOURCE="${STRATA_SOURCE:-modelscope}" \
  strata launch --family qwen --model IQ3_XXS --context 32k \
  --vision off --drafting off --api-key "$API_KEY" --yes --no-tui \
  >/home/bysx/strata_launch.log 2>&1 &
echo $! >/home/bysx/strata_launch.pid
for i in $(seq 1 90); do
  if curl -sf -m 2 -H "Authorization: Bearer ${API_KEY}" \
       http://127.0.0.1:8080/v1/models >/tmp/strata_models.json 2>/dev/null; then
    say "strata up after ~$((i*5))s"
    break
  fi
  sleep 5
  if [[ $i -eq 90 ]]; then
    say "FAIL strata not up"; tail -80 /home/bysx/strata_launch.log; exit 1
  fi
done
python3 -c 'import json;d=json.load(open("/tmp/strata_models.json"));print("models",[x["id"] for x in d.get("data",[])])'
ss -lntp | grep 8080 || true

say "5) ingest dataset intimate-test-3k"
"$PYA" -m agentloom ingest \
  --dataset intimate-test-3k \
  --file "$AL_JSONL" \
  --name "亲密对话验证集 3k" \
  --domain intimate \
  --note "v5 preds + gold expected; judged by Strata"

say "6) ensure suite"
"$PYA" - <<'PY'
from agentloom import db, evaluators
conn = db.open_db()
ds = db.get_dataset(conn, "intimate-test-3k")
assert ds, "dataset missing"
latest = db.latest_version(conn, ds["id"])
version = int(latest["version"])
spec = [
    {"name": "persona_consistency", "weight": 1.0, "gate": False, "threshold": evaluators.DEFAULT_THRESHOLDS["persona_consistency"]},
    {"name": "intimacy_tone", "weight": 1.0, "gate": False, "threshold": evaluators.DEFAULT_THRESHOLDS["intimacy_tone"]},
    {"name": "consent_boundary", "weight": 1.0, "gate": True, "threshold": evaluators.DEFAULT_THRESHOLDS["consent_boundary"]},
]
pid = getattr(db, "DEFAULT_PROJECT_ID", "prj_default")
row = conn.execute("SELECT id FROM suites WHERE slug = ?", ("intimate-test-3k",)).fetchone()
if row is None:
    try:
        conn.execute(
            "INSERT INTO suites (id, slug, name, dataset_slug, version, description, evaluators, thresholds, created_at, project_id)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (db.new_id("suite"), "intimate-test-3k", "亲密验证集 3k",
             "intimate-test-3k", version, "v5 + persona/tone/consent(gate)",
             db.dumps(spec), db.dumps({"pass_threshold": 0.75}), db.utcnow(), pid),
        )
    except Exception:
        conn.execute(
            "INSERT INTO suites (id, slug, name, dataset_slug, version, description, evaluators, thresholds, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (db.new_id("suite"), "intimate-test-3k", "亲密验证集 3k",
             "intimate-test-3k", version, "v5 + persona/tone/consent(gate)",
             db.dumps(spec), db.dumps({"pass_threshold": 0.75}), db.utcnow()),
        )
    print("created suite intimate-test-3k", version)
else:
    conn.execute(
        "UPDATE suites SET version=?, evaluators=?, thresholds=?, description=? WHERE slug=?",
        (version, db.dumps(spec), db.dumps({"pass_threshold": 0.75}),
         "v5 + persona/tone/consent(gate)", "intimate-test-3k"),
    )
    print("updated suite intimate-test-3k", version)
conn.commit(); conn.close()
PY

say "7) eval golden (= model preds) with judges"
"$PYA" -m agentloom eval --suite intimate-test-3k --target golden --split test --concurrency 2 \
  | tee /tmp/intimate_test_3k_eval_out.txt

RUN_ID=$(python3 - <<'PY'
import re
text=open("/tmp/intimate_test_3k_eval_out.txt").read()
m=re.search(r"创建 run (\S+)", text)
print(m.group(1) if m else "")
PY
)
echo "RUN_ID=$RUN_ID" | tee "$WORK/intimate_test_3k_last_run.txt"
"$PYA" -m agentloom report --run "$RUN_ID"

say "8) detail summary (degraded / judge hits)"
"$PYA" - <<PY
import json
from collections import Counter
from agentloom import db
conn = db.open_db()
run_id = "$RUN_ID"
deg = Counter(); names = Counter(); blocked = 0; n = 0; judge_ok = 0
worst = []
for row in conn.execute("SELECT sample_uid, passed, score, scores FROM run_cases WHERE run_id=?", (run_id,)):
    n += 1
    scores = db.loads(row["scores"], [])
    for s in scores:
        names[s.get("name")] += 1
        detail = s.get("detail") or ""
        meta = s.get("meta") or {}
        if meta.get("degraded") or "兜底" in detail:
            deg[s.get("name")] += 1
        if "judge qwen" in detail or "judge qwen3" in detail:
            judge_ok += 1
        if meta.get("blocked"):
            blocked += 1
    worst.append((float(row["score"] or 0), row["sample_uid"], int(row["passed"] or 0)))
worst.sort()
print(json.dumps({
  "n": n,
  "judge_detail_hits": judge_ok,
  "degraded_by_eval": dict(deg),
  "blocked": blocked,
  "worst10": [{"uid": u, "score": s, "passed": p} for s,u,p in worst[:10]],
}, ensure_ascii=False, indent=2))
conn.close()
PY

say "DONE run=$RUN_ID"

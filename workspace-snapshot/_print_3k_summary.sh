#!/bin/bash
cd /home/bysx/agentloom
set -a; source /home/bysx/.agentloom.env; set +a
export PYTHONPATH=src
.venv/bin/python /home/bysx/nayeli-work/_summarize_3k_run.py \
  > /tmp/sum3k_full.json
.venv/bin/python - <<'PY'
import json
d=json.load(open("/tmp/sum3k_full.json"))
keep={k:d[k] for k in ["run","n","pass_rate","avg_score","evaluators","judge_detail_hits","fallback_detail_hits","blocked","degraded_by_eval","by_phase"]}
print(json.dumps(keep, ensure_ascii=False, indent=2))
print("---worst5---")
print(json.dumps(d["worst12"][:5], ensure_ascii=False, indent=2))
PY

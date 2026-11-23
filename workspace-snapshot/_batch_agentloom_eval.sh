#!/usr/bin/env bash
# 登记日常 + 床上 adapter → agentloom BFCL 评测 → 排名
set -euo pipefail
set -a
# shellcheck disable=SC1091
. /home/bysx/.agentloom.env
set +a
export PYTHONPATH=/home/bysx/agentloom/src
export PYTHONUNBUFFERED=1

AL=/home/bysx/agentloom/.venv/bin/agentloom
PY=/home/bysx/agentloom/.venv/bin/python
SUITE="${SUITE:-bfcl-simple-python}"
SPLIT="${SPLIT:-test}"
LIMIT="${LIMIT:-0}"   # 0 = 全量
OUT_DIR=/home/bysx/nayeli-work/agentloom_rank
MAP="$OUT_DIR/ckpt_map.tsv"
RANK="$OUT_DIR/rank_${SUITE}.md"
LOG="$OUT_DIR/batch_eval.log"
mkdir -p "$OUT_DIR"

exec > >(tee -a "$LOG") 2>&1
say() { printf '[batch-eval] %s\n' "$*"; }

# name | kind(adapter|merged|base) | path | base_model
CATALOG="$OUT_DIR/catalog.tsv"
cat > "$CATALOG" <<'EOF'
base-v1b-merged	merged	/home/bysx/chat-llm/outputs/en-sft-v1b-merged	
daily-v1c	adapter	/home/bysx/chat-llm/outputs/en-sft-v1c/final	/home/bysx/chat-llm/models/MiniCPM5-1B
daily-v1c-merged	merged	/home/bysx/chat-llm/outputs/en-sft-v1c-merged	
daily-v1d	adapter	/home/bysx/chat-llm/outputs/en-sft-v1d/final	/home/bysx/chat-llm/outputs/en-sft-v1b-merged
daily-v1d-merged	merged	/home/bysx/chat-llm/outputs/en-sft-v1d-merged	
daily-v2	adapter	/home/bysx/chat-llm/outputs/en-sft-daily-v2/final	/home/bysx/chat-llm/outputs/en-sft-v1b-merged
daily-v2-sft	adapter	/home/bysx/chat-llm/outputs/en-sft-v2/final	/home/bysx/chat-llm/models/MiniCPM5-1B
daily-v2-merged	merged	/home/bysx/chat-llm/outputs/en-sft-v2-merged	
daily-v3	adapter	/home/bysx/chat-llm/outputs/en-sft-v3/final	/home/bysx/chat-llm/models/MiniCPM5-1B
daily-v3-merged	merged	/home/bysx/chat-llm/outputs/en-sft-v3-merged	
daily-orpo	adapter	/home/bysx/chat-llm/outputs/en-orpo/final	/home/bysx/chat-llm/outputs/en-sft-v1b-merged
daily-dpo-human	adapter	/home/bysx/chat-llm/outputs/en-dpo-human/final	/home/bysx/chat-llm/outputs/en-sft-v1b-merged
daily-dpo-contrast	adapter	/home/bysx/chat-llm/outputs/en-dpo-contrast/final	/home/bysx/chat-llm/outputs/en-sft-v1b-merged
intimate-v1	adapter	/home/bysx/chat-llm/outputs/en-sft-intimate-v1/final	/home/bysx/chat-llm/outputs/en-sft-v1b-merged
intimate-v2	adapter	/home/bysx/chat-llm/outputs/en-sft-intimate-v2/final	/home/bysx/chat-llm/outputs/en-sft-v1b-merged
intimate-v3	adapter	/home/bysx/chat-llm/outputs/en-sft-intimate-v3/final	/home/bysx/chat-llm/outputs/en-sft-v1b-merged
intimate-v4-agentloom	adapter	/home/bysx/chat-llm/outputs/en-sft-intimate-v4-agentloom/final	/home/bysx/chat-llm/outputs/en-sft-v1b-merged
intimate-v4-hf	adapter	/home/bysx/chat-llm/outputs/en-sft-intimate-v4-hf/final	/home/bysx/chat-llm/outputs/en-sft-v1b-merged
EOF

# kill stuck single-ckpt waiter
pkill -f '_eval_ckpt_after_hf.sh' 2>/dev/null || true
sleep 1

: > "$MAP"
say "register / resolve checkpoints"

while IFS=$'\t' read -r name kind path base; do
  [[ -z "$name" || "$name" =~ ^# ]] && continue
  if [[ "$kind" == "adapter" ]]; then
    if [[ ! -d "$path" ]]; then
      say "SKIP missing adapter $name $path"
      continue
    fi
    # reuse existing ckpt with same adapter_path
    existing=$("$PY" - <<PY
from agentloom import db
c=db.open_db()
row=c.execute("SELECT id FROM checkpoints WHERE adapter_path = ? ORDER BY created_at DESC LIMIT 1", ("$path",)).fetchone()
print(row["id"] if row else "")
PY
)
    if [[ -n "$existing" ]]; then
      ckpt="$existing"
      say "reuse $name -> $ckpt"
    else
      b="$base"
      if [[ -z "$b" ]]; then
        b=$("$PY" -c "import json;print(json.load(open('$path/adapter_config.json')).get('base_model_name_or_path',''))")
      fi
      params=0 samples=0 steps=0 loss=""
      meta_dir=$(dirname "$path")
      if [[ -f "$meta_dir/train_meta.json" ]]; then
        read -r params samples steps loss < <("$PY" - <<PY
import json
m=json.load(open("$meta_dir/train_meta.json"))
print(int(m.get("trainable_params") or 0), int(m.get("samples") or 0), int(m.get("steps") or 0), m.get("last_loss") if m.get("last_loss") is not None else "")
PY
)
      fi
      JOB=$("$AL" train register --name "$name" --base-model "$b" --note "batch rank $name")
      fin_args=(--id "$JOB" --adapter-dir "$path" --train-samples "$samples" --trainable-params "$params" --steps "$steps" --note "batch rank $name")
      if [[ -n "$loss" ]]; then fin_args+=(--loss "$loss"); fi
      out=$("$AL" train finish "${fin_args[@]}")
      ckpt=$(echo "$out" | sed -n 's/.*checkpoint=\(ckpt_[a-z0-9]*\).*/\1/p' | head -1)
      say "registered $name job=$JOB ckpt=$ckpt"
    fi
    echo -e "$name\tcheckpoint\t$ckpt\t$path" >> "$MAP"
  else
    # merged / base: eval with --base-model
    if [[ ! -d "$path" ]]; then
      say "SKIP missing merged $name $path"
      continue
    fi
    echo -e "$name\tbase_model\t$path\t$path" >> "$MAP"
    say "base/merged $name -> $path"
  fi
done < "$CATALOG"

say "catalog ready ($(wc -l < "$MAP") entries); start evals suite=$SUITE split=$SPLIT limit=$LIMIT"

EVAL_ARGS=(--suite "$SUITE" --target local --split "$SPLIT")
if [[ "$LIMIT" != "0" ]]; then
  EVAL_ARGS+=(--limit "$LIMIT")
fi

while IFS=$'\t' read -r name mode ref path; do
  say "EVAL $name ($mode=$ref)"
  if [[ "$mode" == "checkpoint" ]]; then
    # skip if already has completed run for this ckpt+suite
    # 仅跳过「真正跑通推理」的 run（tokens_in>0）；tokenizer 挂掉的 failed 会重跑
    has=$("$PY" - <<PY
from agentloom import db
import json
c=db.open_db()
n=0
for r in c.execute("SELECT status, target_config, summary FROM runs WHERE suite_slug=? AND target='local'", ("$SUITE",)):
    tc=r["target_config"] or ""
    if "$ref" not in str(tc):
        continue
    s=r["summary"] or {}
    if isinstance(s, str):
        try: s=json.loads(s)
        except Exception: s={}
    if int(s.get("tokens_in") or 0) > 0:
        n+=1
print(n)
PY
)
    if [[ "$has" != "0" && "${FORCE_REEVAL:-0}" != "1" ]]; then
      say "skip $name already evaluated ($has good runs)"
      continue
    fi
    "$AL" eval "${EVAL_ARGS[@]}" --checkpoint "$ref" || say "FAIL eval $name"
  else
    has=$("$PY" - <<PY
from agentloom import db
import json
c=db.open_db()
n=0
for r in c.execute("SELECT status, target_config, summary FROM runs WHERE suite_slug=? AND target='local'", ("$SUITE",)):
    tc=r["target_config"] or ""
    if "$ref" not in str(tc):
        continue
    s=r["summary"] or {}
    if isinstance(s, str):
        try: s=json.loads(s)
        except Exception: s={}
    if int(s.get("tokens_in") or 0) > 0:
        n+=1
print(n)
PY
)
    if [[ "$has" != "0" && "${FORCE_REEVAL:-0}" != "1" ]]; then
      say "skip $name already evaluated ($has good runs)"
      continue
    fi
    "$AL" eval "${EVAL_ARGS[@]}" --base-model "$ref" || say "FAIL eval $name"
  fi
done < "$MAP"

say "build ranking"
SUITE_ENV="$SUITE" MAP_ENV="$MAP" RANK_ENV="$RANK" OUT_ENV="$OUT_DIR" "$PY" <<'PY'
import json
import os
from pathlib import Path
from agentloom import db

suite = os.environ["SUITE_ENV"]
map_path = Path(os.environ["MAP_ENV"])
rank_path = Path(os.environ["RANK_ENV"])
out_dir = Path(os.environ["OUT_ENV"])

map_rows = {}
for line in map_path.read_text().splitlines():
    if not line.strip():
        continue
    name, mode, ref, path = line.split("\t")
    map_rows[ref] = {"name": name, "mode": mode, "path": path}

c = db.open_db()
rows = []
for r in c.execute("SELECT * FROM runs WHERE suite_slug = ? AND target = 'local' ORDER BY created_at DESC", (suite,)):
    d = dict(r)
    tc = d.get("target_config") or {}
    if isinstance(tc, str):
        tc = db.loads(tc, {})
    summary = d.get("summary") or {}
    if isinstance(summary, str):
        summary = db.loads(summary, {})
    ref = tc.get("checkpoint") or tc.get("base_model") or ""
    name = map_rows.get(ref, {}).get("name")
    if not name:
        for k, v in map_rows.items():
            if k and ref and (k in str(ref) or str(ref) in k):
                name = v["name"]
                break
    if not name:
        name = tc.get("checkpoint") or Path(str(tc.get("base_model") or "")).name or d["id"]
    pr = summary.get("pass_rate")
    tokens = int(summary.get("tokens_in") or 0)
    errors = int(summary.get("errors") or 0)
    rows.append({
        "name": name,
        "run": d["id"],
        "status": d["status"],
        "pass_rate": pr,
        "tokens_in": tokens,
        "errors": errors,
        "n": summary.get("n"),
        "summary": summary,
        "ref": ref,
        "created_at": d.get("created_at"),
    })

best = {}
for row in rows:
    # 真正跑过推理的才进榜（tokens>0）；旧 Qwen 成功跑也保留
    if row["status"] not in ("completed", "failed"):
        continue
    if row["tokens_in"] <= 0 and row["errors"]:
        continue
    if row["status"] == "failed" and row["tokens_in"] <= 0:
        continue
    prev = best.get(row["name"])
    if not prev or (row["created_at"] or "") > (prev["created_at"] or ""):
        best[row["name"]] = row

ranked = sorted(
    best.values(),
    key=lambda x: (-1.0 if x["pass_rate"] is None else -float(x["pass_rate"]), x["name"]),
)
lines = [
    f"# AgentLoom rank · {suite}",
    "",
    "| rank | name | pass_rate | n | run | ref |",
    "|---:|---|---:|---:|---|---|",
]
for i, row in enumerate(ranked, 1):
    pr = row["pass_rate"]
    pr_s = f"{float(pr):.1%}" if isinstance(pr, (int, float)) else str(pr)
    ref = str(row["ref"] or "")[:48]
    lines.append(f"| {i} | {row['name']} | {pr_s} | {row.get('n')} | {row['run']} | `{ref}` |")
lines.append("")
lines.append(f"total on board: {len(ranked)}")
rank_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
print("\n".join(lines))
(out_dir / "rank_detail.json").write_text(json.dumps(ranked, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
print("wrote", rank_path)
PY

say "ALL DONE runs now:"
"$PY" -c 'from agentloom import db; c=db.open_db(); print(c.execute("SELECT count(*) AS n FROM runs").fetchone()["n"])'

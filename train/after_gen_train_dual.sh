#!/usr/bin/env bash
# 等 P4/P7 感受向生成结束 → 停 Strata 腾 GPU → 混料 →
# 串行训两路：agentloom LoRA + 常规 HF PEFT LoRA → smoke。
#
# 用法（4090）：
#   nohup bash ~/nayeli-work/train/after_gen_train_dual.sh > ~/nayeli-work/after_gen_train_dual.log 2>&1 &
set -euo pipefail

WORK="${WORK:-/home/bysx/nayeli-work}"
PY="${PY:-/home/bysx/chat-llm/.venv/bin/python}"
AGENTLOOM_ROOT="${AGENTLOOM_ROOT:-/home/bysx/agentloom}"
BASE="${BASE:-/home/bysx/chat-llm/outputs/en-sft-v1b-merged}"
DAILY_SRC="${DAILY_SRC:-/home/bysx/chat-llm-gf/training/sft/en_train_v1d_sel.jsonl}"
GEN_OUT="${GEN_OUT:-$WORK/intimate_raw_p4p7_feel.jsonl}"
GEN_PID_FILE="${GEN_PID_FILE:-$WORK/gen_p4p7_feel.pid}"
GEN_LOG="${GEN_LOG:-$WORK/gen_p4p7_feel.log}"
PREV_INTIMATE="${PREV_INTIMATE:-$WORK/train/data/intimate_v3.jsonl}"
DATA_OUT="$WORK/train/data"
TAG="${TAG:-v4}"
MIX="$DATA_OUT/intimate_${TAG}.jsonl"
OUT_AL="/home/bysx/chat-llm/outputs/en-sft-intimate-${TAG}-agentloom"
OUT_HF="/home/bysx/chat-llm/outputs/en-sft-intimate-${TAG}-hf"
EPOCHS="${EPOCHS:-2}"
DAILY_RATIO="${DAILY_RATIO:-0.08}"

export PATH="${HOME}/.local/bin:${PATH}"
export AGENTLOOM_ROOT AGENTLOOM_DEVICE=cuda PYTHONUNBUFFERED=1
export HF_ENDPOINT="${HF_ENDPOINT:-https://hf-mirror.com}"
export HF_HUB_DISABLE_XET=1
AL_BIN="${AL_BIN:-$AGENTLOOM_ROOT/.venv/bin/agentloom}"
# 平台 PG（/etc/agentloom/agentloom.env 是 root:600；用 bysx 可读副本）
if [[ -f "${HOME}/.agentloom.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  . "${HOME}/.agentloom.env"
  set +a
fi

cd "$WORK"
mkdir -p "$DATA_OUT" "$OUT_AL" "$OUT_HF"

say() { printf '[after-gen] %s\n' "$*"; }

# ---------- 1. wait for generation ----------
say "waiting for gen: $GEN_OUT pid_file=$GEN_PID_FILE"
while true; do
  running=0
  if [[ -f "$GEN_PID_FILE" ]]; then
    pid=$(cat "$GEN_PID_FILE" || true)
    if [[ -n "${pid:-}" ]] && kill -0 "$pid" 2>/dev/null; then
      running=1
    fi
  fi
  # also catch orphan gen_intimate
  if pgrep -f 'gen_intimate.py.*intimate_raw_p4p7_feel' >/dev/null 2>&1; then
    running=1
  fi
  n=$(wc -l < "$GEN_OUT" 2>/dev/null || echo 0)
  if [[ "$running" == "0" ]]; then
    # 生成脚本尾部会写 review；再确认日志不再增长
    if grep -qE 'wrote .*intimate_raw_p4p7_feel|done P7' "$GEN_LOG" 2>/dev/null; then
      say "gen finished, rows=$n"
      break
    fi
    # pid 没了但日志没 done：可能崩溃；有足够行数也继续
    if [[ "${n// /}" -ge 500 ]]; then
      say "gen process gone, rows=$n — continue anyway"
      break
    fi
    say "gen not running and rows=$n — wait 30s"
  else
    say "gen running rows=$n ($(tail -n 1 "$GEN_LOG" 2>/dev/null | tr -d '\r'))"
  fi
  sleep 30
done

n=$(wc -l < "$GEN_OUT" 2>/dev/null || echo 0)
if [[ "${n// /}" -lt 100 ]]; then
  say "ERROR: gen output too small ($n)"; exit 1
fi

# ---------- 2. free GPU (Strata holds ~all VRAM) ----------
say "stopping Strata to free GPU for training"
strata launch --stop 2>/dev/null || true
sleep 3
# leftover engine?
pkill -f 'components/engine/.*/strata ' 2>/dev/null || true
sleep 2
nvidia-smi --query-gpu=memory.used,utilization.gpu --format=csv,noheader || true

# ---------- 3. mix: prev intimate + new feel P4/P7 ----------
say "building mix → $MIX"
"$PY" - <<PY
import json
from pathlib import Path
from collections import Counter

prev = Path("$PREV_INTIMATE")
new = Path("$GEN_OUT")
out = Path("$MIX")
out.parent.mkdir(parents=True, exist_ok=True)

seen = set()
rows = []
phase_c = Counter()

def add(path, tag):
    if not path.is_file():
        print(f"  skip missing {path}")
        return 0
    n = 0
    for line in path.open(encoding="utf-8"):
        if not line.strip():
            continue
        o = json.loads(line)
        msgs = o.get("messages") or []
        if len(msgs) < 2:
            continue
        # dedupe by user+assistant text
        u = next((m["content"] for m in msgs if m.get("role")=="user"), "")
        a = next((m["content"] for m in msgs if m.get("role")=="assistant"), "")
        key = (u.strip().lower(), a.strip().lower())
        if not u or not a or key in seen:
            continue
        seen.add(key)
        meta = dict(o.get("meta") or {})
        meta.setdefault("source", tag)
        ph = meta.get("phase") or "?"
        phase_c[ph] += 1
        rows.append({"messages": msgs, "meta": meta})
        n += 1
    print(f"  +{n} from {path}")
    return n

add(prev, "intimate_v3")
add(new, "feel_p4p7")
# optional Mac leftovers
add(Path("$WORK/intimate_raw_mac.jsonl"), "mac_gyro")

out.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
print(f"wrote {out} n={len(rows)} phases={dict(phase_c)}")
PY

# 再叠一点 daily replay，防止床上语域过偏
"$PY" "$WORK/train/prep_sft_mix.py" \
  --intimate "$MIX" \
  --daily "$DAILY_SRC" \
  --outdir "$DATA_OUT" \
  --intimate-name "intimate_${TAG}" \
  --skip-daily \
  --daily-ratio "$DAILY_RATIO" \
  --seed 7

TRAIN_DATA="$DATA_OUT/intimate_${TAG}.jsonl"
N=$(wc -l < "$TRAIN_DATA")
say "train data n=$N → $TRAIN_DATA"

# ---------- 4a. agentloom LoRA（平台外部任务：register → 自训 → finish）----------
JOB=""
if [[ -x "$AL_BIN" && -n "${AGENTLOOM_DB:-}" ]]; then
  JOB=$("$AL_BIN" train register \
    --name "intimate-lora-${TAG}-$(date +%F)" \
    --base-model "$BASE" \
    --datasets "" \
    --data-file "$TRAIN_DATA" \
    --note "external intimate LoRA ${TAG}")
  say "platform job registered: $JOB"
else
  say "WARN: skip platform register (AL_BIN=$AL_BIN AGENTLOOM_DB=${AGENTLOOM_DB:-unset})"
fi

say "train agentloom → $OUT_AL"
set +e
"$PY" "$WORK/train/run_agentloom_lora.py" \
  --agentloom-root "$AGENTLOOM_ROOT" \
  --data "$TRAIN_DATA" \
  --base "$BASE" \
  --out "$OUT_AL" \
  --epochs "$EPOCHS" --lr 1e-4 \
  --bs 2 --gas 8 --max-len 1536 \
  --r 16 --alpha 32 --warmup-ratio 0.03 \
  2>&1 | tee "$OUT_AL/nohup.log"
train_rc=${PIPESTATUS[0]}
set -e

# 从 log / train_meta 抽 steps、loss、trainable_params、samples
STEPS=$(grep -oE 'step[= ]+[0-9]+' "$OUT_AL/nohup.log" 2>/dev/null | tail -1 | grep -oE '[0-9]+' || true)
LOSS=$(grep -oE 'loss[= ]+[0-9.]+' "$OUT_AL/nohup.log" 2>/dev/null | tail -1 | grep -oE '[0-9.]+' || true)
STEPS="${STEPS:-0}"
LOSS_ARGS=()
if [[ -n "${LOSS:-}" ]]; then
  LOSS_ARGS=(--loss "$LOSS")
fi
META_JSON="$OUT_AL/train_meta.json"
TRAINABLE=0
SAMPLES="$(wc -l < "$TRAIN_DATA" | tr -d ' ')"
if [[ -f "$META_JSON" ]]; then
  # shellcheck disable=SC2046
  eval $("$PY" - <<PY
import json
m=json.load(open("$META_JSON"))
print(f'STEPS={m.get("steps") or "$STEPS"}')
print(f'LOSS={m.get("last_loss") if m.get("last_loss") is not None else ""}')
print(f'TRAINABLE={int(m.get("trainable_params") or 0)}')
print(f'SAMPLES={int(m.get("samples") or $SAMPLES)}')
PY
)
  if [[ -n "${LOSS:-}" ]]; then
    LOSS_ARGS=(--loss "$LOSS")
  fi
fi

if [[ -n "$JOB" ]]; then
  if [[ "$train_rc" -eq 0 && -d "$OUT_AL/final" ]]; then
    "$AL_BIN" train finish --id "$JOB" \
      --adapter-dir "$OUT_AL/final" \
      --steps "$STEPS" \
      "${LOSS_ARGS[@]}" \
      --train-samples "$SAMPLES" \
      --trainable-params "$TRAINABLE" \
      --note "intimate ${TAG} agentloom LoRA"
    say "platform job finished: $JOB"
  else
    "$AL_BIN" train finish --id "$JOB" --fail --error "agentloom LoRA exit=$train_rc"
    say "platform job failed: $JOB rc=$train_rc"
    exit "$train_rc"
  fi
elif [[ "$train_rc" -ne 0 ]]; then
  exit "$train_rc"
fi

say "smoke agentloom"
"$PY" "$WORK/train/eval_intimate_smoke.py" \
  --base "$BASE" \
  --adapter "$OUT_AL/final" \
  --persona "$WORK/persona_intimate.txt" \
  --out "$WORK/intimate_${TAG}_agentloom_smoke.md" \
  2>&1 | tee "$WORK/intimate_${TAG}_agentloom_smoke.log"

# ---------- 4b. HF PEFT LoRA ----------
say "train hf-peft → $OUT_HF"
"$PY" "$WORK/train/run_hf_lora.py" \
  --data "$TRAIN_DATA" \
  --base "$BASE" \
  --out "$OUT_HF" \
  --epochs "$EPOCHS" --lr 1e-4 \
  --bs 2 --gas 8 --max-len 1536 \
  --r 16 --alpha 32 --warmup-ratio 0.03 \
  2>&1 | tee "$OUT_HF/nohup.log"

say "smoke hf-peft"
"$PY" "$WORK/train/eval_intimate_smoke.py" \
  --base "$BASE" \
  --adapter "$OUT_HF/final" \
  --persona "$WORK/persona_intimate.txt" \
  --out "$WORK/intimate_${TAG}_hf_smoke.md" \
  2>&1 | tee "$WORK/intimate_${TAG}_hf_smoke.log"

say "ALL DONE"
say "  agentloom: $OUT_AL/final  smoke=$WORK/intimate_${TAG}_agentloom_smoke.md"
say "  hf-peft:   $OUT_HF/final  smoke=$WORK/intimate_${TAG}_hf_smoke.md"

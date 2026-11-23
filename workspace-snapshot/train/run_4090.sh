#!/usr/bin/env bash
# 在 4090（bysx）上：清洗收尾 → 打混料 → 用 agentloom 训床上 + 日常两个 LoRA。
#
# 用法：
#   bash ~/nayeli-work/train/run_4090.sh              # 两个都训
#   bash ~/nayeli-work/train/run_4090.sh intimate     # 只训床上
#   bash ~/nayeli-work/train/run_4090.sh daily        # 只训日常
#   SKIP_CURATE=1 bash ~/nayeli-work/train/run_4090.sh intimate  # 已有 train.jsonl
set -euo pipefail

WHICH="${1:-both}"   # both | intimate | daily
WORK="${WORK:-/home/bysx/nayeli-work}"
AGENTLOOM_ROOT="${AGENTLOOM_ROOT:-/home/bysx/agentloom}"
PY="${PY:-/home/bysx/chat-llm/.venv/bin/python}"
BASE="${BASE:-/home/bysx/chat-llm/outputs/en-sft-v1b-merged}"
DAILY_SRC="${DAILY_SRC:-/home/bysx/chat-llm-gf/training/sft/en_train_v1d_sel.jsonl}"
CURATED="${CURATED:-$WORK/curated}"
DATA_OUT="${DATA_OUT:-$WORK/train/data}"
OUT_ROOT="${OUT_ROOT:-/home/bysx/chat-llm/outputs}"
TAG="${TAG:-v2}"

INTIMATE_OUT="$OUT_ROOT/en-sft-intimate-$TAG"
DAILY_OUT="$OUT_ROOT/en-sft-daily-$TAG"

export AGENTLOOM_ROOT
export AGENTLOOM_DEVICE="${AGENTLOOM_DEVICE:-cuda}"
export PYTHONUNBUFFERED=1
# 国内拉 bge 用镜像，避免 huggingface.co 超时
export HF_ENDPOINT="${HF_ENDPOINT:-https://hf-mirror.com}"
export HF_HUB_DISABLE_XET="${HF_HUB_DISABLE_XET:-1}"

cd "$WORK"

echo "== env =="
echo "  WORK=$WORK"
echo "  PY=$PY"
echo "  BASE=$BASE"
echo "  AGENTLOOM_ROOT=$AGENTLOOM_ROOT"
echo "  DAILY_SRC=$DAILY_SRC"
echo "  WHICH=$WHICH  TAG=$TAG"
"$PY" -c "import torch; print('  torch', torch.__version__, 'cuda', torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else '')"

if [[ ! -d "$AGENTLOOM_ROOT/src/agentloom" ]]; then
  echo "ERROR: 找不到 agentloom：$AGENTLOOM_ROOT"
  echo "  git clone git@github.com:chendi-Shi/agentloom.git $AGENTLOOM_ROOT"
  echo "  $PY -m pip install -e $AGENTLOOM_ROOT"
  echo "  $PY -m pip install -r $AGENTLOOM_ROOT/requirements-train.txt"
  exit 1
fi
if [[ ! -d "$BASE" ]]; then
  echo "ERROR: 基座不存在：$BASE"; exit 1
fi
if [[ ! -f "$DAILY_SRC" ]]; then
  echo "ERROR: 日常语料不存在：$DAILY_SRC"; exit 1
fi

# ---------- 0. 可选：腾出 GPU（demo / vLLM judge）----------
if [[ "${FREE_GPU:-1}" == "1" ]]; then
  echo "== free GPU =="
  if [[ -f /home/bysx/nayeli-demo/demo.pid ]]; then
    kill "$(cat /home/bysx/nayeli-demo/demo.pid)" 2>/dev/null || true
  fi
  # 按需停本地 judge；没有就忽略
  pkill -f 'vllm.entrypoints.openai.api_server' 2>/dev/null || true
  sleep 2
fi

# ---------- 1. 清洗收尾到 train.jsonl ----------
INTIMATE_SRC="$CURATED/train.jsonl"
if [[ "${SKIP_CURATE:-0}" != "1" ]]; then
  if [[ ! -f "$INTIMATE_SRC" ]]; then
    echo "== curate L3→L5（从 L2 继续）=="
    if [[ ! -f "$CURATED/l2.jsonl" ]]; then
      echo "ERROR: 需要 $CURATED/l2.jsonl，先跑完 L2"
      exit 1
    fi
    "$PY" "$WORK/curate_v2.py" \
      --outdir "$CURATED" \
      --resume-from L2 --until L5 \
      --per-phase "${PER_PHASE:-2500}"
  else
    echo "== curated/train.jsonl 已存在，跳过清洗 =="
  fi
else
  echo "== SKIP_CURATE=1 =="
fi

if [[ "$WHICH" == "both" || "$WHICH" == "intimate" ]]; then
  if [[ ! -f "$INTIMATE_SRC" ]]; then
    # 退路：还没切到 L5 时，允许用 l2/l4
    for cand in "$CURATED/l4.jsonl" "$CURATED/l3.jsonl" "$CURATED/l2.jsonl"; do
      if [[ -f "$cand" ]]; then
        INTIMATE_SRC="$cand"
        echo "WARN: 用 $INTIMATE_SRC 代替 train.jsonl（建议先跑完 L5）"
        break
      fi
    done
  fi
  if [[ ! -f "$INTIMATE_SRC" ]]; then
    echo "ERROR: 找不到床上语料"; exit 1
  fi
fi

# ---------- 2. 打混料 ----------
echo "== prep SFT mix =="
PREP_ARGS=(--daily "$DAILY_SRC" --outdir "$DATA_OUT"
           --intimate-name "intimate_$TAG" --daily-name "daily_$TAG"
           --daily-ratio 0.15 --seed 7)
if [[ "$WHICH" == "daily" ]]; then
  PREP_ARGS+=(--skip-intimate)
else
  PREP_ARGS+=(--intimate "$INTIMATE_SRC")
fi
if [[ "$WHICH" == "intimate" ]]; then
  PREP_ARGS+=(--skip-daily)
fi
"$PY" "$WORK/train/prep_sft_mix.py" "${PREP_ARGS[@]}"

# ---------- 3. 训练 ----------
train_one () {
  local name="$1" data="$2" out="$3" epochs="$4" lr="$5"
  echo "== train $name =="
  echo "  data=$data"
  echo "  out=$out"
  mkdir -p "$out"
  nohup "$PY" "$WORK/train/run_agentloom_lora.py" \
    --agentloom-root "$AGENTLOOM_ROOT" \
    --data "$data" \
    --base "$BASE" \
    --out "$out" \
    --epochs "$epochs" --lr "$lr" \
    --bs 2 --gas 8 --max-len 1536 \
    --r 16 --alpha 32 --warmup-ratio 0.03 \
    > "$out/nohup.log" 2>&1 &
  echo $! > "$out/train.pid"
  echo "  pid $(cat "$out/train.pid")  log: tail -f $out/nohup.log"
}

case "$WHICH" in
  intimate)
    train_one intimate "$DATA_OUT/intimate_$TAG.jsonl" "$INTIMATE_OUT" 2 1e-4
    ;;
  daily)
    train_one daily "$DATA_OUT/daily_$TAG.jsonl" "$DAILY_OUT" 1 2e-5
    ;;
  both)
    # 串行：先床上，再日常（同卡避免 OOM）。日常等床上结束后再启。
    echo "== train intimate (foreground) =="
    mkdir -p "$INTIMATE_OUT" "$DAILY_OUT"
    "$PY" "$WORK/train/run_agentloom_lora.py" \
      --agentloom-root "$AGENTLOOM_ROOT" \
      --data "$DATA_OUT/intimate_$TAG.jsonl" \
      --base "$BASE" \
      --out "$INTIMATE_OUT" \
      --epochs 2 --lr 1e-4 \
      --bs 2 --gas 8 --max-len 1536 \
      --r 16 --alpha 32 --warmup-ratio 0.03 \
      2>&1 | tee "$INTIMATE_OUT/nohup.log"
    echo "== train daily (foreground) =="
    "$PY" "$WORK/train/run_agentloom_lora.py" \
      --agentloom-root "$AGENTLOOM_ROOT" \
      --data "$DATA_OUT/daily_$TAG.jsonl" \
      --base "$BASE" \
      --out "$DAILY_OUT" \
      --epochs 1 --lr 2e-5 \
      --bs 2 --gas 8 --max-len 1536 \
      --r 16 --alpha 32 --warmup-ratio 0.03 \
      2>&1 | tee "$DAILY_OUT/nohup.log"
    ;;
  *)
    echo "用法: $0 [both|intimate|daily]"; exit 1
    ;;
esac

echo "done."
echo "  intimate adapter: $INTIMATE_OUT/final"
echo "  daily adapter:    $DAILY_OUT/final"

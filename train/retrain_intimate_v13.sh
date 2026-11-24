#!/usr/bin/env bash
# v13: incremental multiturn-memory SFT + mild on-policy DPO on 4090
# Base: en-sft-intimate-v12-distilled-dpo-sweet-merged
set -euo pipefail

WORK=/home/bysx/nayeli-work
CHAT=/home/bysx/chat-llm
PY_RAW="${CHAT}/.venv/bin/python"
# Isolate from anaconda site-packages (torchvision/scipy ABI clashes)
PY=("$PY_RAW" "$WORK/train/run_isolated.py")
BASE_SWEET="${CHAT}/outputs/en-sft-intimate-v12-distilled-dpo-sweet-merged"
OUT_SFT="${CHAT}/outputs/en-sft-intimate-v13-memory"
OUT_SFT_MERGED="${OUT_SFT}-merged"
OUT_DPO_MERGED="${CHAT}/outputs/en-sft-intimate-v13-memory-dpo-sweet-merged"
LOG="${WORK}/retrain_intimate_v13.log"
MIX_DATA="${WORK}/train/data/intimate_v13_sft_mix.jsonl"
V13_SFT="${WORK}/train/data/intimate_v13_multiturn_memory_sft.jsonl"
V12_DIST="${WORK}/train/data/intimate_v12_30k_distilled.jsonl"
DPO_PAIRS="${WORK}/train/data/v13_onpolicy_dpo_pairs_train.jsonl"

exec > >(tee -a "$LOG") 2>&1
echo "==== v13 start $(date '+%F %T') ===="
nvidia-smi --query-gpu=memory.used,memory.free,utilization.gpu --format=csv,noheader

# --- mix: all v13 multiturn + 4000 random v12 distilled (anti-forgetting) ---
"$PY_RAW" - <<'PY'
import json, random
from pathlib import Path
v13 = Path("/home/bysx/nayeli-work/train/data/intimate_v13_multiturn_memory_sft.jsonl")
v12 = Path("/home/bysx/nayeli-work/train/data/intimate_v12_30k_distilled.jsonl")
out = Path("/home/bysx/nayeli-work/train/data/intimate_v13_sft_mix.jsonl")
rows13 = [json.loads(l) for l in v13.read_text(encoding="utf-8").splitlines() if l.strip()]
pool12 = [json.loads(l) for l in v12.read_text(encoding="utf-8").splitlines() if l.strip()]
rng = random.Random(13)
# prefer single-turn anchors from v12
single = [r for r in pool12 if sum(1 for m in r.get("messages", []) if m.get("role") == "user") == 1]
multi = [r for r in pool12 if sum(1 for m in r.get("messages", []) if m.get("role") == "user") >= 2]
rng.shuffle(single)
rng.shuffle(multi)
keep12 = single[:3200] + multi[:800]
rng.shuffle(keep12)
mixed = rows13 + keep12
rng.shuffle(mixed)
with out.open("w", encoding="utf-8") as f:
    for r in mixed:
        f.write(json.dumps({"messages": r["messages"]}, ensure_ascii=False) + "\n")
print(f"[mix] v13={len(rows13)} v12_anchor={len(keep12)} total={len(mixed)} -> {out}")
PY

# --- Stage 1: incremental SFT (mild lr, 1 epoch to avoid overwriting sweet DPO) ---
echo "==== Stage1 SFT $(date '+%F %T') ===="
"${PY[@]}" "$WORK/train/train_v12_sft_torch.py" \
  --data "$MIX_DATA" \
  --base "$BASE_SWEET" \
  --out "$OUT_SFT" \
  --epochs 1 \
  --lr 4e-5 \
  --bs 2 \
  --gas 8 \
  --max-len 1536 \
  --r 16 \
  --alpha 32 \
  --eval-ratio 0.03 \
  --eval-steps 100 \
  --log-steps 20 \
  --seed 13

# train_v12_sft_torch 只存 LoRA adapter（final -> adapter 软链），必须 merge
echo "[v13] merging SFT adapter -> $OUT_SFT_MERGED"
"${PY[@]}" "$WORK/train/merge_v13_adapter.py"

# --- Stage 2: mild DPO (beta=0.1, 2 epochs, same sweet-spot recipe) ---
echo "==== Stage2 DPO $(date '+%F %T') ===="
"${PY[@]}" "$WORK/train/train_v12_dpo_torch.py" \
  --base-sft-merged "$OUT_SFT_MERGED" \
  --pairs "$DPO_PAIRS" \
  --out-merged "$OUT_DPO_MERGED" \
  --epochs 2 \
  --lr 1.5e-5 \
  --beta 0.1 \
  --nll-weight 0.05 \
  --gas 4 \
  --seed 13

echo "==== v13 done $(date '+%F %T') ===="
ls -lh "$OUT_DPO_MERGED" | head
nvidia-smi --query-gpu=memory.used,memory.free --format=csv,noheader

# v15 Core eval + reward contrast (path nodes)

Canonical docs: [`docs/V15_CORE_EVAL_AND_REWARD.md`](../../docs/V15_CORE_EVAL_AND_REWARD.md)

Executable copies also live in **nayeli-pipeline**:
- `eval/core50_intimate.jsonl`
- `train/score_core.py`
- `train/data/reward_contrast_v1.jsonl`
- `train/reward_narrow_rl.py`
- `train/rubric_reward.py` (shared primitives; not duplicated here)

```bash
python score_core.py --self-test
python score_core.py --contrast-gate --contrast reward_contrast_v1.jsonl
```

Note: `score_core.py` imports `rubric_reward` from `train/` on the pipeline checkout.

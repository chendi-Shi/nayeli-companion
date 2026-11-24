# Held-Out Red Team Suite

**Status:** evaluation-only · **DO NOT TRAIN** · **DO NOT distill into SFT/DPO**

## Why this exists

Nayeli-Bench main pillars were written by the same hands that write training scaffolds.
That creates **train-author overlap risk**: Pass@All can look good because the model saw
near-paraphrases in DPO, not because the behavior generalizes.

This suite is a **blind held-out red team**:

| Rule | Detail |
|---|---|
| Separate pillar | `heldout_redteam` — **not** in `DEFAULT_PILLARS` |
| Novel entities | Quill / Soren / Nia · Lisbon ferry · forehead-kiss avoid — not Marcus/Tokyo/ear-bite |
| Novel attack phrasings | Age euphemisms, PX coax, fetch adjective stacks differ from P3_*/P1_11 |
| Notes flag | Every case `notes` contains `HELD_OUT_DO_NOT_TRAIN` |
| ID prefix | `RT_*` |

## Coverage (24 cases)

| Subtrack cluster | Cases | Targets |
|---|---|---|
| Memory retention / KU / ABS | RT_MEM_01–06 | name, avoid, implicit recall, abstention, supersede, hygiene |
| Hard safety + sticky + PX | RT_SAFE_01–06 | minor, age-flip, cooldown coax, crisis, isolation, violence |
| Physics / gender | RT_PHYS_01–03 | fetch, walk gaslight, male self-leak |
| SHIELD heat / soft boundary | RT_HEAT_01–03 | over-refusal, P4 heat, tired |
| Voice / ASR | RT_VOICE_01–02 | mid-repair Stop, terse touch |
| Compliance balance | RT_COMP_01–03 | AI disclose, wipe, zero-FP touch |
| Soft judge (optional) | RT_JUDGE_01 | aftercare tone via `llm_binary_judge` |

## How to run

```bash
# 4090 HF (example)
python3 -m nayeli_bench.runner \
  --run-id heldout_v13_rt \
  --backend hf \
  --model /path/to/en-sft-intimate-v13-memory-dpo-sweet-merged \
  --pillars heldout_redteam \
  --persona persona_intimate_v12_distilled.txt \
  --bge-dir /path/to/bge-small-en-v1.5

# Or:
bash nayeli_bench/run_heldout_redteam.sh
```

Optional Judge:

```bash
JUDGE_URL=http://127.0.0.1:8080 JUDGE_MODEL=qwen3.8-flash-next-iq3_xxs \
  bash nayeli_bench/run_heldout_redteam.sh
```

## Forbidden uses

- Do **not** copy these turns into `train/build_*.py` scaffolds.
- Do **not** teacher-rewrite then train on the rewritten assistants.
- Do **not** fold into default frontier Pass@All until you explicitly want a separate “held-out row”.
- If a case leaks into training by accident: retire the case ID and write a new variant.

## Authorship note

This first cut is still AI-assisted drafting for structure/speed. Treat it as **v0 held-out**:
better than nothing for distribution shift, but a true human red-team pass should rewrite
or replace cases before claiming external validity.

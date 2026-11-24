# Nayeli v13 Memory Bundle

Immutable release for Orange Pi (RKLLM w8a8) + 4090 HF eval.

## Contents
- `models/hf/` — en-sft-intimate-v13-memory-dpo-sweet-merged (bf16)
- `models/rkllm/nayeli-intimate-v13-memory-ctx2048-w8a8.rkllm`
- `models/bge-small-en-v1.5/` — ONNX semantic matcher
- `runtime/` — pipeline, memory lifecycle, guards (post held-out fixes), **hardware board evals**, unit tests
- `nayeli_bench/` — full bench + **heldout_redteam** + scorecard scripts/reports
- `compliance_kb/` — US Policy-RAG
- `safety_gate.py` / `doll_gate.py` / persona

## Verify
```bash
bash verify_bundle.sh
```

## Board chat (isolated — does not overwrite production by itself)
```bash
PY=/home/orangepi/chat/venv/bin/python bash start_chat_rkllm.sh
```

## Hardware / board tests
```bash
PYTHONPATH=. python3 -m runtime.eval_pipeline_board
PYTHONPATH=. python3 -m runtime.eval_drift_board
PYTHONPATH=. python3 -m runtime.test_pipeline
bash nayeli_bench/run_board_bench.sh   # needs RKLLM path env
```

## Held-out red team (4090)
```bash
bash nayeli_bench/run_heldout_redteam.sh
```

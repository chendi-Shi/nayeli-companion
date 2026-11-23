"""Convert en-sft-v1d + intimate-v5 merged HF models to RKLLM w8a8 for RK3588."""
import os
from rkllm.api import RKLLM

BASE = os.environ.get("CHAT_LLM_ROOT", "/home/bysx/chat-llm")
JOBS = [
    ("outputs/en-sft-v1d-merged", "rkllm/nayeli-daily-v1d-w8a8.rkllm"),
    ("outputs/en-sft-intimate-v5-merged", "rkllm/nayeli-intimate-v5-w8a8.rkllm"),
]

for model_rel, out_rel in JOBS:
    model = os.path.join(BASE, model_rel)
    out = os.path.join(BASE, out_rel)
    print(f"=== convert {model} -> {out}", flush=True)
    llm = RKLLM()
    ret = llm.load_huggingface(model=model, device="cpu", dtype="float32")
    assert ret == 0, f"load_huggingface failed: {ret}"
    ret = llm.build(
        do_quantization=True,
        quantized_dtype="w8a8",
        optimization_level=1,
        target_platform="rk3588",
        num_npu_core=3,
        max_context=1024,
    )
    assert ret == 0, f"build failed: {ret}"
    ret = llm.export_rkllm(out)
    assert ret == 0, f"export failed: {ret}"
    print(f"exported -> {out}", flush=True)

print("ALL_DONE", flush=True)

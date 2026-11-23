"""Convert en-sft-intimate-v5-merged to RKLLM w8a8 with a 2048-token context.

Run on the 4090:  cd /home/bysx/chat-llm && python3 _convert_intimate_ctx2048.py
Same settings as _convert_two_loras_rkllm.py except max_context=2048.
The existing 1024-context file is left untouched (rollback = point RKLLM_MODEL back).
Output: rkllm/nayeli-intimate-v5-ctx2048-w8a8.rkllm
"""
import os
from rkllm.api import RKLLM

BASE = os.environ.get("CHAT_LLM_ROOT", "/home/bysx/chat-llm")
MODEL = os.path.join(BASE, "outputs/en-sft-intimate-v5-merged")
OUT = os.path.join(BASE, "rkllm/nayeli-intimate-v5-ctx2048-w8a8.rkllm")

print(f"=== convert {MODEL} -> {OUT} (max_context=2048)", flush=True)
llm = RKLLM()
ret = llm.load_huggingface(model=MODEL, device="cpu", dtype="float32")
assert ret == 0, f"load_huggingface failed: {ret}"
ret = llm.build(
    do_quantization=True,
    quantized_dtype="w8a8",
    optimization_level=1,
    target_platform="rk3588",
    num_npu_core=3,
    max_context=2048,
)
assert ret == 0, f"build failed: {ret}"
ret = llm.export_rkllm(OUT)
assert ret == 0, f"export failed: {ret}"
print(f"exported -> {OUT}", flush=True)

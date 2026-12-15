#!/usr/bin/env python3
"""Try RKLLM quantized_dtype values one-by-one for RK3588.

Order: w8a8, w4a8, w2a16, fp8, then w8a8_g128/g256/g512.
Failures are logged; queue continues. Successful builds are exported.
"""
from __future__ import annotations

import json
import os
import time
import traceback
from pathlib import Path

from rkllm.api import RKLLM

BASE = Path(os.environ.get("CHAT_LLM_ROOT", "/home/bysx/chat-llm"))
MODEL = BASE / "outputs" / "en-sft-intimate-v13-memory-merged"
OUT_DIR = BASE / "rkllm" / "quant_bakeoff"
REPORT = OUT_DIR / "report.jsonl"
DTYPES = [
    "w8a8",
    "w4a8",
    "w2a16",
    "fp8",
    "w8a8_g128",
    "w8a8_g256",
    "w8a8_g512",
]
MAX_CONTEXT = 2048
# Existing production artifact — reuse as baseline, skip rebuild if present
EXISTING_W8A8 = BASE / "rkllm" / "nayeli-intimate-v13-memory-ctx2048-w8a8.rkllm"


def append_row(row: dict) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with REPORT.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(json.dumps(row, ensure_ascii=False), flush=True)


def main() -> None:
    assert MODEL.is_dir(), f"missing merge: {MODEL}"
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    print(f"MODEL={MODEL}", flush=True)
    print(f"OUT_DIR={OUT_DIR}", flush=True)
    print(f"DTYPES={DTYPES}", flush=True)

    for dtype in DTYPES:
        out = OUT_DIR / f"nayeli-intimate-v13-memory-ctx2048-{dtype}.rkllm"
        t0 = time.time()
        row = {"dtype": dtype, "out": str(out)}

        if dtype == "w8a8" and EXISTING_W8A8.is_file():
            # symlink/copy reference for bakeoff naming
            if not out.is_file():
                try:
                    out.symlink_to(EXISTING_W8A8)
                except OSError:
                    import shutil

                    shutil.copy2(EXISTING_W8A8, out)
            row.update(
                {
                    "ok": True,
                    "skipped_rebuild": True,
                    "src": str(EXISTING_W8A8),
                    "size_bytes": out.stat().st_size,
                    "sec": round(time.time() - t0, 2),
                }
            )
            append_row(row)
            continue

        if out.is_file() and out.stat().st_size > 1_000_000:
            row.update(
                {
                    "ok": True,
                    "skipped_rebuild": True,
                    "size_bytes": out.stat().st_size,
                    "sec": round(time.time() - t0, 2),
                }
            )
            append_row(row)
            continue

        try:
            print(f"\n=== [{dtype}] load+build ===", flush=True)
            llm = RKLLM()
            ret = llm.load_huggingface(model=str(MODEL), device="cpu", dtype="float32")
            if ret != 0:
                raise RuntimeError(f"load_huggingface failed: {ret}")
            ret = llm.build(
                do_quantization=True,
                quantized_dtype=dtype,
                optimization_level=1,
                target_platform="rk3588",
                num_npu_core=3,
                max_context=MAX_CONTEXT,
            )
            if ret != 0:
                raise RuntimeError(f"build failed: {ret}")
            ret = llm.export_rkllm(str(out))
            if ret != 0:
                raise RuntimeError(f"export failed: {ret}")
            row.update(
                {
                    "ok": True,
                    "size_bytes": out.stat().st_size if out.is_file() else 0,
                    "sec": round(time.time() - t0, 2),
                }
            )
        except Exception as e:
            row.update(
                {
                    "ok": False,
                    "error": f"{type(e).__name__}: {e}",
                    "traceback": traceback.format_exc()[-2000:],
                    "sec": round(time.time() - t0, 2),
                }
            )
            if out.is_file() and out.stat().st_size < 1_000_000:
                try:
                    out.unlink()
                except OSError:
                    pass
        append_row(row)

    print("ALL_DONE", flush=True)


if __name__ == "__main__":
    main()

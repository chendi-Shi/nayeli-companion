#!/usr/bin/env python3
"""Board-side smoke for RKLLM quant variants via rkllm_ctypes.

Run from ~/chat after stopping sofia-chat (one model at a time, ~2GB peak):
  ./venv/bin/python board_rkllm_quant_smoke.py \\
    --models models/rkllm/quant_bakeoff/*.rkllm
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import rkllm_ctypes as rt

PROMPT = (
    "<|im_start|>user\nHey, I'm home. Talk to me for a second.<|im_end|>\n"
    "<|im_start|>assistant\n"
)


def run_one(model: Path, max_new_tokens: int, max_context_len: int, tokenizer: str) -> dict:
    t0 = time.time()
    row = {"model": str(model), "size_bytes": model.stat().st_size}
    llm = None
    try:
        llm = rt.RKLLM(
            str(model),
            max_new_tokens=max_new_tokens,
            max_context_len=max_context_len,
            tokenizer_path=tokenizer,
        )
        t_load = time.time()
        chunks = []
        for chunk in llm.generate_stream(PROMPT):
            chunks.append(chunk)
        text = "".join(chunks)
        t1 = time.time()
        perf = getattr(llm, "last_perf", None)
        gen_tok = int(getattr(perf, "generate_tokens", 0) or 0) if perf else 0
        gen_ms = float(getattr(perf, "generate_time_ms", 0) or 0) if perf else 0.0
        prefill_ms = float(getattr(perf, "prefill_time_ms", 0) or 0) if perf else 0.0
        tok_s = (gen_tok / (gen_ms / 1000.0)) if gen_ms > 0 and gen_tok > 0 else None
        row.update(
            {
                "ok": True,
                "load_sec": round(t_load - t0, 2),
                "wall_sec": round(t1 - t_load, 2),
                "prefill_ms": round(prefill_ms, 1),
                "gen_ms": round(gen_ms, 1),
                "gen_tokens": gen_tok,
                "tok_s": round(tok_s, 2) if tok_s is not None else None,
                "preview": text[:240],
            }
        )
    except Exception as e:
        row.update({"ok": False, "error": f"{type(e).__name__}: {e}", "sec": round(time.time() - t0, 2)})
    finally:
        if llm is not None:
            try:
                llm.destroy()
            except Exception:
                pass
    return row


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="+", required=True)
    ap.add_argument("--out", type=Path, default=Path("board_quant_smoke.jsonl"))
    ap.add_argument("--max-new-tokens", type=int, default=64)
    ap.add_argument("--max-context-len", type=int, default=2048)
    ap.add_argument("--tokenizer", default="models/rkllm/llm-tokenizer.json")
    args = ap.parse_args()

    args.out.write_text("", encoding="utf-8")
    rows = []
    for m in args.models:
        path = Path(m)
        print(f"\n=== {path.name} ===", flush=True)
        row = run_one(path, args.max_new_tokens, args.max_context_len, args.tokenizer)
        print(json.dumps(row, ensure_ascii=False), flush=True)
        rows.append(row)
        with args.out.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    print("\n=== SUMMARY ===", flush=True)
    for r in rows:
        name = Path(r["model"]).name
        if r.get("ok"):
            print(
                f"{name}: tok/s={r.get('tok_s')} load={r.get('load_sec')}s "
                f"gen_ms={r.get('gen_ms')} size={r.get('size_bytes')}",
                flush=True,
            )
        else:
            print(f"{name}: FAIL {r.get('error')}", flush=True)


if __name__ == "__main__":
    main()

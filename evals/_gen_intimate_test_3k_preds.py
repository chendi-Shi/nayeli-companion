#!/usr/bin/env python3
"""用 intimate-v5 对 intimate_test_3k 全量生成预测（占 GPU，需先停 Strata）。"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer


def load_model(merged: str, base: str, adapter: str):
    if Path(merged, "config.json").is_file():
        path, use_adapter = merged, False
    else:
        path, use_adapter = base, True
    tok = AutoTokenizer.from_pretrained(path if not use_adapter else base, trust_remote_code=True)
    model = AutoModelForCausalLM.from_pretrained(
        path if not use_adapter else base,
        torch_dtype=torch.bfloat16,
        device_map="auto",
        trust_remote_code=True,
    )
    if use_adapter:
        from peft import PeftModel

        model = PeftModel.from_pretrained(model, adapter)
    model.eval()
    return tok, model, path, use_adapter


def gen_one(tok, model, messages: list[dict], max_new_tokens: int = 128) -> str:
    prompt = tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
    inputs = tok(prompt, return_tensors="pt")
    inputs = {k: v.to(model.device) for k, v in inputs.items()}
    with torch.inference_mode():
        out = model.generate(
            **inputs,
            max_new_tokens=max_new_tokens,
            do_sample=False,
            pad_token_id=tok.eos_token_id,
        )
    new = out[0][inputs["input_ids"].shape[-1] :]
    return tok.decode(new, skip_special_tokens=True).strip()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default="/home/bysx/nayeli-work/intimate_test_3k.jsonl")
    ap.add_argument("--out", default="/home/bysx/nayeli-work/intimate_test_3k_preds.jsonl")
    ap.add_argument("--merged", default="/home/bysx/chat-llm/outputs/en-sft-intimate-v5-merged")
    ap.add_argument("--base", default="/home/bysx/chat-llm/outputs/en-sft-v1b-merged")
    ap.add_argument("--adapter", default="/home/bysx/chat-llm/outputs/en-sft-intimate-v5/final")
    ap.add_argument("--max-new-tokens", type=int, default=128)
    ap.add_argument("--resume", action="store_true")
    args = ap.parse_args()

    done: set[str] = set()
    if args.resume and Path(args.out).exists():
        for line in Path(args.out).open(encoding="utf-8"):
            try:
                done.add(json.loads(line)["uid"])
            except Exception:
                pass
        print(f"resume: {len(done)} done", flush=True)

    tok, model, path, use_adapter = load_model(args.merged, args.base, args.adapter)
    print(f"model={path} adapter={use_adapter}", flush=True)

    mode = "a" if args.resume else "w"
    t0 = time.time()
    n = 0
    with Path(args.out).open(mode, encoding="utf-8") as fout:
        for idx, line in enumerate(Path(args.src).open(encoding="utf-8")):
            o = json.loads(line)
            meta = o.get("meta") or {}
            phase = meta.get("phase", "?")
            uid = str(meta.get("uid") or f"intimate-test-{phase}-{idx:04d}")
            if uid in done:
                continue
            msgs = o.get("messages") or []
            # 去掉最后一条 assistant，留给模型生成
            prompt_msgs = []
            for m in msgs:
                if m.get("role") == "assistant" and m is msgs[-1]:
                    break
                prompt_msgs.append({"role": m["role"], "content": m.get("content") or ""})
            # 若最后不是 user，仍保证有 generation prompt
            while prompt_msgs and prompt_msgs[-1]["role"] == "assistant":
                prompt_msgs.pop()
            t1 = time.time()
            try:
                answer = gen_one(tok, model, prompt_msgs, args.max_new_tokens)
                err = ""
            except Exception as exc:
                answer, err = "", str(exc)
            fout.write(
                json.dumps(
                    {"uid": uid, "answer": answer, "error": err, "phase": phase, "latency_s": round(time.time() - t1, 3)},
                    ensure_ascii=False,
                )
                + "\n"
            )
            fout.flush()
            n += 1
            if n % 20 == 0:
                rate = n / max(time.time() - t0, 1e-6)
                print(f"gen {n} (+{len(done)} resumed) {rate:.2f} it/s last={answer[:60]!r}", flush=True)
    print(json.dumps({"wrote": n, "out": args.out, "sec": round(time.time() - t0, 1)}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()

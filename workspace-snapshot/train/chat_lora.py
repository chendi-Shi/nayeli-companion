#!/usr/bin/env python3
"""在 4090 上跟训好的床上 LoRA 对话。停在 <|im_end|>，不会把下一轮也写出来。

  /home/bysx/chat-llm/.venv/bin/python train/chat_lora.py
  /home/bysx/chat-llm/.venv/bin/python train/chat_lora.py --temperature 0
"""
from __future__ import annotations

import argparse
from pathlib import Path

DEFAULT_BASE = "/home/bysx/chat-llm/outputs/en-sft-v1b-merged"
DEFAULT_ADAPTER = "/home/bysx/chat-llm/outputs/en-sft-intimate-v9/final"
DEFAULT_PERSONA = "/home/bysx/nayeli-work/persona_intimate.txt"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=DEFAULT_BASE)
    ap.add_argument("--adapter", default=DEFAULT_ADAPTER)
    ap.add_argument("--persona", type=Path, default=Path(DEFAULT_PERSONA))
    ap.add_argument("--temperature", type=float, default=0.7)
    ap.add_argument("--max-new", type=int, default=64)
    a = ap.parse_args()

    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer

    system = a.persona.read_text(encoding="utf-8").replace(
        "{{SESSION}}", "phase=unknown; facts=none; note=none"
    ).strip()
    print(f"base {a.base}", flush=True)
    print(f"adapter {a.adapter}", flush=True)
    tok = AutoTokenizer.from_pretrained(a.base, trust_remote_code=True)
    model = AutoModelForCausalLM.from_pretrained(
        a.base, torch_dtype=torch.bfloat16, trust_remote_code=True
    )
    model = PeftModel.from_pretrained(model, a.adapter)
    model.to("cuda").eval()
    im_end = tok.convert_tokens_to_ids("<|im_end|>")
    stop_ids = [tok.eos_token_id]
    if isinstance(im_end, int) and im_end >= 0:
        stop_ids.append(im_end)

    history: list[dict[str, str]] = [{"role": "system", "content": system}]
    print("ready. 直接打字，/reset 清空，/quit 退出。", flush=True)
    while True:
        try:
            user = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not user:
            continue
        if user in {"/quit", "/exit"}:
            break
        if user == "/reset":
            history = [{"role": "system", "content": system}]
            print("(reset)", flush=True)
            continue
        history.append({"role": "user", "content": user})
        prompt = tok.apply_chat_template(history, tokenize=False, add_generation_prompt=True)
        inputs = tok(prompt, return_tensors="pt").to("cuda")
        gen = dict(
            max_new_tokens=a.max_new,
            pad_token_id=tok.pad_token_id or tok.eos_token_id,
            eos_token_id=stop_ids,
        )
        if a.temperature <= 0:
            gen.update(do_sample=False, temperature=None, top_p=None)
        else:
            gen.update(do_sample=True, temperature=a.temperature, top_p=0.9)
        with torch.inference_mode():
            out = model.generate(**inputs, **gen)
        new = out[0][inputs["input_ids"].shape[1] :]
        text = tok.decode(new, skip_special_tokens=True).split("<|im_end|>")[0].strip()
        history.append({"role": "assistant", "content": text})
        print(f"she> {text}", flush=True)


if __name__ == "__main__":
    main()

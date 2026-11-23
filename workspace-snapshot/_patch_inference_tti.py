#!/usr/bin/env python3
from pathlib import Path

path = Path("/home/bysx/agentloom/src/agentloom/inference.py")
text = path.read_text(encoding="utf-8")
old = '''    prompt = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
    inputs = tokenizer(prompt, return_tensors="pt").to(device)
    started = time.perf_counter()
    with _GEN_LOCK, torch.inference_mode():
        output = model.generate(
            **inputs,
'''
new = '''    prompt = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
    inputs = tokenizer(prompt, return_tensors="pt")
    # MiniCPM / 部分 fast tokenizer 会带上 token_type_ids，CausalLM.generate 不接受
    inputs.pop("token_type_ids", None)
    inputs = inputs.to(device)
    started = time.perf_counter()
    with _GEN_LOCK, torch.inference_mode():
        output = model.generate(
            **inputs,
'''
if "inputs.pop(\"token_type_ids\"" in text:
    print("already patched tti")
else:
    if old not in text:
        raise SystemExit("generate block not found")
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    print("patched token_type_ids")

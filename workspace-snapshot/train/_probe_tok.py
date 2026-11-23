#!/usr/bin/env python3
import json
from transformers import AutoTokenizer

tok = AutoTokenizer.from_pretrained(
    "/home/bysx/chat-llm/outputs/en-sft-v1b-merged", trust_remote_code=True
)
row = json.loads(open("/home/bysx/nayeli-work/train/data/intimate_v2.jsonl").readline())
msgs = row["messages"]
p = tok.apply_chat_template(msgs[:-1], tokenize=True, add_generation_prompt=True)
print("prompt type", type(p))
if isinstance(p, str):
    print("prompt str head", p[:120])
    ids = tok.encode(p, add_special_tokens=False)
    print("re-encode", type(ids), ids[:8])
else:
    print("prompt head", list(p)[:8], "elem", type(list(p)[0]))
a = tok.encode(msgs[-1]["content"], add_special_tokens=False)
print("ans", type(a), list(a)[:8] if not isinstance(a, str) else a)

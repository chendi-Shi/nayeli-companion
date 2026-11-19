#!/usr/bin/env python3
"""部署侧与训练同一套拼接：messages + apply_chat_template(+generation_prompt)。

训练：system+user(+history)+assistant  → loss 在 assistant
部署：system+user(+history)           → add_generation_prompt=True 再 generate
"""
from __future__ import annotations

from typing import Any


def build_generate_inputs(tokenizer, messages: list[dict[str, Any]], *, device=None):
    if not any(m.get("role") == "system" for m in messages):
        raise ValueError("deploy messages 必须含 system（与训练一致）")
    if messages and messages[-1].get("role") == "assistant":
        # 续写下一轮前应只保留到 user；调用方也可自行裁剪
        pass
    ids = tokenizer.apply_chat_template(
        messages,
        tokenize=True,
        add_generation_prompt=True,
        return_tensors="pt",
    )
    if device is not None:
        ids = ids.to(device)
    return ids

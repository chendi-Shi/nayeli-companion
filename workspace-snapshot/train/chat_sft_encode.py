#!/usr/bin/env python3
"""MiniCPM / messages JSONL → input_ids + assistant-only labels via chat template.

Rules (must match train & deploy):
  - system lives in messages[role=system], never a side field
  - text is built ONLY with tokenizer.apply_chat_template(...)
  - labels: system/user = -100; every assistant span (incl. turn-end) = trainable
  - MiniCPM chat_template has NO {% generation %} → do NOT rely on TRL
    assistant_only_loss without verifying the template

Multi-turn: one JSONL row may contain several user/assistant turns; loss is
applied on ALL assistant spans, not only the last one.
"""
from __future__ import annotations

from typing import Any


def as_id_list(tokenizer, x) -> list[int]:
    if isinstance(x, str):
        x = tokenizer.encode(x, add_special_tokens=False)
    if hasattr(x, "input_ids"):
        x = x["input_ids"]
    if hasattr(x, "tolist"):
        x = x.tolist()
    x = list(x)
    if x and isinstance(x[0], (list, tuple)):
        x = list(x[0])
    return [int(t) for t in x]


def apply_ids(tokenizer, messages: list[dict[str, Any]], *, add_generation_prompt: bool) -> list[int]:
    return as_id_list(
        tokenizer,
        tokenizer.apply_chat_template(
            messages,
            tokenize=True,
            add_generation_prompt=add_generation_prompt,
        ),
    )


def apply_text(tokenizer, messages: list[dict[str, Any]], *, add_generation_prompt: bool) -> str:
    out = tokenizer.apply_chat_template(
        messages,
        tokenize=False,
        add_generation_prompt=add_generation_prompt,
    )
    return out if isinstance(out, str) else str(out)


def encode_messages(
    tokenizer,
    messages: list[dict[str, Any]],
    *,
    max_len: int = 2048,
) -> dict[str, Any] | None:
    """Encode one conversational sample. Returns None if unusable."""
    if not messages or messages[-1].get("role") != "assistant":
        return None
    if not any(m.get("role") == "system" for m in messages):
        # system must enter the model text; reject silent omissions
        return None

    try:
        full_ids = apply_ids(tokenizer, messages, add_generation_prompt=False)
    except Exception:
        return None
    if not full_ids:
        return None

    labels = [-100] * len(full_ids)
    trainable = 0
    for i, msg in enumerate(messages):
        if msg.get("role") != "assistant":
            continue
        try:
            prompt_ids = apply_ids(tokenizer, messages[:i], add_generation_prompt=True)
            through_ids = apply_ids(tokenizer, messages[: i + 1], add_generation_prompt=False)
        except Exception:
            return None
        # through must be a prefix of the full conversation (template consistency)
        if len(through_ids) > len(full_ids) or full_ids[: len(through_ids)] != through_ids:
            # fallback: still try to unmask by locating prompt inside full
            start = len(prompt_ids)
            end = len(through_ids)
        else:
            start = len(prompt_ids)
            end = len(through_ids)
            if full_ids[:start] != prompt_ids and start <= len(full_ids):
                # prompt not exact prefix (rare); search content-only window
                start = max(0, end - max(1, len(as_id_list(tokenizer, tokenizer.encode(msg.get("content") or "", add_special_tokens=False))) + 4))
        start = max(0, min(start, len(full_ids)))
        end = max(start, min(end, len(full_ids)))
        for j in range(start, end):
            labels[j] = full_ids[j]
            trainable += 1

    if trainable == 0:
        return None

    if len(full_ids) > max_len:
        overflow = len(full_ids) - max_len
        full_ids = full_ids[overflow:]
        labels = labels[overflow:]
        if all(x == -100 for x in labels):
            return None

    return {
        "input_ids": full_ids,
        "labels": labels,
        "n_train_tokens": sum(1 for x in labels if x != -100),
        "n_tokens": len(full_ids),
    }


def mask_report(tokenizer, messages: list[dict[str, Any]], *, max_len: int = 2048) -> dict[str, Any]:
    """Human check: printed template text + which roles own trainable tokens."""
    text = apply_text(tokenizer, messages, add_generation_prompt=False)
    enc = encode_messages(tokenizer, messages, max_len=max_len)
    if enc is None:
        return {"ok": False, "text": text, "error": "encode failed / missing system / no assistant loss"}
    labels = enc["labels"]
    ids = enc["input_ids"]
    # rough role spans via successive prefixes
    spans = []
    for i, msg in enumerate(messages):
        role = msg.get("role")
        try:
            if role == "assistant":
                start = len(apply_ids(tokenizer, messages[:i], add_generation_prompt=True))
                end = len(apply_ids(tokenizer, messages[: i + 1], add_generation_prompt=False))
            else:
                start = 0 if i == 0 else len(apply_ids(tokenizer, messages[:i], add_generation_prompt=False))
                end = len(apply_ids(tokenizer, messages[: i + 1], add_generation_prompt=False))
        except Exception:
            continue
        # account for left truncation
        overflow = max(0, len(apply_ids(tokenizer, messages, add_generation_prompt=False)) - len(ids))
        start, end = start - overflow, end - overflow
        start, end = max(0, start), max(0, end)
        start, end = min(start, len(ids)), min(end, len(ids))
        n_loss = sum(1 for j in range(start, end) if j < len(labels) and labels[j] != -100)
        n_tok = max(0, end - start)
        spans.append({"role": role, "tokens": n_tok, "loss_tokens": n_loss})
    return {
        "ok": True,
        "text": text,
        "n_tokens": enc["n_tokens"],
        "n_train_tokens": enc["n_train_tokens"],
        "loss_ratio": round(enc["n_train_tokens"] / max(1, enc["n_tokens"]), 4),
        "spans": spans,
        "system_in_text": "system" in text or "<|im_start|>system" in text,
    }

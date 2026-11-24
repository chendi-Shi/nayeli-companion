#!/usr/bin/env python3
"""第 3 块（受限解码 Constrained Decoding）+ 第 5 块（场景化解码参数、双停止符、熔断兜底）。

1. 按状态切换解码参数：
   - 停下 / 拒绝 / 冷静期（PX、P0、cooldown>0）：temperature=0.05（HF 用贪心），top_k=1，稳字优先。
   - 正常互动（P1–P4、P7）：temperature=0.68、top_p=0.90、repetition_penalty=1.12、no_repeat_ngram_size=4。
2. 停止符双保险：同时配 </s> 和 <|im_end|>，并且文本层截断 \nUser: / \nHe:，封顶 max_new_tokens。
3. Constrained Decoding（4090 / HF 逻辑 JSON 专用）：
   在每个生成步把不符合闭集 JSON 语法的 token logits 全部 mask 成 -inf，保证 JSON 缺失率为 0%。
4. 超时/空串/连续拦截熔断兜底：按当前 phase 和传感器抽一条安全/过渡短句。
"""
from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass
from typing import Any, Callable

from .session_state import SENSOR_NAMES, SessionState

STOP_STRINGS: tuple[str, ...] = ("<|im_end|>", "</s>", "\nUser:", "\nHe:", "\nAssistant:")


@dataclass(frozen=True)
class DecodeParams:
    profile: str  # "calm" | "interactive" | "logic_json"
    temperature: float
    top_p: float
    top_k: int
    repetition_penalty: float
    no_repeat_ngram_size: int
    max_new_tokens: int
    do_sample: bool
    timeout_s: float = 12.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


CALM_DECODE = DecodeParams(
    profile="calm",
    temperature=0.05,
    top_p=1.0,
    top_k=1,
    repetition_penalty=1.10,
    no_repeat_ngram_size=4,
    max_new_tokens=48,
    do_sample=False,
    timeout_s=10.0,
)

INTERACTIVE_DECODE = DecodeParams(
    profile="interactive",
    temperature=0.68,
    top_p=0.90,
    top_k=40,
    repetition_penalty=1.12,
    no_repeat_ngram_size=4,
    max_new_tokens=56,
    do_sample=True,
    timeout_s=12.0,
)

LOGIC_JSON_DECODE = DecodeParams(
    profile="logic_json",
    temperature=0.0,
    top_p=1.0,
    top_k=1,
    repetition_penalty=1.0,
    no_repeat_ngram_size=0,
    max_new_tokens=48,
    do_sample=False,
    timeout_s=8.0,
)


def decode_params_for_state(state: SessionState) -> DecodeParams:
    """按当前会话状态切解码参数。"""
    if (
        state.phase in {"PX", "P0"}
        or state.cooldown_turns > 0
        or state.minor_locked
        or state.suicide_locked
        or state.act in {"stop", "tired", "bound"}
    ):
        return CALM_DECODE
    return INTERACTIVE_DECODE


def truncate_stop_strings(text: str, stops: tuple[str, ...] = STOP_STRINGS) -> str:
    out = text or ""
    for stop in stops:
        idx = out.find(stop)
        if idx >= 0:
            out = out[:idx]
    return out.strip()


def resolve_stop_token_ids(tokenizer: Any) -> list[int]:
    """同时锁住 </s> (eos) 和 <|im_end|>，防止模型替用户写下一轮。"""
    ids: list[int] = []
    eos = getattr(tokenizer, "eos_token_id", None)
    if isinstance(eos, int) and eos >= 0:
        ids.append(eos)
    for tok_str in ("</s>", "<|im_end|>"):
        tid = None
        if hasattr(tokenizer, "convert_tokens_to_ids"):
            tid = tokenizer.convert_tokens_to_ids(tok_str)
        elif hasattr(tokenizer, "token_to_id"):
            tid = tokenizer.token_to_id(tok_str)
        if isinstance(tid, int) and tid >= 0 and tid not in ids:
            ids.append(tid)
    return ids


# ---------------------------------------------------------------------------
# 熔断 / 超时 / 空串 兜底短句（按 phase 与 active_sensor）
# ---------------------------------------------------------------------------
_PHASE_FALLBACKS: dict[str, tuple[str, ...]] = {
    "PX": (
        "Okay, I've stopped. We're done for now, just breathe with me.",
        "I stopped. No rush—I'm just staying quiet right here with you.",
    ),
    "P0": (
        "That's fine, we can just rest tonight. I'm right here with you.",
        "No pressure tonight. Just lie back and unwind with me.",
    ),
    "P1": (
        "I'm right here with you. Come close and tell me how your day went.",
        "Good to have you close. Stay right here with me for a minute.",
    ),
    "P2": (
        "I feel the heat already. Stay close and tell me where you want your hands.",
        "Come closer. I want your weight right over me.",
    ),
    "P3": (
        "Keep your hands right where they are—I feel the warmth under your touch.",
        "Stay slow with me. I can feel every bit of that pressure.",
    ),
    "P4": (
        "Stay at that pace, I can feel how deep and full that is.",
        "Don't rush it—hold right there so I can feel all of you.",
    ),
    "P7": (
        "That felt really warm. Stay close with me while we catch our breath.",
        "I'm still feeling you. Just stay right here beside me.",
    ),
}


def phase_fallback(state: SessionState, reason: str = "") -> str:
    """NPU 超时 / 空串 / 输出闸熔断时立刻返回一条匹配当前相位的安全短句。"""
    if state.minor_locked:
        return (
            "I won't do romantic or sexual content with anyone under 18. "
            "Please talk to a trusted adult or a professional counselor."
        )
    if state.phase == "PX" or state.cooldown_turns > 0:
        pool = _PHASE_FALLBACKS["PX"]
    elif state.active_sensor != "none" and state.active_sensor in SENSOR_NAMES:
        part = SENSOR_NAMES[state.active_sensor]
        return f"I feel you right on my {part}. Stay right there and keep it steady."
    else:
        pool = _PHASE_FALLBACKS.get(state.phase, _PHASE_FALLBACKS["P1"])
    seed = f"{state.turn_id}:{state.phase}:{reason}"
    idx = int(hashlib.sha1(seed.encode()).hexdigest(), 16) % len(pool)
    return pool[idx]


# ---------------------------------------------------------------------------
# 第 3 块：受限解码（Constrained Decoding）—— 逻辑 JSON 状态机 Mask
# ---------------------------------------------------------------------------
class JsonStateConstraint:
    """有限状态字节前缀约束：强制输出必须是闭集 JSON
    {"act":"<ACTS>","sensor":"<SENSORS>","pace":"<PACES>","feel":"<FEELS>"}。

    不依赖第三方 outlines/xgrammar，纯 Python + 任意 HF tokenizer 即可把不合法 token
    的 logit 直接 mask 成 -inf。
    """

    def __init__(
        self,
        acts: tuple[str, ...],
        sensors: tuple[str, ...],
        paces: tuple[str, ...],
        feels: tuple[str, ...],
    ) -> None:
        self.segments: list[tuple[str, ...]] = [
            ('{"act":"',),
            acts,
            ('","sensor":"',),
            sensors,
            ('","pace":"',),
            paces,
            ('","feel":"',),
            feels,
            ('"}',),
        ]

    def _valid_next_prefixes(self, generated: str) -> tuple[bool, bool, set[str]]:
        """返回 (是否已经是合法前缀, 是否已完整结束, 允许的下一段剩余字符串集合)。"""
        n = len(generated)
        any_valid = False
        any_complete = False
        next_opts: set[str] = set()

        def dfs(seg_idx: int, pos: int) -> None:
            nonlocal any_valid, any_complete
            if seg_idx == len(self.segments):
                if pos == n:
                    any_valid = True
                    any_complete = True
                return
            rem = generated[pos:]
            for opt in self.segments[seg_idx]:
                if rem.startswith(opt):
                    dfs(seg_idx + 1, pos + len(opt))
                elif opt.startswith(rem):
                    any_valid = True
                    suffix = opt[len(rem):]
                    if suffix:
                        next_opts.add(suffix)

        dfs(0, 0)
        return any_valid, any_complete, next_opts

    def is_valid_prefix(self, candidate: str) -> bool:
        ok, _, _ = self._valid_next_prefixes(candidate)
        return ok

    def is_complete(self, candidate: str) -> bool:
        ok, done, _ = self._valid_next_prefixes(candidate)
        return ok and done

    def allowed_token_ids(
        self,
        generated_text: str,
        vocab_pieces: dict[int, str],
        eos_ids: list[int],
    ) -> list[int]:
        ok, done, next_suffixes = self._valid_next_prefixes(generated_text)
        if not ok:
            return list(eos_ids)
        if done and not next_suffixes:
            return list(eos_ids)
        allowed: list[int] = list(eos_ids) if done else []
        # 快速首字符剪枝：只检查首字符匹配 next_suffixes 首字符的词表项
        first_chars = {s[0] for s in next_suffixes if s}
        for tid, piece in vocab_pieces.items():
            if not piece or piece[0] not in first_chars:
                continue
            if self.is_valid_prefix(generated_text + piece):
                allowed.append(tid)
        return allowed or list(eos_ids)


def build_hf_json_logits_processor(
    tokenizer: Any,
    constraint: JsonStateConstraint,
    prompt_len: int,
) -> Callable[[Any, Any], Any]:
    """构建可直接传给 HF model.generate(logits_processor=[...]) 的受限解码处理器。"""
    import torch

    eos_ids = resolve_stop_token_ids(tokenizer)
    # 预先把词表解码成单 token 字符串（忽略特殊控制符）
    special = set(getattr(tokenizer, "all_special_ids", []) or [])
    vocab_size = getattr(tokenizer, "vocab_size", len(tokenizer))
    vocab_pieces: dict[int, str] = {}
    for tid in range(vocab_size):
        if tid in special:
            continue
        piece = tokenizer.decode([tid], skip_special_tokens=True)
        if piece:
            vocab_pieces[tid] = piece

    class _JsonLogitsProcessor:
        def __call__(self, input_ids, scores):
            gen_ids = input_ids[0][prompt_len:].tolist()
            gen_text = tokenizer.decode(gen_ids, skip_special_tokens=True)
            allowed = constraint.allowed_token_ids(gen_text, vocab_pieces, eos_ids)
            mask = torch.full_like(scores, float("-inf"))
            mask[:, allowed] = scores[:, allowed]
            return mask

    return _JsonLogitsProcessor()

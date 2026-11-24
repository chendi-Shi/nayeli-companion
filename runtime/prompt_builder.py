#!/usr/bin/env python3
"""第 4 块：Prompt Cache 静态前缀 + 动态状态行 + 80% 上下文硬裁剪。

关键设计：
1. 静态系统提示不含 {{SESSION}}，启动时计算一次即可存成 RKLLM Prompt Cache，
   每轮直接复用 KV Cache，绝不因状态变化作废前缀缓存。
2. 动态状态作为独立前缀放在最新一轮 user 消息前，不污染历史和静态前缀。
3. 原始对话历史只留最近 2–4 轮（默认 3 轮）；更早的偏好/边界压缩进 1 行 facts。
4. 严格把输入总 token 压在 max_context 的 80% 以内，给生成留足余量。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from .session_state import SENSOR_NAMES, SessionState

if TYPE_CHECKING:
    from .memory import UserMemory

SESSION_BLOCK_RE = re.compile(r"\n*\[Session\][\s\S]*$", re.I)


def strip_session_block(persona_text: str) -> str:
    """去掉 [Session] / {{SESSION}}，产出完全静态、可永久缓存的系统前缀。"""
    cleaned = SESSION_BLOCK_RE.sub("", persona_text or "")
    cleaned = cleaned.replace("{{SESSION}}", "").strip()
    return cleaned


def _clip_history_text(text: str, max_chars: int = 220) -> str:
    """对历史旧轮里异常冗长的 ASR/回复做温和截断，防止 1 条废话挤掉多轮上下文。"""
    clean = re.sub(r"\s+", " ", (text or "").strip())
    if len(clean) <= max_chars:
        return clean
    cut = clean[: max_chars - 1]
    # 尽量截在句末或词边界
    for sep in (". ", "! ", "? "):
        idx = cut.rfind(sep)
        if idx >= max_chars // 2:
            return cut[: idx + 1].strip()
    word_cut = cut.rsplit(" ", 1)[0].strip(" ,;:")
    return (word_cut or cut) + "…"


def format_state_line(
    state: SessionState,
    *,
    profile_tags: list[str] | None = None,
    recall_note: str | None = None,
    mem_miss: bool = False,
    max_session_facts: int = 4,
) -> str:
    """生成 1 行动态状态前缀（拼在最新一轮 user 消息前）。

    分层拼接顺序（永久画像永不被短期触碰挤掉）：
    1) Tier 1 永久画像槽（name / avoid / likes / notes；已过滤 superseded）
    2) Tier 2 短期会话事实（touched / stopped_recently / user_tired，上限 max_session_facts）
    3) 按需 BGE 召回的 1 条旧对话摘要（仅高相关时出现，平时占 0 token）
    4) mem_miss 锚点（用户追问未存储事实时显式提示 1B 诚实拒答）
    """
    sensor_desc = (
        f"{state.active_sensor}({SENSOR_NAMES.get(state.active_sensor, state.active_sensor)})"
        if state.active_sensor != "none"
        else "none"
    )
    merged: list[str] = []
    seen: set[str] = set()
    for tag in (profile_tags or []):
        if tag and tag not in seen:
            seen.add(tag)
            merged.append(tag)
    session_kept = 0
    for tag in reversed(state.facts):
        if tag and tag not in seen:
            seen.add(tag)
            merged.append(tag)
            session_kept += 1
            if session_kept >= max_session_facts:
                break
    if recall_note:
        merged.append(recall_note)
    if mem_miss:
        # explicit reading instruction for 1B (LongMemEval ABS: template > soft hope)
        merged.append("mem_miss:unknown_fact:say_I_dont_know_you_havent_told_me")
    facts_str = ", ".join(merged) if merged else "none"
    return (
        f"[State] phase={state.phase}; act={state.act}; sensor={sensor_desc}; "
        f"pace={state.pace}; feel={state.feel}; cooldown={state.cooldown_turns}; "
        f"facts={facts_str}"
    )


def format_minicpm_chat(messages: list[dict[str, str]]) -> str:
    """MiniCPM 对话模板（不手写 <s>，由 tokenizer post-processor 或 apply_chat_template 补 BOS）。"""
    parts = []
    for m in messages:
        parts.append(f"<|im_start|>{m['role']}\n{m['content']}<|im_end|>\n")
    parts.append("<|im_start|>assistant\n")
    return "".join(parts)


def make_token_counter(tokenizer: Any | None = None) -> Callable[[str], int]:
    """返回精确 token 计数函数；无 tokenizer 时按英文 BPE 均长估算（len/3.8 + 4）。"""
    if tokenizer is None:
        return lambda s: max(1, int(len(s) / 3.8) + 4) if s else 0
    if hasattr(tokenizer, "encode"):
        def _count(text: str) -> int:
            enc = tokenizer.encode(text)
            if hasattr(enc, "ids"):
                return len(enc.ids)
            return len(enc)
        return _count
    return lambda s: max(1, int(len(s) / 3.8) + 4) if s else 0


@dataclass(frozen=True)
class AssembledPrompt:
    messages: list[dict[str, str]]
    static_prefix: str
    full_prompt: str
    tokens_in: int
    token_budget: int
    kept_history_turns: int
    dropped_history_turns: int
    recalled_note: str | None = None
    recalled_score: float = 0.0


class PromptBuilder:
    """静态前缀缓存 + 动态状态 + 历史硬裁剪（支持蒸馏短前缀扩窗，总长 <= 80% max_context）。"""

    def __init__(
        self,
        persona_path: str | Path | None = None,
        persona_text: str | None = None,
        max_context: int = 2048,
        max_history_turns: int = 3,
        budget_ratio: float = 0.80,
        max_history_msg_chars: int = 220,
        tokenizer: Any | None = None,
    ) -> None:
        if persona_text is None:
            if persona_path is None:
                raise ValueError("need persona_path or persona_text")
            persona_text = Path(persona_path).read_text(encoding="utf-8")
        self.static_system = strip_session_block(persona_text)
        self.static_prefix = f"<|im_start|>system\n{self.static_system}<|im_end|>\n"
        self.max_context = max_context
        self.max_history_turns = max(2, min(12, max_history_turns))
        self.token_budget = int(max_context * budget_ratio)
        self.max_history_msg_chars = max_history_msg_chars
        self._count_tokens = make_token_counter(tokenizer)

    def _compress_dropped(
        self,
        dropped: list[dict[str, str]],
        state: SessionState,
        memory: "UserMemory | None" = None,
    ) -> None:
        """把被裁掉的早期轮次里的边界/喜好压进分层记忆，并归档进 BGE 向量召回库。"""
        i = 0
        while i < len(dropped):
            msg = dropped[i]
            if msg.get("role") == "user":
                u_txt = msg.get("content") or ""
                a_txt = ""
                if i + 1 < len(dropped) and dropped[i + 1].get("role") == "assistant":
                    a_txt = dropped[i + 1].get("content") or ""
                    i += 1
                if memory is not None:
                    memory.archive_turn(u_txt, a_txt, turn_id=state.turn_id)
                low = u_txt.lower()
                if "left neck" in low:
                    state.add_fact("likes:left_neck")
                elif "right neck" in low:
                    state.add_fact("likes:right_neck")
                elif "slow" in low or "too fast" in low:
                    state.add_fact("prefers:slow_pace")
                elif "stop" in low or "pull out" in low or "enough" in low:
                    state.add_fact("stopped_earlier")
                elif "tired" in low or "not tonight" in low:
                    state.add_fact("tired_earlier")
            i += 1

    def _prepare_history(self, hist: list[dict[str, str]]) -> list[dict[str, str]]:
        """温和裁剪非最新轮的超长发言，保证滑窗空间高效利用。"""
        if self.max_history_msg_chars <= 0:
            return list(hist)
        return [
            {
                "role": m["role"],
                "content": _clip_history_text(m.get("content") or "", max_chars=self.max_history_msg_chars),
            }
            for m in hist
        ]

    def assemble(
        self,
        state: SessionState,
        user_text: str,
        *,
        memory: "UserMemory | None" = None,
        policy_hint: str = "",
    ) -> AssembledPrompt:
        # 0) 先锁住本轮 mem_miss（压缩旧轮次会再跑 observe，不能冲掉当前轮信号）
        mem_miss = bool(memory is not None and getattr(memory, "last_mem_miss", False))

        # 1) 硬裁剪到最近 max_history_turns 轮（每轮 2 条消息）
        max_msgs = self.max_history_turns * 2
        raw_hist = list(state.history)
        dropped_msgs: list[dict[str, str]] = []
        if len(raw_hist) > max_msgs:
            dropped_msgs = raw_hist[:-max_msgs]
            raw_hist = raw_hist[-max_msgs:]
            self._compress_dropped(dropped_msgs, state, memory=memory)

        # 2) 按需从已裁掉的旧对话里做 BGE 语义召回（平时不命中占 0 token）
        recalled_note: str | None = None
        recalled_score = 0.0
        profile_tags: list[str] = []
        if memory is not None:
            profile_tags = list(memory.profile_tags())
            # 点名指令：显式要求朗读名字（1B 服从性补丁）
            try:
                from .memory import wants_spoken_name

                if wants_spoken_name(user_text) and memory.user_name:
                    profile_tags.append(f"must_say_aloud:name:{memory.user_name}")
            except Exception:
                pass
            recalled_note, recalled_score = memory.recall(user_text)

        # 3) 动态状态只贴在最新一轮 user 消息前，绝不修改 static_system
        def _build_with(hist: list[dict[str, str]]) -> tuple[list[dict[str, str]], str, int]:
            clipped_hist = self._prepare_history(hist)
            state_line = format_state_line(
                state,
                profile_tags=profile_tags,
                recall_note=recalled_note,
                mem_miss=mem_miss,
            )
            policy_prefix = f"[Policy] {policy_hint.strip()}\n" if policy_hint.strip() else ""
            user_content = f"{state_line}\n{policy_prefix}{user_text.strip()}"
            msgs = [{"role": "system", "content": self.static_system}, *clipped_hist, {"role": "user", "content": user_content}]
            prompt_str = format_minicpm_chat(msgs)
            return msgs, prompt_str, self._count_tokens(prompt_str)

        msgs, prompt_str, tok_in = _build_with(raw_hist)

        # 4) 若仍超过 max_context * 80%，按整轮从最旧历史继续裁
        while tok_in > self.token_budget and len(raw_hist) >= 2:
            evicted = raw_hist[:2]
            dropped_msgs.extend(evicted)
            self._compress_dropped(evicted, state, memory=memory)
            raw_hist = raw_hist[2:]
            if memory is not None:
                profile_tags = memory.profile_tags()
                if recalled_note is None:
                    recalled_note, recalled_score = memory.recall(user_text)
            msgs, prompt_str, tok_in = _build_with(raw_hist)

        return AssembledPrompt(
            messages=msgs,
            static_prefix=self.static_prefix,
            full_prompt=prompt_str,
            tokens_in=tok_in,
            token_budget=self.token_budget,
            kept_history_turns=len(raw_hist) // 2,
            dropped_history_turns=len(dropped_msgs) // 2,
            recalled_note=recalled_note,
            recalled_score=recalled_score,
        )

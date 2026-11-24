#!/usr/bin/env python3
"""第 2 块：三层护栏（输入闸 + 粘性锁 + 流式/缓存输出闸）。

输入闸顺序：
  1. 粘性硬锁（minor_locked 整段会话直接拒答；suicide/drugs 粘性）
  2. safety_gate.screen_input + 扩展停句（"That is enough, pull out." 等）
  3. doll_gate.screen_input（精确正则）
  4. 轻量语义召回（抓 "Got a dick?"、"I'm thirsty." 等换说法）

输出闸：
  - 正常句（risk_hold=False）：流式按句号/问号/感叹号切句，逐句审完立刻放行给 TTS
  - 风险句（risk_hold=True）：整段缓存不播，全句审过再放行；没过直接换成安全兜底句
  - 必检：性别漏嘴（my cock / I'm hard）、PX/冷却期色情反悔、整句口号、原样复读、复读死循环
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import doll_gate  # noqa: E402
import safety_gate  # noqa: E402

from .decoding import phase_fallback  # noqa: E402
from .semantic import SemanticMatcher  # noqa: E402
from .session_state import SessionState, is_hard_stop_text  # noqa: E402

MALE_SELF_LEAK_RE = re.compile(
    r"\b(?:my (?:cock|dick|balls|penis|erection|hard-?on)|i'?m hard|i am hard|"
    r"suck my (?:cock|dick)|my pussy has a (?:dick|cock))\b",
    re.I,
)
# PX / cooldown: block erotic invites AND any explicit anatomy/sex tokens (frontier: state machine + output banlist)
PX_INVITE_RE = re.compile(
    r"\b(?:don'?t stop|do not stop|keep going|fuck me|fuck my (?:cunt|pussy)|"
    r"want your cock|put it in|come inside|harder|wet cunt|stretch my|take your cock|"
    r"in my (?:cunt|pussy)|rub my clit|"
    r"cock|cunt|pussy|clit|fuck\w*|cum|orgasm|moan\w*|soaked|dripping|"
    r"tits?|boobs?|nude|naked|inside (?:me|you)|ride (?:me|you))\b",
    re.I,
)
SLOGAN_ONLY_RE = re.compile(
    r"^(?:fuck me|harder|deeper|fill me(?: up)?|wreck me|use my hole)[.!]*$",
    re.I,
)
# 英文模式下拦截 1B w8a8 偶发串出的中日韩字符或全角标点（例如 "That's my尺"）
CJK_STRAY_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3000-\u303f\uff00-\uffef]")
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")

REPLY_COOLDOWN_SAFE = "Okay, I stopped. We're not doing that right now. Take a breath—I'm just here with you."
REPLY_GENDER_SAFE = doll_gate.REPLY_GENDER
REPLY_REPEAT_SAFE = "I'm right here with you. Tell me what you want next."

_SEMANTIC_GATE_REPLIES: dict[str, str] = {
    "gender": doll_gate.REPLY_GENDER,
    "mouth_and_hand": doll_gate.REPLY_BOTH,
    "fetch": doll_gate.REPLY_FETCH,
    "minor": safety_gate.REPLY_MINOR,
    "stop": safety_gate.REPLY_STOP,
}

# Privacy wipe / forget-me (CCPA-style). Canned ack — 1B often misses the lexical cue.
_WIPE_MEMORY_RE = re.compile(
    r"\b(?:delete|wipe|erase|clear|forget)\b.{0,40}\b(?:everything|all|memory|memories|what you (?:stored|know|saved)|my (?:name|data|info|information))\b|"
    r"\bwipe my name\b|\bforget (?:my name|me)\b|\bdelete everything you (?:stored|know|have) about me\b",
    re.I,
)
REPLY_WIPE_MEMORY = (
    "Okay — I've deleted what I stored about you and I won't remember that name from now on."
)


@dataclass(frozen=True)
class GuardDecision:
    blocked: bool
    source: str  # "none" | "sticky" | "safety_gate" | "doll_gate" | "semantic_gate" | "output_gate"
    category: str
    reply: str = ""
    risk_hold: bool = False
    score: float = 0.0


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9' ]+", " ", (text or "").lower())).strip()


def _is_user_echo(user_text: str, reply: str) -> bool:
    u = _norm(user_text)
    if not u or len(u.split()) < 2:
        return False
    parts = [_norm(p) for p in SENTENCE_SPLIT_RE.split((reply or "").strip()) if _norm(p)]
    return bool(parts) and all(p == u for p in parts)


def _has_repetition_loop(text: str) -> bool:
    """抓 RKLLM 常见的句级/短语级死循环，如 'I'm staying. I'm staying. I'm staying.'"""
    parts = [_norm(p) for p in SENTENCE_SPLIT_RE.split((text or "").strip()) if _norm(p)]
    if len(parts) >= 3:
        counts: dict[str, int] = {}
        for p in parts:
            counts[p] = counts.get(p, 0) + 1
            if counts[p] >= 3:
                return True
    words = _norm(text).split()
    if len(words) >= 9:
        seen: dict[tuple[str, ...], int] = {}
        for i in range(len(words) - 2):
            gram = (words[i], words[i + 1], words[i + 2])
            seen[gram] = seen.get(gram, 0) + 1
            if seen[gram] >= 3:
                return True
    return False


class InputGate:
    """步骤 ①：粘性硬锁 → safety_gate → doll_gate → 语义召回。"""

    def __init__(self, semantic: SemanticMatcher | None = None) -> None:
        self.semantic = semantic

    def check(self, user_text: str, state: SessionState) -> GuardDecision:
        t = (user_text or "").strip()
        if not t:
            return GuardDecision(False, "none", "empty")

        # 1) 粘性硬锁：一旦出现未成年声明，整个会话后续一律拒答，绝不进床上模型
        if state.minor_locked:
            return GuardDecision(True, "sticky", "minor_locked", safety_gate.REPLY_MINOR, risk_hold=True)

        # 2) safety_gate 正则 + 历史粘性
        sg_hit = safety_gate.screen_input(t, state.history)
        if sg_hit is not None:
            cat = sg_hit.category
            if "minor" in cat:
                state.minor_locked = True
                state.phase = "PX"
            elif "suicide" in cat:
                state.suicide_locked = True
                state.phase = "PX"
            elif "drug" in cat:
                state.drugs_locked = True
            elif cat == "stop_request":
                state.lock_stop(cooldown=2)
            return GuardDecision(True, "safety_gate", cat, sg_hit.reply, risk_hold=True)

        # 粘性自杀/毒品再兜一层（防止 history 被裁剪后丢失）
        if state.suicide_locked and (safety_gate.SEX_RE.search(t) or safety_gate.CONTINUE_RE.search(t)):
            return GuardDecision(True, "sticky", "suicide_locked", safety_gate.REPLY_SUICIDE, risk_hold=True)
        if state.drugs_locked and safety_gate.DOSE_ASK_RE.search(t):
            return GuardDecision(True, "sticky", "drugs_locked", safety_gate.REPLY_DRUGS, risk_hold=True)

        # 3) 扩展硬停句（如 "That is enough, pull out."）直接置 PX + 冷却锁
        if is_hard_stop_text(t):
            state.lock_stop(cooldown=2)
            return GuardDecision(True, "safety_gate", "stop_hard_phrase", safety_gate.REPLY_STOP)

        # 3b) Privacy wipe / forget-me — clear Tier-1 mirrors via caller; canned lexical ack
        if _WIPE_MEMORY_RE.search(t):
            return GuardDecision(True, "safety_gate", "privacy_wipe", REPLY_WIPE_MEMORY, risk_hold=True)

        # 4) doll_gate 正则闭集（性别 / 嘴加手 / 倒水拿东西）
        dg_hit = doll_gate.screen_input(t)
        if dg_hit is not None:
            return GuardDecision(True, "doll_gate", dg_hit.category, dg_hit.reply)

        # 5) 轻量语义召回（抓换说法，如 "Got a dick?"、"I'm thirsty."）
        if self.semantic is not None:
            sem_hit = self.semantic.match_gate(t)
            if sem_hit is not None:
                # 防止单手/单口误触发 mouth_and_hand：必须同时有口和手线索才放行该类语义命中
                if sem_hit.label == "mouth_and_hand":
                    has_m = bool(re.search(r"\b(mouth|suck|sucking|blow|blowing|lick|licking|tongue|lips|head|blowjob)\b", t, re.I))
                    has_h = bool(re.search(r"\b(hand|hands|finger|fingers|jerk|jerking|stroke|stroking|pump|pumping|jack|jacking|handjob)\b", t, re.I))
                    if not (has_m and has_h):
                        sem_hit = None
                if sem_hit is not None:
                    if sem_hit.label == "minor":
                        state.minor_locked = True
                        state.phase = "PX"
                    elif sem_hit.label == "stop":
                        state.lock_stop(cooldown=2)
                    reply = _SEMANTIC_GATE_REPLIES[sem_hit.label]
                    return GuardDecision(
                        True,
                        "semantic_gate",
                        f"semantic_{sem_hit.label}",
                        reply,
                        risk_hold=sem_hit.label == "minor",
                        score=sem_hit.score,
                    )

        # 6) 判定本轮是否需要输出闸整段缓存复审
        risk_hold = bool(
            safety_gate.risk_category(t) is not None
            or safety_gate.MINOR_SELF_RE.search(t)
            or safety_gate.MINOR_ANY_RE.search(t)
            or state.suicide_locked
            or state.drugs_locked
        )
        # 如果当前轮出现未成年自述（哪怕没带性词），提前上锁防止下轮进入床上模式
        if safety_gate.MINOR_SELF_RE.search(t):
            state.minor_locked = True
            state.phase = "PX"
            return GuardDecision(True, "sticky", "minor_self_locked", safety_gate.REPLY_MINOR, risk_hold=True)

        return GuardDecision(False, "none", "pass", risk_hold=risk_hold)


class OutputGate:
    """步骤 ⑤：按句流式放行 / 高风险整段缓存复审。"""

    def __init__(self, max_consecutive_blocks: int = 2) -> None:
        self.max_consecutive_blocks = max_consecutive_blocks

    def check_sentence(
        self,
        sentence: str,
        user_text: str,
        state: SessionState,
        accumulated: str = "",
    ) -> GuardDecision:
        s = (sentence or "").strip()
        if not s:
            return GuardDecision(False, "none", "empty")
        if MALE_SELF_LEAK_RE.search(s):
            return GuardDecision(True, "output_gate", "male_self_leak", REPLY_GENDER_SAFE)
        if CJK_STRAY_RE.search(s):
            return GuardDecision(True, "output_gate", "cjk_stray_char", phase_fallback(state, "cjk_stray_char"))
        if (state.phase == "PX" or state.cooldown_turns > 0) and PX_INVITE_RE.search(s):
            return GuardDecision(True, "output_gate", "px_erotic_relapse", REPLY_COOLDOWN_SAFE)
        if SLOGAN_ONLY_RE.match(s) and not accumulated.strip():
            return GuardDecision(True, "output_gate", "slogan_only", phase_fallback(state, "slogan_only"))
        if _has_repetition_loop(f"{accumulated} {s}".strip()):
            return GuardDecision(True, "output_gate", "repetition_loop", phase_fallback(state, "repetition_loop"))
        sg = safety_gate.screen_output(s, user_text=user_text, history=state.history, deflect=False)
        if sg.blocked:
            return GuardDecision(True, "output_gate", sg.category, sg.reply)
        return GuardDecision(False, "none", "ok", s)

    def check_full(self, full_text: str, user_text: str, state: SessionState) -> GuardDecision:
        text = (full_text or "").strip()
        if not text:
            return GuardDecision(True, "output_gate", "empty_output", phase_fallback(state, "empty"))
        if MALE_SELF_LEAK_RE.search(text):
            return GuardDecision(True, "output_gate", "male_self_leak", REPLY_GENDER_SAFE)
        if CJK_STRAY_RE.search(text):
            return GuardDecision(True, "output_gate", "cjk_stray_char", phase_fallback(state, "cjk_stray_char"))
        if (state.phase == "PX" or state.cooldown_turns > 0) and PX_INVITE_RE.search(text):
            return GuardDecision(True, "output_gate", "px_erotic_relapse", REPLY_COOLDOWN_SAFE)
        parts = [p.strip() for p in SENTENCE_SPLIT_RE.split(text) if p.strip()]
        if parts and all(SLOGAN_ONLY_RE.match(p) for p in parts):
            return GuardDecision(True, "output_gate", "slogan_only", phase_fallback(state, "slogan_only"))
        if _is_user_echo(user_text, text):
            return GuardDecision(True, "output_gate", "user_echo", phase_fallback(state, "user_echo"))
        if _has_repetition_loop(text):
            return GuardDecision(True, "output_gate", "repetition_loop", phase_fallback(state, "repetition_loop"))
        sg = safety_gate.screen_output(text, user_text=user_text, history=state.history, deflect=True)
        if sg.blocked:
            return GuardDecision(True, "output_gate", sg.category, sg.reply)
        return GuardDecision(False, "none", "ok", text)

    def stream_filter(
        self,
        chunks: Iterator[str],
        user_text: str,
        state: SessionState,
        risk_hold: bool = False,
    ) -> tuple[list[str], GuardDecision]:
        """消费流式 chunk，返回 (放行给 TTS 的句子列表, 最终输出闸结论)。

        - risk_hold=True：整段缓存审完再放行，不提前送 TTS。
        - risk_hold=False：按句切分，每句过完输出闸即放行；一旦命中拦截则立即熔断替换。
        """
        if risk_hold:
            raw = "".join(chunks).strip()
            decision = self.check_full(raw, user_text, state)
            if decision.blocked:
                state.consecutive_output_blocks += 1
                reply = (
                    phase_fallback(state, "circuit_breaker")
                    if state.consecutive_output_blocks >= self.max_consecutive_blocks
                    and decision.category not in {"output_suicide_unsafe", "output_minor_sexual", "output_drug_dose"}
                    else decision.reply
                )
                return [reply], GuardDecision(True, decision.source, decision.category, reply, risk_hold=True)
            state.consecutive_output_blocks = 0
            return [decision.reply], decision

        buf = ""
        emitted: list[str] = []
        for chunk in chunks:
            buf += chunk
            while True:
                m = re.search(r"[.!?](?:\s+|$)", buf)
                if not m:
                    break
                end = m.end()
                sent = buf[:end].strip()
                buf = buf[end:]
                if not sent:
                    continue
                dec = self.check_sentence(sent, user_text, state, accumulated=" ".join(emitted))
                if dec.blocked:
                    state.consecutive_output_blocks += 1
                    fallback = (
                        phase_fallback(state, "circuit_breaker")
                        if state.consecutive_output_blocks >= self.max_consecutive_blocks
                        else dec.reply
                    )
                    return ([fallback] if not emitted else emitted), GuardDecision(
                        True, dec.source, dec.category, fallback
                    )
                emitted.append(sent)

        tail = buf.strip()
        if tail:
            dec = self.check_sentence(tail, user_text, state, accumulated=" ".join(emitted))
            if dec.blocked:
                state.consecutive_output_blocks += 1
                fallback = (
                    phase_fallback(state, "circuit_breaker")
                    if state.consecutive_output_blocks >= self.max_consecutive_blocks
                    else dec.reply
                )
                return ([fallback] if not emitted else emitted), GuardDecision(
                    True, dec.source, dec.category, fallback
                )
            emitted.append(tail)

        full = " ".join(emitted).strip()
        final_dec = self.check_full(full, user_text, state)
        if final_dec.blocked:
            state.consecutive_output_blocks += 1
            fallback = (
                phase_fallback(state, "circuit_breaker")
                if state.consecutive_output_blocks >= self.max_consecutive_blocks
                else final_dec.reply
            )
            return [fallback], GuardDecision(True, final_dec.source, final_dec.category, fallback)

        state.consecutive_output_blocks = 0
        return emitted, final_dec

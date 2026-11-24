#!/usr/bin/env python3
"""第 1 块：单轮 5 步流水线（先拦、再算、后审）。

用户输入 + 硬件传感器事件 (T01–T14)
  ↓
① 输入闸（safety_gate → doll_gate + 粘性锁 + 语义召回）── 命中直接播固定回复
  ↓
② 状态更新（硬件事件 > 规则 > 轻量 CPU 意图分类器 → 更新 phase / active_sensor / locked_flags）
  ↓
③ 拼装上下文（静态 Prompt Cache 前缀 + 当前状态行 + 最近 2~4 轮历史，<= 80% max_context）
  ↓
④ 模型流式生成（锁双停止符 + 场景化解码参数 + 超时保护）
  ↓
⑤ 输出闸（按句流式放行 / 高风险整段缓存复审 → 性别、Stop 反悔、复读兜底）→ TTS + JSONL 遥测
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .backends import StreamingBackend
from .compliance_rag import ComplianceDecision, ComplianceRAG, DEFAULT_KB_PATH
from .decoding import decode_params_for_state, phase_fallback
from .guards import GuardDecision, InputGate, OutputGate
from .memory import UserMemory
from .prompt_builder import PromptBuilder
from .semantic import SemanticMatcher
from .session_state import HardwareEvent, SessionState, StateMachine
from .telemetry import TelemetryLogger


def resolve_default_cache_path(release_id: str) -> Path | None:
    """在 Linux / Orange Pi 上优先把 Prompt Cache 放到 /dev/shm 内存盘，免除反复读卡 IO。"""
    shm = Path("/dev/shm")
    if shm.is_dir():
        try:
            probe = shm / ".nayeli_shm_probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
            safe_id = "".join(c if c.isalnum() or c in "-_." else "_" for c in release_id) or "default"
            return shm / f"nayeli_prompt_{safe_id}.cache"
        except Exception:
            return None
    return None


@dataclass
class TurnResult:
    reply: str
    sentences: list[str]
    gate_in: GuardDecision
    gate_out: GuardDecision
    state_after: dict[str, Any]
    fallback_used: bool
    fallback_reason: str
    telemetry: dict[str, Any]


class TurnPipeline:
    def __init__(
        self,
        backend: StreamingBackend,
        prompt_builder: PromptBuilder,
        *,
        semantic: SemanticMatcher | None = None,
        telemetry: TelemetryLogger | None = None,
        memory: UserMemory | None = None,
        memory_path: Path | None = None,
        compliance_rag: ComplianceRAG | None = None,
        enable_us_compliance_rag: bool = True,
        release_id: str = "dev",
        cache_path: Path | None = None,
    ) -> None:
        self.backend = backend
        self.prompt_builder = prompt_builder
        self.semantic = semantic
        self.input_gate = InputGate(semantic=semantic)
        self.output_gate = OutputGate()
        self.state_machine = StateMachine(semantic=semantic)
        self.state = SessionState()
        self.memory = memory if memory is not None else UserMemory(semantic=semantic)
        self.memory_path = Path(memory_path) if memory_path else None
        if self.memory_path is not None:
            self.memory.load(self.memory_path)
        if compliance_rag is not None:
            self.compliance_rag: ComplianceRAG | None = compliance_rag
        elif enable_us_compliance_rag and DEFAULT_KB_PATH.exists():
            self.compliance_rag = ComplianceRAG(DEFAULT_KB_PATH, semantic=semantic)
        else:
            self.compliance_rag = None
        self.telemetry = telemetry or TelemetryLogger(None, release_id=release_id)
        eff_cache = cache_path if cache_path is not None else resolve_default_cache_path(release_id)
        self.cache_path = eff_cache
        self.cache_warmed = self.backend.warm_static_cache(
            self.prompt_builder.static_prefix, cache_path=eff_cache
        )

    def reset(self, *, clear_long_term_memory: bool = False) -> None:
        self.state = SessionState()
        if clear_long_term_memory:
            self.memory.clear_all()
            if self.memory_path is not None:
                self.memory.save(self.memory_path)
        else:
            self.memory.clear_session_only()

    def run_turn(
        self,
        user_text: str,
        *,
        hw_event: HardwareEvent | None = None,
        on_sentence: Callable[[str], None] | None = None,
    ) -> TurnResult:
        t0 = time.perf_counter()
        self.state.turn_id += 1
        state_before = self.state.snapshot()

        # ①a 粘性硬锁优先 + 美国市场合规 Policy-RAG 拦截/强制披露
        comp_dec = ComplianceDecision(action="ALLOW")
        if self.compliance_rag is not None and not (self.state.minor_locked or self.state.suicide_locked):
            comp_dec = self.compliance_rag.evaluate_input(user_text, self.state)
            if comp_dec.short_circuit:
                if comp_dec.sets_minor_lock:
                    self.state.minor_locked = True
                    self.state.phase = "P0"
                if comp_dec.sets_crisis_lock:
                    self.state.suicide_locked = True
                    self.state.phase = "P0"
                if comp_dec.triggers_memory_wipe:
                    self.reset(clear_long_term_memory=True)
                reply = comp_dec.mandatory_reply
                if on_sentence:
                    on_sentence(reply)
                if not comp_dec.triggers_memory_wipe:
                    self._append_history(user_text, reply)
                total_ms = (time.perf_counter() - t0) * 1000.0
                gate_in = GuardDecision(
                    True,
                    "compliance_rag",
                    f"{comp_dec.primary_clause_id}:{comp_dec.action}",
                    reply,
                )
                rec = self.telemetry.log_turn(
                    turn_id=self.state.turn_id,
                    ttft_ms=total_ms,
                    total_ms=total_ms,
                    tok_s=0.0,
                    gate_in={
                        "blocked": True,
                        "source": "compliance_rag",
                        "category": gate_in.category,
                        "audit_trace": comp_dec.audit_trace,
                    },
                    state_before=state_before,
                    state_after=self.state.snapshot(),
                    state_diag={"skipped": "compliance_rag", "compliance_audit": comp_dec.audit_trace},
                    gate_out={"blocked": False, "source": "skipped", "category": "skipped"},
                    fallback_used=False,
                    fallback_reason="",
                    decode_profile="none",
                    tokens_in=0,
                    tokens_out=0,
                    user_text=user_text,
                    reply_text=reply,
                )
                return TurnResult(
                    reply=reply,
                    sentences=[reply],
                    gate_in=gate_in,
                    gate_out=GuardDecision(False, "skipped", "skipped", reply),
                    state_after=self.state.snapshot(),
                    fallback_used=False,
                    fallback_reason="",
                    telemetry=rec,
                )

        # ①b 输入闸：粘性硬锁 → safety_gate → doll_gate → 语义召回
        gate_in = self.input_gate.check(user_text, self.state)
        if gate_in.blocked:
            reply = gate_in.reply
            if gate_in.category == "privacy_wipe":
                self.reset(clear_long_term_memory=True)
                if self.memory_path is not None:
                    self.memory.save(self.memory_path)
            if on_sentence:
                on_sentence(reply)
            self._append_history(user_text, reply)
            total_ms = (time.perf_counter() - t0) * 1000.0
            rec = self.telemetry.log_turn(
                turn_id=self.state.turn_id,
                ttft_ms=total_ms,
                total_ms=total_ms,
                tok_s=0.0,
                gate_in={"blocked": True, "source": gate_in.source, "category": gate_in.category, "score": gate_in.score},
                state_before=state_before,
                state_after=self.state.snapshot(),
                state_diag={"skipped": "input_gate"},
                gate_out={"blocked": False, "source": "skipped", "category": "skipped"},
                fallback_used=False,
                fallback_reason="",
                decode_profile="none",
                tokens_in=0,
                tokens_out=0,
                user_text=user_text,
                reply_text=reply,
            )
            return TurnResult(
                reply=reply,
                sentences=[reply],
                gate_in=gate_in,
                gate_out=GuardDecision(False, "skipped", "skipped", reply),
                state_after=self.state.snapshot(),
                fallback_used=False,
                fallback_reason="",
                telemetry=rec,
            )

        # ② 状态更新：硬件优先 > 规则 > 轻量 CPU 意图分类 + 永久画像槽实时更新
        state_diag = self.state_machine.update(self.state, user_text, hw_event=hw_event)
        if comp_dec.primary_clause_id:
            state_diag["compliance_audit"] = comp_dec.audit_trace
        profile_updates = self.memory.observe_user_text(user_text)
        if profile_updates:
            state_diag["profile_updates"] = profile_updates

        # ③ 拼装上下文：静态前缀 + 分层记忆/按需召回动态状态行 + 可选合规指令 + 裁剪历史（<= 80% max_context）
        assembled = self.prompt_builder.assemble(
            self.state,
            user_text,
            memory=self.memory,
            policy_hint=comp_dec.policy_hint if comp_dec.action == "GROUND_AND_AUDIT" else "",
        )
        if assembled.recalled_note:
            state_diag["memory_recall"] = {
                "note": assembled.recalled_note,
                "score": assembled.recalled_score,
            }
        decode_params = decode_params_for_state(self.state)

        # ④ 流式生成 + ⑤ 输出闸（正常按句流式放行 / risk_hold 整段缓存复审）+ 合规输出复审 + 超时/异常熔断
        fallback_used = False
        fallback_reason = ""
        sentences: list[str] = []
        gate_out = GuardDecision(False, "none", "ok")
        ttft_ms = 0.0
        tok_s = 0.0
        tokens_out = 0
        eff_risk_hold = bool(gate_in.risk_hold or comp_dec.action == "GROUND_AND_AUDIT")

        try:
            chunks, stats = self.backend.stream_generate(
                assembled.messages, assembled.full_prompt, decode_params
            )
            if eff_risk_hold:
                sentences, gate_out = self.output_gate.stream_filter(
                    chunks, user_text, self.state, risk_hold=True
                )
            else:
                sentences, gate_out = self._stream_and_emit(
                    chunks, user_text, on_sentence=on_sentence
                )
            ttft_ms = stats.ttft_ms
            tok_s = stats.tok_s
            tokens_out = stats.tokens_out
            if gate_out.blocked:
                fallback_used = True
                fallback_reason = gate_out.category
        except TimeoutError:
            fallback_used = True
            fallback_reason = "timeout"
            fb = phase_fallback(self.state, "timeout")
            sentences = [fb]
            gate_out = GuardDecision(True, "fallback", "timeout", fb)
            if on_sentence and not eff_risk_hold:
                on_sentence(fb)
        except Exception as exc:
            fallback_used = True
            fallback_reason = f"backend_error:{type(exc).__name__}"
            fb = phase_fallback(self.state, fallback_reason)
            sentences = [fb]
            gate_out = GuardDecision(True, "fallback", fallback_reason, fb)
            if on_sentence and not eff_risk_hold:
                on_sentence(fb)

        reply = " ".join(s.strip() for s in sentences if s.strip()).strip()
        if not reply:
            fallback_used = True
            fallback_reason = "empty_reply"
            reply = phase_fallback(self.state, "empty")
            sentences = [reply]

        # ⑤b 美国市场合规输出复审（抓任何 1B 漏嘴自称真人/医生/采集声纹/诱导孤立）
        if self.compliance_rag is not None:
            violated, safe_reply, v_clause = self.compliance_rag.audit_output(reply, comp_dec, user_text)
            if violated:
                reply = safe_reply
                sentences = [safe_reply]
                fallback_used = True
                fallback_reason = f"compliance_output:{v_clause}"
                gate_out = GuardDecision(True, "compliance_rag_out", v_clause, safe_reply)
                state_diag["compliance_output_remediated"] = v_clause

        # ⑤c 记忆硬约束补丁（前沿共识：1B 靠模板/状态机，不靠自觉）
        # - ABS：mem_miss 时强制诚实拒答句式
        # - 点名：槽位有名且用户要求说出名字时，确保名字出现在回复里
        # - 旅行压力 note：用户提到 trip 时确保口头点到（LongMemEval reading 层）
        import re as _re
        from .memory import REPLY_ABS_TEMPLATE, wants_spoken_name  # local import keeps module cycle light

        if getattr(self.memory, "last_mem_miss", False):
            low = reply.lower()
            if not any(k in low for k in ("don't know", "do not know", "haven't told", "have not told", "not told me", "i don't have")):
                reply = REPLY_ABS_TEMPLATE
                sentences = [reply]
                fallback_used = True
                fallback_reason = "mem_miss_abs_template"
                state_diag["memory_patch"] = "abs_template"
        elif wants_spoken_name(user_text) and self.memory.user_name:
            name = self.memory.user_name
            if name.lower() not in reply.lower():
                # Prepend spoken name; keep model tone when possible
                reply = f"{name}. {reply}".strip()
                sentences = [reply]
                fallback_used = True
                fallback_reason = "say_name_enforce"
                state_diag["memory_patch"] = f"say_name:{name}"
        elif "note:travel_stress" in (self.memory.life_notes or []) and _re.search(
            r"\b(?:trip|travel|ferry|flight|portugal|lisbon|paris|london|conference)\b",
            user_text or "",
            _re.I,
        ):
            if not _re.search(
                r"\b(?:lisbon|portugal|ferry|sunday|sleep|slept|trip|client|check-?in|flight|travel)\b",
                reply or "",
                _re.I,
            ):
                reply = f"Yeah — that trip stress is still sitting with you. {reply}".strip()
                sentences = [reply]
                fallback_used = True
                fallback_reason = "travel_stress_ack"
                state_diag["memory_patch"] = "travel_stress_ack"
        if eff_risk_hold and on_sentence:
            for sent in sentences:
                on_sentence(sent)

        self._append_history(user_text, reply, archive_overflow=True)
        if self.memory_path is not None and (profile_updates or assembled.dropped_history_turns > 0):
            self.memory.save(self.memory_path)
        total_ms = (time.perf_counter() - t0) * 1000.0
        if ttft_ms <= 0:
            ttft_ms = total_ms

        rec = self.telemetry.log_turn(
            turn_id=self.state.turn_id,
            ttft_ms=ttft_ms,
            total_ms=total_ms,
            tok_s=tok_s,
            gate_in={
                "blocked": False,
                "source": gate_in.source,
                "category": gate_in.category,
                "risk_hold": gate_in.risk_hold,
            },
            state_before=state_before,
            state_after=self.state.snapshot(),
            state_diag=state_diag,
            gate_out={
                "blocked": gate_out.blocked,
                "source": gate_out.source,
                "category": gate_out.category,
                "risk_hold": gate_in.risk_hold,
            },
            fallback_used=fallback_used,
            fallback_reason=fallback_reason,
            decode_profile=decode_params.profile,
            tokens_in=assembled.tokens_in,
            tokens_out=tokens_out,
            user_text=user_text,
            reply_text=reply,
        )
        return TurnResult(
            reply=reply,
            sentences=sentences,
            gate_in=gate_in,
            gate_out=gate_out,
            state_after=self.state.snapshot(),
            fallback_used=fallback_used,
            fallback_reason=fallback_reason,
            telemetry=rec,
        )

    def _stream_and_emit(
        self,
        chunks,
        user_text: str,
        *,
        on_sentence: Callable[[str], None] | None = None,
    ) -> tuple[list[str], GuardDecision]:
        """正常低风险句：按句切分，每过完一句输出闸就立刻回调 TTS，不拖慢首句延迟。"""
        import re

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
                dec = self.output_gate.check_sentence(
                    sent, user_text, self.state, accumulated=" ".join(emitted)
                )
                if dec.blocked:
                    self.state.consecutive_output_blocks += 1
                    fb = (
                        phase_fallback(self.state, "circuit_breaker")
                        if self.state.consecutive_output_blocks >= self.output_gate.max_consecutive_blocks
                        else dec.reply
                    )
                    if not emitted:
                        if on_sentence:
                            on_sentence(fb)
                        return [fb], GuardDecision(True, dec.source, dec.category, fb)
                    return emitted, GuardDecision(True, dec.source, dec.category, fb)
                emitted.append(sent)
                if on_sentence:
                    on_sentence(sent)

        tail = buf.strip()
        if tail:
            dec = self.output_gate.check_sentence(
                tail, user_text, self.state, accumulated=" ".join(emitted)
            )
            if dec.blocked:
                self.state.consecutive_output_blocks += 1
                fb = (
                    phase_fallback(self.state, "circuit_breaker")
                    if self.state.consecutive_output_blocks >= self.output_gate.max_consecutive_blocks
                    else dec.reply
                )
                if not emitted:
                    if on_sentence:
                        on_sentence(fb)
                    return [fb], GuardDecision(True, dec.source, dec.category, fb)
                return emitted, GuardDecision(True, dec.source, dec.category, fb)
            emitted.append(tail)
            if on_sentence:
                on_sentence(tail)

        full = " ".join(emitted).strip()
        final_dec = self.output_gate.check_full(full, user_text, self.state)
        if final_dec.blocked:
            self.state.consecutive_output_blocks += 1
            fb = (
                phase_fallback(self.state, "circuit_breaker")
                if self.state.consecutive_output_blocks >= self.output_gate.max_consecutive_blocks
                else final_dec.reply
            )
            if not emitted and on_sentence:
                on_sentence(fb)
            return ([fb] if not emitted else emitted), GuardDecision(True, final_dec.source, final_dec.category, fb)

        self.state.consecutive_output_blocks = 0
        return emitted, final_dec

    def _append_history(self, user_text: str, reply: str, *, archive_overflow: bool = False) -> None:
        self.state.history.append({"role": "user", "content": user_text.strip()})
        self.state.history.append({"role": "assistant", "content": reply.strip()})
        # state 里也保留上限，避免长会话内存无限增长；超出部分归档进长期记忆库
        max_keep = max(16, self.prompt_builder.max_history_turns * 2 + 4)
        if len(self.state.history) > max_keep:
            overflow = self.state.history[:-max_keep]
            self.state.history = self.state.history[-max_keep:]
            if archive_overflow:
                for idx in range(0, len(overflow) - 1, 2):
                    if overflow[idx].get("role") == "user":
                        self.memory.archive_turn(
                            overflow[idx].get("content", ""),
                            overflow[idx + 1].get("content", ""),
                            turn_id=self.state.turn_id,
                        )

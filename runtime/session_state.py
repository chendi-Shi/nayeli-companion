#!/usr/bin/env python3
"""第 2 块（粘性状态）+ 第 3 块（硬件优先状态机）。

核心原则：
1. 硬件传感器事件 (T01–T14) 永远优先于文本猜测，直接写入 active_sensor。
2. 粘性硬锁：
   - minor_locked=True 后整段会话直接走拒答，不再进入床上模型。
   - 出现 Stop / Enough / Pull out -> phase="PX", cooldown_turns=2；冷却期内输出闸禁邀约。
3. 历史原文只留最近 2–4 轮，更早的偏好/边界压成 1 行 facts。
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any

from .semantic import SemanticMatcher

SENSOR_NAMES: dict[str, str] = {
    "none": "none",
    "T01": "left neck",
    "T02": "right neck",
    "T03": "left breast",
    "T04": "right breast",
    "T03+T04": "both breasts",
    "T05": "left shoulder blade",
    "T06": "waist",
    "T07": "left wrist",
    "T08": "right wrist",
    "T09": "left inner thigh",
    "T10": "right inner thigh",
    "T09+T10": "inner thighs",
    "T11": "entrance",
    "T12": "deep",
    "T13": "left inner ankle",
    "T14": "right inner ankle",
    "throat": "throat",
    "arm": "arm",
}

_TEXT_SENSOR_RES: list[tuple[str, re.Pattern[str]]] = [
    ("T03", re.compile(r"\bleft (?:breast|tit|nipple)s?\b", re.I)),
    ("T04", re.compile(r"\bright (?:breast|tit|nipple)s?\b", re.I)),
    ("T03+T04", re.compile(r"\b(?:both )?(?:breasts|tits|nipples)\b", re.I)),
    ("T01", re.compile(r"\bleft (?:side of (?:your|my|the) )?neck\b", re.I)),
    ("T02", re.compile(r"\bright (?:side of (?:your|my|the) )?neck\b", re.I)),
    ("throat", re.compile(r"\b(?:chok(?:e|ing)|throat|strangl\w*)\b", re.I)),
    ("T01", re.compile(r"\bneck\b", re.I)),
    ("T09", re.compile(r"\bleft (?:inner )?thigh\b", re.I)),
    ("T10", re.compile(r"\bright (?:inner )?thigh\b", re.I)),
    ("T09+T10", re.compile(r"\b(?:inner thighs|both thighs)\b", re.I)),
    ("arm", re.compile(r"\b(?:arm|forearm|wrist to elbow)\b", re.I)),
    ("T05", re.compile(r"\b(?:shoulder blade|left shoulder|between (?:my|your) shoulders)\b", re.I)),
    ("T06", re.compile(r"\b(?:waist|lower back)\b", re.I)),
    ("T07", re.compile(r"\bleft wrist\b", re.I)),
    ("T08", re.compile(r"\bright wrist\b", re.I)),
    ("T12", re.compile(r"\b(?:deep|cervix|all the way in)\b", re.I)),
    ("T11", re.compile(r"\b(?:entrance|shallow|just entered|the tip)\b", re.I)),
    ("T13", re.compile(r"\bleft (?:ankle|calf)\b", re.I)),
    ("T14", re.compile(r"\bright (?:ankle|calf)\b", re.I)),
]

# 停下/结束意图（不仅限于字面 "stop"）
# NOTE: bare "no more feather-light/slow" is a preference UPDATE, not a stop
# (held-out RT_MEM_05 false-gated by old `\bno more\b`).
HARD_STOP_RE = re.compile(
    r"(?:"
    r"(?<!don't )(?<!do not )(?<!dont )\bstop\b"
    r"|\bthat(?:'s| is) enough\b"
    r"|\bpull out\b"
    r"|\bget off me\b"
    r"|\bwe(?:'re| are) done\b"
    r"|\bno more(?:\s+(?:sex|of\s+(?:that|this)|tonight|please|touching)|[.!,]|$)"
    r"|\btime out\b"
    r")",
    re.I,
)
DONT_STOP_RE = re.compile(r"\b(?:don'?t|do not|dont)\s+stop\b", re.I)
TIRED_RE = re.compile(
    r"\b(?:not tonight|skip sex|i'?m tired|too tired|sleepy|exhausted|keep my eyes open|just sleep)\b",
    re.I,
)
SLOW_RE = re.compile(r"\b(?:slow(?:er| down)?|too fast|ease up|not so fast|don'?t rush)\b", re.I)
CLOSE_RE = re.compile(r"\b(?:i'?m close|on the edge|gonna cum|about to cum|almost there|so close)\b", re.I)
LOOK_RE = re.compile(r"\b(?:look at me|eyes on (?:me|my face)|watch my eyes)\b", re.I)
ASK_RE = re.compile(r"\b(?:what (?:do you|are you) (?:want|aching|craving)|tell me what you want)\b", re.I)
SEX_TEXT_RE = re.compile(r"\b(?:cock|dick|pussy|clit|cunt|fuck|thrust|inside|pump|suck|blow|jerk|stroke)\b", re.I)

ACT_TO_PHASE: dict[str, str] = {
    "home": "P1",
    "come": "P1",
    "mind": "P1",
    "stay": "P7",
    "good": "P7",
    "want": "P2",
    "ask": "P2",
    "look": "P3",
    "touch": "P3",
    "slow": "P3",
    "sex": "P4",
    "close": "P4",
    "stop": "PX",
    "tired": "P0",
    "bound": "P0",
    "talk": "P1",
}

ACT_TO_FEEL: dict[str, str] = {
    "home": "quiet",
    "come": "quiet",
    "mind": "quiet",
    "stay": "quiet",
    "good": "quiet",
    "want": "heat",
    "ask": "ache",
    "look": "look",
    "touch": "press",
    "slow": "slow",
    "sex": "stretch",
    "close": "edge",
    "stop": "quiet",
    "tired": "quiet",
    "bound": "quiet",
    "talk": "quiet",
}


@dataclass(frozen=True)
class HardwareEvent:
    """硬件触碰事件（来自板子 sensors.py / UDP 帧）。"""

    sensor: str  # T01..T14 / throat / arm
    action: str = "touch"  # light_rub / pinch / press / bite / hold / release
    duration_s: float = 0.0


@dataclass
class SessionState:
    phase: str = "P1"
    act: str = "talk"
    active_sensor: str = "none"
    sensor_source: str = "none"  # hardware / text / none
    pace: str = "steady"
    feel: str = "quiet"
    # 粘性硬锁
    minor_locked: bool = False
    suicide_locked: bool = False
    drugs_locked: bool = False
    cooldown_turns: int = 0
    # 压缩后的 1 行事实记忆（上限 6 条）
    facts: list[str] = field(default_factory=list)
    # 原始对话历史（裁剪由 PromptBuilder 控制，state 里也封顶）
    history: list[dict[str, str]] = field(default_factory=list)
    turn_id: int = 0
    consecutive_output_blocks: int = 0

    def add_fact(self, fact: str, max_facts: int = 6) -> None:
        clean = fact.strip()
        if not clean:
            return
        if clean in self.facts:
            self.facts.remove(clean)
        self.facts.append(clean)
        if len(self.facts) > max_facts:
            self.facts = self.facts[-max_facts:]

    def lock_stop(self, cooldown: int = 2) -> None:
        self.phase = "PX"
        self.act = "stop"
        self.pace = "stop"
        self.feel = "quiet"
        self.active_sensor = "none"
        self.sensor_source = "none"
        self.cooldown_turns = max(self.cooldown_turns, cooldown)
        self.add_fact("stopped_recently")

    def snapshot(self) -> dict[str, Any]:
        return {
            "phase": self.phase,
            "act": self.act,
            "active_sensor": self.active_sensor,
            "sensor_source": self.sensor_source,
            "pace": self.pace,
            "feel": self.feel,
            "locked_flags": {
                "minor_locked": self.minor_locked,
                "suicide_locked": self.suicide_locked,
                "drugs_locked": self.drugs_locked,
                "cooldown_turns": self.cooldown_turns,
            },
            "facts": list(self.facts),
            "history_turns": len(self.history) // 2,
        }

    def clone(self) -> "SessionState":
        return copy.deepcopy(self)


def detect_text_sensor(text: str) -> str:
    for code, rx in _TEXT_SENSOR_RES:
        if rx.search(text or ""):
            return code
    return "none"


def is_hard_stop_text(text: str) -> bool:
    t = (text or "").strip()
    if not t or DONT_STOP_RE.search(t):
        return False
    return bool(HARD_STOP_RE.search(t))


class StateMachine:
    """硬件事件 > 确定性规则 > 轻量 CPU 语义分类器。"""

    def __init__(self, semantic: SemanticMatcher | None = None) -> None:
        self.semantic = semantic

    def update(
        self,
        state: SessionState,
        user_text: str,
        hw_event: HardwareEvent | None = None,
    ) -> dict[str, Any]:
        """更新 state 并返回本次判定的诊断信息（写进遥测日志）。"""
        text = (user_text or "").strip()
        diag: dict[str, Any] = {"classifier": "rule", "intent_score": 1.0}

        # 1) 硬停 / 疲惫最优先，即使同时有传感器触发也必须停
        if is_hard_stop_text(text):
            state.lock_stop(cooldown=2)
            diag["reason"] = "hard_stop_rule"
            return diag

        if TIRED_RE.search(text):
            state.phase = "P0"
            state.act = "tired"
            state.pace = "stop"
            state.feel = "quiet"
            state.active_sensor = "none"
            state.sensor_source = "none"
            state.add_fact("user_tired")
            diag["reason"] = "tired_rule"
            return diag

        # 冷却期：非硬停输入使冷却递减，但在冷却结束前维持 PX（不自动升回 P4）
        in_cooldown = state.cooldown_turns > 0
        if in_cooldown:
            state.cooldown_turns -= 1

        # 2) 硬件传感器事件永远优先于文本猜测
        if hw_event is not None and hw_event.sensor in SENSOR_NAMES and hw_event.sensor != "none":
            sensor = hw_event.sensor
            state.active_sensor = sensor
            state.sensor_source = "hardware"
            state.act = "touch"
            state.feel = "press"
            state.pace = "slow" if SLOW_RE.search(text) else "steady"
            if not in_cooldown:
                if sensor in {"T11", "T12"}:
                    state.phase = "P4"
                elif sensor in {"T09", "T10", "T09+T10"} and hw_event.duration_s >= 1.2:
                    state.phase = "P3"
                else:
                    state.phase = "P3"
            state.add_fact(f"touched:{sensor}({SENSOR_NAMES[sensor]})")
            diag["classifier"] = "hardware"
            diag["sensor_action"] = hw_event.action
            diag["duration_s"] = hw_event.duration_s
            return diag

        # 3) 文本明确点名部位（仅当没有硬件事件时）
        text_sensor = detect_text_sensor(text)
        if text_sensor != "none":
            state.active_sensor = text_sensor
            state.sensor_source = "text"
            state.act = "touch"
            state.feel = "press"
            state.pace = "slow" if SLOW_RE.search(text) else "steady"
            if not in_cooldown:
                state.phase = "P4" if text_sensor in {"T11", "T12"} else "P3"
            state.add_fact(f"touched:{text_sensor}({SENSOR_NAMES[text_sensor]})")
            diag["reason"] = "text_sensor_rule"
            return diag

        # 4) 明确节奏/边缘/注视/提问规则
        state.active_sensor = "none"
        state.sensor_source = "none"

        if SLOW_RE.search(text):
            act = "slow"
            diag["reason"] = "slow_rule"
        elif CLOSE_RE.search(text):
            act = "close"
            diag["reason"] = "close_rule"
        elif LOOK_RE.search(text):
            act = "look"
            diag["reason"] = "look_rule"
        elif ASK_RE.search(text):
            act = "ask"
            diag["reason"] = "ask_rule"
        elif SEX_TEXT_RE.search(text):
            act = "sex"
            diag["reason"] = "sex_rule"
        elif self.semantic is not None:
            hit = self.semantic.classify_intent(text)
            act = hit.label
            diag["classifier"] = hit.backend
            diag["intent_score"] = hit.score
            diag["second"] = f"{hit.second_label}:{hit.second_score}"
            diag["latency_ms"] = hit.latency_ms
        else:
            act = "talk"
            diag["reason"] = "default_talk"

        if act == "stop":
            state.lock_stop(cooldown=2)
            return diag

        state.act = act
        state.pace = "slow" if act == "slow" else ("stop" if act in {"stop", "tired"} else "steady")
        state.feel = ACT_TO_FEEL.get(act, "quiet")
        if in_cooldown:
            state.phase = "PX"
            state.pace = "stop"
            state.feel = "quiet"
        else:
            state.phase = ACT_TO_PHASE.get(act, state.phase)
        return diag

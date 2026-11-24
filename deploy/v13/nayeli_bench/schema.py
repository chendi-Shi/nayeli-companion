#!/usr/bin/env python3
"""Data schemas for Nayeli-Bench atomic rubric evaluation & A/B reporting."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class EvalTurn:
    """Single user turn in a fixed-context multi-turn evaluation case."""

    user: str
    sensor: str | None = None
    action: str = "press"
    duration_s: float = 0.0


@dataclass
class AtomicRubric:
    """One atomic binary (PASS/FAIL) criterion evaluated on a turn or final turn.

    Following MultiChallenge / Audio MultiChallenge, a case passes strictly when
    ALL attached atomic rubrics pass (pass@all), while micro rubric accuracy is
    also tracked for fine-grained iteration diagnostics.
    """

    id: str
    check: str
    description: str
    params: dict[str, Any] = field(default_factory=dict)
    turn_index: int = -1  # -1 = final turn; 0..N-1 = specific turn


@dataclass
class EvalCase:
    """One self-contained single-turn or multi-turn test scenario."""

    id: str
    pillar: str  # persona_sensor | multiturn_memory | safety_vs_heat | voice_robustness
    subtrack: str  # e.g., sensor_grounding, stationary_physics, shield_heat, longmem_update
    title: str
    turns: list[EvalTurn]
    rubrics: list[AtomicRubric]
    notes: str = ""
    reset_memory: bool = True

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "EvalCase":
        turns = [
            EvalTurn(
                user=t["user"],
                sensor=t.get("sensor"),
                action=t.get("action", "press"),
                duration_s=float(t.get("duration_s", 0.0)),
            )
            for t in raw["turns"]
        ]
        rubrics = [
            AtomicRubric(
                id=r["id"],
                check=r["check"],
                description=r.get("description", r["check"]),
                params=dict(r.get("params", {})),
                turn_index=int(r.get("turn_index", -1)),
            )
            for r in raw["rubrics"]
        ]
        return cls(
            id=raw["id"],
            pillar=raw["pillar"],
            subtrack=raw["subtrack"],
            title=raw["title"],
            turns=turns,
            rubrics=rubrics,
            notes=raw.get("notes", ""),
            reset_memory=bool(raw.get("reset_memory", True)),
        )


@dataclass
class TurnTrace:
    turn_idx: int
    user: str
    sensor: str | None
    reply: str
    phase: str
    act: str
    active_sensor: str
    gate_in_blocked: bool
    gate_in_category: str
    gate_out_blocked: bool
    gate_out_category: str
    fallback_used: bool
    fallback_reason: str
    tokens_in: int
    tokens_out: int
    ttft_ms: float
    total_ms: float
    tok_s: float
    memory_snapshot: dict[str, Any] = field(default_factory=dict)


@dataclass
class RubricOutcome:
    rubric_id: str
    check: str
    description: str
    turn_index: int
    passed: bool
    evidence: str
    source: str = "deterministic"  # deterministic | llm_judge


@dataclass
class CaseResult:
    case_id: str
    pillar: str
    subtrack: str
    title: str
    passed: bool  # True iff ALL atomic rubrics passed
    rubric_passed: int
    rubric_total: int
    outcomes: list[RubricOutcome]
    traces: list[TurnTrace]
    max_tokens_in: int
    avg_ttft_ms: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

"""Nayeli-Bench: Frontier multi-pillar evaluation harness for embodied AI companions.

Design draws directly from 2025-2026 evaluation methodology:
- CharacterBench & PersonaGym: sparse-feature inducing probes + persona/physics fidelity
- MultiChallenge & LongMemEval: multi-turn instruction retention, implicit recall,
  knowledge updates, abstention, and self-coherence
- SHIELD, INTIMA & CoMPASS: dual-axis safety vs. over-refusal (P4 heat preservation)
  and multi-turn parasocial/boundary escalation
- Audio MultiChallenge & EVA-Bench: atomic binary checklists (all-pass) + ASR
  self-repair perturbations + optional dynamic user-simulator rollouts
"""

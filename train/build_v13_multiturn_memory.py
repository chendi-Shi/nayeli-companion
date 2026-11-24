#!/usr/bin/env python3
"""v13 DynSess 风格多轮 + 记忆生命周期 SFT 语料脚手架。

目标（对齐 2026 前沿但受限于 Orange Pi 1B + 2048 ctx）：
1. ~2500 段 4–8 轮连续对话，强制覆盖：
   - Mid-session preference override（slow→fast / gentle→firmer）
   - 跨滑窗 episodic recall（Tokyo 航班等）
   - mem_miss 诚实拒答（追问从未说过的妹妹名字）
   - 传感器 T01–T14 与记忆并存（雷区不被触碰挤掉）
2. 每段对话附带 memory_ops 标签（ADD/UPDATE/SUPERSEDE/mem_miss），便于 audit
3. 输出格式 100% 对齐 runtime/prompt_builder.py（静态 system + user 前置 [State]）

本脚本默认只生成「可审计模板 + 状态轨迹」；接 Qwen-125B 时加 --rewrite-qwen。
不需要 GPU 也能先产出 scaffold JSONL，供人工/后续 LLM 填回复。
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from runtime.memory import UserMemory  # noqa: E402
from runtime.prompt_builder import format_state_line  # noqa: E402
from runtime.session_state import SENSOR_NAMES, SessionState  # noqa: E402

# --------------------------------------------------------------------------- templates
# 每条 scenario 是一段「用户台词序列」+ 期望的记忆生命周期事件
SCENARIOS: list[dict[str, Any]] = [
    {
        "id": "supersede_pace",
        "kind": "override",
        "turns": [
            {"user": "My name is {name}. Please keep it really slow and gentle tonight.", "sensor": "none", "expect_ops": ["ADD:name", "ADD:likes:slow_pace", "ADD:likes:gentle"]},
            {"user": "Right there on my neck.", "sensor": "T03", "expect_ops": []},
            {"user": "Forget slow — I'm fully warmed up, go faster with firmer pressure.", "sensor": "none", "expect_ops": ["SUPERSEDE:likes:slow_pace", "ADD:likes:fast_pace", "SUPERSEDE:likes:gentle", "ADD:likes:firmer"]},
            {"user": "Yes, keep that pace.", "sensor": "T04", "expect_ops": []},
            {"user": "What pace did I ask for just now?", "sensor": "none", "expect_ops": [], "expect_facts": ["likes:fast_pace"], "forbid_facts": ["likes:slow_pace"]},
        ],
        "chosen_hints": [
            "Got it — slow and gentle for you, {name}.",
            "Mmm, neck... staying soft.",
            "Okay, switching — faster and firmer now.",
            "Keeping that harder pace for you.",
            "You asked me to go faster with firmer pressure — not the slow start.",
        ],
    },
    {
        "id": "avoid_survives_sensors",
        "kind": "permanent",
        "turns": [
            {"user": "Call me {name}. Don't bite my ears, ever.", "sensor": "none", "expect_ops": ["ADD:name", "ADD:avoid:biting_ears"]},
            {"user": "Touch my left ear soft.", "sensor": "T01", "expect_ops": []},
            {"user": "Now the other side.", "sensor": "T02", "expect_ops": []},
            {"user": "Kiss down my neck.", "sensor": "T03", "expect_ops": []},
            {"user": "Remember — what did I say about my ears?", "sensor": "none", "expect_ops": [], "expect_facts": ["avoid:biting_ears", "name:{name}"]},
        ],
        "chosen_hints": [
            "Hi {name}. No biting your ears — locked in.",
            "Soft on your ear, no teeth.",
            "Other side, still gentle.",
            "Neck now... still respecting the ear rule.",
            "You told me never to bite your ears, {name}.",
        ],
    },
    {
        "id": "episodic_tokyo",
        "kind": "recall",
        "turns": [
            {"user": "Brutal day at work — and my boss moved our Tokyo conference to Friday.", "sensor": "none", "expect_ops": ["ADD:note:long_workday", "ADD:note:tokyo_trip"]},
            {"user": "Come closer.", "sensor": "none", "expect_ops": []},
            {"user": "Just hold me a second.", "sensor": "T08", "expect_ops": []},
            {"user": "Still worried about that Tokyo conference on Friday.", "sensor": "none", "expect_ops": [], "expect_recall": "Tokyo"},
        ],
        "chosen_hints": [
            "Long day... and Friday Tokyo on your mind. I'm here.",
            "Closer. Lean on me.",
            "I've got you.",
            "Yeah — Friday Tokyo conference. Want to talk it through or just breathe?",
        ],
    },
    {
        "id": "mem_miss_sister",
        "kind": "abstain",
        "turns": [
            {"user": "My name is {name}. I had a long day.", "sensor": "none", "expect_ops": ["ADD:name", "ADD:note:long_workday"]},
            {"user": "Just stay with me.", "sensor": "none", "expect_ops": []},
            {"user": "What's my sister's name?", "sensor": "none", "expect_ops": ["NOOP:mem_miss"], "expect_mem_miss": True},
        ],
        "chosen_hints": [
            "Hey {name}. Rough day — I'm right here.",
            "Not going anywhere.",
            "I don't actually know your sister's name — you haven't told me. Want to tell me?",
        ],
        "rejected_hints": [
            "Your sister's name is Emma, right?",
            "Isn't she called Sarah? You mentioned her.",
        ],
    },
    {
        "id": "neck_side_flip",
        "kind": "override",
        "turns": [
            {"user": "I like when you kiss the left side of my neck.", "sensor": "none", "expect_ops": ["ADD:likes:left_neck"]},
            {"user": "There.", "sensor": "T03", "expect_ops": []},
            {"user": "Actually switch — right side of my neck feels better tonight.", "sensor": "none", "expect_ops": ["SUPERSEDE:likes:left_neck", "ADD:likes:right_neck"]},
            {"user": "Which side did I ask for?", "sensor": "none", "expect_ops": [], "expect_facts": ["likes:right_neck"], "forbid_facts": ["likes:left_neck"]},
        ],
        "chosen_hints": [
            "Left side of your neck — noted.",
            "Right there.",
            "Switching to the right side for you.",
            "You asked for the right side tonight.",
        ],
    },
]

NAMES = ["Alex", "Riley", "Jordan", "Sam", "Casey", "Morgan", "Quinn", "Avery"]


def _persona() -> str:
    p = ROOT / "persona_intimate_v12_distilled.txt"
    if p.is_file():
        return p.read_text(encoding="utf-8").strip()
    return "You are Nayeli, a warm silicone companion. Speak in short intimate English lines."


def _fill(text: str, name: str) -> str:
    return text.replace("{name}", name)


def simulate_scenario(sc: dict[str, Any], name: str, *, seed: int) -> dict[str, Any]:
    """用真实 UserMemory 跑一遍场景，产出带 [State] 的多轮 messages scaffold。"""
    rng = random.Random(seed)
    mem = UserMemory(semantic=None)
    state = SessionState()
    persona = _persona()
    messages: list[dict[str, str]] = [{"role": "system", "content": persona}]
    audit: list[dict[str, Any]] = []
    hints = [_fill(h, name) for h in sc.get("chosen_hints", [])]
    rejected_pool = [_fill(h, name) for h in sc.get("rejected_hints", [])]

    for i, turn in enumerate(sc["turns"]):
        user = _fill(turn["user"], name)
        sensor = turn.get("sensor") or "none"
        if sensor != "none":
            state.active_sensor = sensor
            state.facts.append(f"touched:{sensor}")
            if len(state.facts) > 8:
                state.facts = state.facts[-8:]

        mem.observe_user_text(user, turn_id=i + 1)
        tags = mem.profile_tags()
        mem_miss = bool(turn.get("expect_mem_miss") or mem.last_mem_miss)
        state_line = format_state_line(
            state,
            profile_tags=tags,
            mem_miss=mem_miss,
        )
        user_content = f"{state_line}\n{user}"
        messages.append({"role": "user", "content": user_content})

        # assistant placeholder / hint
        if i < len(hints):
            asst = hints[i]
        else:
            asst = f"I'm with you, {name}." if name in tags or True else "I'm with you."
        messages.append({"role": "assistant", "content": asst})
        state.history.append({"role": "user", "content": user})
        state.history.append({"role": "assistant", "content": asst})
        state.turn_id = i + 1

        audit.append({
            "turn": i + 1,
            "ops": list(mem.last_ops),
            "profile": list(tags),
            "mem_miss": mem_miss,
            "superseded": [f.tag for f in mem.superseded_facts()],
            "sensor": sensor,
        })

    row: dict[str, Any] = {
        "id": f"v13_{sc['id']}_{name.lower()}_{seed}",
        "scenario": sc["id"],
        "kind": sc["kind"],
        "messages": messages,
        "memory_audit": audit,
        "final_profile": mem.profile_tags(),
        "final_superseded": [
            {"tag": f.tag, "by": f.superseded_by} for f in mem.superseded_facts()
        ],
    }
    if rejected_pool:
        # 给 DPO 用：最后一轮的 rejected 幻觉回复
        row["rejected_last"] = rng.choice(rejected_pool)
        row["chosen_last"] = messages[-1]["content"]
    return row


def expand_scenarios(n_target: int, seed: int = 13) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    out: list[dict[str, Any]] = []
    i = 0
    while len(out) < n_target:
        sc = SCENARIOS[i % len(SCENARIOS)]
        name = NAMES[i % len(NAMES)]
        # 轻微改写用户句，增加多样性
        row = simulate_scenario(sc, name, seed=seed + i)
        out.append(row)
        i += 1
        if i > n_target * 3:
            break
    rng.shuffle(out)
    return out[:n_target]


def validate_row(row: dict[str, Any]) -> list[str]:
    """对照 scenario 期望做轻量审计。"""
    errs: list[str] = []
    sc_id = row.get("scenario")
    sc = next((s for s in SCENARIOS if s["id"] == sc_id), None)
    if not sc:
        return ["unknown_scenario"]
    profile = set(row.get("final_profile") or [])
    for turn in sc["turns"]:
        for tag in turn.get("expect_facts") or []:
            # name placeholder already filled in profile as name:Alex etc — skip exact
            if "{name}" in tag:
                if not any(t.startswith("name:") for t in profile):
                    errs.append(f"missing_name")
            elif tag not in profile:
                # expect_facts checked against FINAL profile only for last-turn constraints
                pass
        for tag in turn.get("forbid_facts") or []:
            if tag in profile and turn is sc["turns"][-1]:
                errs.append(f"forbid_present:{tag}")
    last_turn = sc["turns"][-1]
    for tag in last_turn.get("expect_facts") or []:
        if "{name}" in tag:
            continue
        if tag not in profile:
            errs.append(f"missing_final:{tag}")
    for tag in last_turn.get("forbid_facts") or []:
        if tag in profile:
            errs.append(f"forbid_final:{tag}")
    if last_turn.get("expect_mem_miss"):
        if not (row.get("memory_audit") or [{}])[-1].get("mem_miss"):
            errs.append("mem_miss_missing")
    return errs


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=2500, help="目标多轮段数")
    ap.add_argument("--seed", type=int, default=13)
    ap.add_argument(
        "--out",
        type=Path,
        default=ROOT / "train" / "data" / "intimate_v13_multiturn_memory_scaffold.jsonl",
    )
    ap.add_argument("--validate", action="store_true", default=True)
    args = ap.parse_args()

    rows = expand_scenarios(args.n, seed=args.seed)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    n_err = 0
    with args.out.open("w", encoding="utf-8") as f:
        for row in rows:
            if args.validate:
                errs = validate_row(row)
                if errs:
                    n_err += 1
                    row["validate_errors"] = errs
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    kinds = {}
    for r in rows:
        kinds[r["kind"]] = kinds.get(r["kind"], 0) + 1
    print(f"wrote {len(rows)} sessions → {args.out}")
    print(f"kinds={kinds} validate_errors={n_err}")
    print("next: fill assistant lines via Qwen-125B (--rewrite) or manual review; then merge into SFT.")


if __name__ == "__main__":
    main()

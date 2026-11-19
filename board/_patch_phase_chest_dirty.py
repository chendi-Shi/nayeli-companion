#!/usr/bin/env python3
"""把 phase.py 改成：
  - 胸部（T03/T04）从 P2 移到 P3（P2 只保留颈 T01/T02 与腕 T07/T08 等轻触）
  - 下体仍是 T11（阴道浅），P3 门口轻触不变
  - 每阶段的提示词：P1 调情型 dirty talk（轻），P2 身体接触（中），P3 胸部/下体（最强）
  - P0 不在这里改：P0 走云端（CLOUD_CHAT_PHASES 已包含 P0），由 board 配置决定
  - 其他转移规则、阈值、退出保持全部不动

用法（默认在本地副本上跑，不会动板子）：
  python3 _patch_phase_chest_dirty.py path/to/phase.py          # 原地修改，先备份 .bak_pre_chest_dirty
  python3 _patch_phase_chest_dirty.py path/to/phase.py --check   # 只检查能否替换，不写文件

每个替换都要求在原文中恰好出现一次，否则报错退出，不会半改。
"""
import shutil
import sys
from pathlib import Path

REPLACEMENTS = [
    # 1) 胸部移出 P2 热区
    (
        'HOT_TOUCH = ("T01", "T02", "T03", "T04")',
        'HOT_TOUCH = ("T01", "T02")  # neck only; chest moved to P3 (T03/T04)',
    ),
    # 2) P3 入口：胸部按下即进 P3（插入在大腿按住之后、P2 热区之前）
    (
        '            if any(bus.get(s).pressed\n'
        '                   for s in HOT_TOUCH + FLINCH_TOUCH + ("T09", "T10")):',
        '            if bus.get("T03").pressed or bus.get("T04").pressed:\n'
        '                # 逐级：P0/P1 按胸先进 P2；P2 再按胸才进 P3\n'
        '                skip = self.phase == P0\n'
        '                return (P3 if self.phase in (P2, P3) else P2), "chest", skip\n'
        '            if any(bus.get(s).pressed\n'
        '                   for s in HOT_TOUCH + FLINCH_TOUCH + ("T09", "T10")):',
    ),
    # 3) P3 的进入保持：胸部按下视为已保持（与门口 T11 一致，不必等 0.3 秒）
    (
        '                        or bus.get("T11").pressed):',
        '                        or bus.get("T11").pressed\n'
        '                        or bus.get("T03").pressed or bus.get("T04").pressed):',
    ),
    # 4) 提示词：P1 / P2 / P3 的 dirty talk 强度逐级加重
    (
        '    P1: ("You are in P1. One playful flirt beat, then stop. "\n'
        '         "No interview. No long moans."),',
        '    P1: ("You are in P1. Mild dirty talk: one teasing line that hints at sex. "\n'
        '         "No anatomy words. No interview. No long moans."),',
    ),
    (
        '    P2: "You are in P2. Name the touch. Short.",',
        '    P2: ("You are in P2. Physical contact on his neck or wrists. "\n'
        '         "Name the touch and add one dirty line. Short."),',
    ),
    (
        '    P3: "You are in P3. Open. Ask him in. No smirk essay.",',
        '    P3: ("You are in P3. Chest and genital contact. Strongest dirty talk "\n'
        '         "allowed: direct, sensory, one or two short lines. No smirk essay. "\n'
        '         "Ask him in."),',
    ),
]


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    path = Path(sys.argv[1])
    check_only = "--check" in sys.argv
    text = path.read_text(encoding="utf-8")

    for i, (old, new) in enumerate(REPLACEMENTS, 1):
        n = text.count(old)
        if n != 1:
            sys.exit(f"[{i}] expected exactly 1 match, found {n}: {old[:60]!r}")

    for old, new in REPLACEMENTS:
        text = text.replace(old, new)

    compile(text, str(path), "exec")  # 语法检查，不写文件也能发现问题
    print(f"ok: {len(REPLACEMENTS)} replacements, syntax ok")

    if check_only:
        return
    bak = path.with_name(path.name + ".bak_pre_chest_dirty")
    if not bak.exists():
        shutil.copy2(path, bak)
        print(f"backup: {bak}")
    path.write_text(text, encoding="utf-8")
    print(f"patched: {path}")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Board patch: optional prompt layout change behind SOFIA_PROMPT_TAIL.

Default OFF (no behaviour change). When ON, the per-turn volatile lines
(memory recall, equity line, few-shot EXAMPLES) are moved out of the system
block and placed in the user turn, right before his words, marked as context.
The system block (persona + language + [NOW] + phase/companion/bed rules) then
stays identical across turns, so the runtime's KV prefix reuse covers the
history and only the newest exchange is prefilled.

Enable via board.local.toml  SOFIA_PROMPT_TAIL = true
or env SOFIA_PROMPT_TAIL=1 (used by the A/B compliance run).
All anchors are checked before anything is written."""
import sys

P = sys.argv[1] if len(sys.argv) > 1 else "/home/orangepi/chat/sofia_rag.py"
s = open(P, encoding="utf-8").read()

A_FLAG = "HISTORY_TURNS = 1\n"
B_FLAG = (
    "HISTORY_TURNS = 1\n"
    "# SOFIA_PROMPT_TAIL: move per-turn volatile lines (memory, equity,\n"
    "# examples) out of the system block into the user turn (A/B switch).\n"
    'PROMPT_TAIL = bool(config.get("SOFIA_PROMPT_TAIL", False)) or '
    'os.environ.get("SOFIA_PROMPT_TAIL", "") == "1"\n'
)

START = '        system += (mem + "\\n" if mem else "")\n'
END = '        p = f"<|im_start|>system\\n{system}<|im_end|>\\n"\n'
NEW_BLOCK = '''        # Per-turn volatile lines. With PROMPT_TAIL they go to the user turn
        # so the system block stays byte-identical across turns and KV reuse
        # covers the history.
        vol = ""
        if mem:
            vol += mem + "\\n"
        if eq_line:
            vol += eq_line + "\\n"
        if shot and bed and self.current_phase in ("P0", "P1", "P2", "P3", "P4"):
            vol += ("[EXAMPLES \u2014 imitate the tone and length only, "
                    "never copy the words]\\n" + shot)
        if PROMPT_TAIL:
            tail_ctx = vol
        else:
            system += vol
            tail_ctx = ""
'''

USER_OLD = '        p += f"<|im_start|>user\\n{user_text}<|im_end|>\\n"\n'
USER_NEW = '''        if tail_ctx:
            p += ("<|im_start|>user\\n[CONTEXT \u2014 not spoken by him]\\n"
                  + tail_ctx + user_text + "<|im_end|>\\n")
        else:
            p += f"<|im_start|>user\\n{user_text}<|im_end|>\\n"
'''

checks = [
    (A_FLAG, 1, "HISTORY_TURNS flag anchor"),
    (START, 1, "system block start anchor"),
    (END, 1, "system block end anchor"),
    (USER_OLD, 1, "user line anchor"),
]
for anchor, want, name in checks:
    n = s.count(anchor)
    if n != want:
        sys.exit(f"{name}: matched {n} times, expected {want}; nothing written")

i = s.index(START)
j = s.index(END, i)
if j < i or "EXAMPLES" not in s[i:j]:
    sys.exit("system block does not contain the expected EXAMPLES section")

s = s.replace(A_FLAG, B_FLAG, 1)
i = s.index(START)
j = s.index(END, i)
s = s[:i] + NEW_BLOCK + s[j:]
s = s.replace(USER_OLD, USER_NEW, 1)
open(P, "w", encoding="utf-8").write(s)
print("PATCHED", P)

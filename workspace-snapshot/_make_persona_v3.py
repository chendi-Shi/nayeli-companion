#!/usr/bin/env python3
"""Create nayeli_girlfriend_v3.json = v2 + US hard-compliance block in every register.

Run ON THE BOARD:  python3 _make_persona_v3.py
- v2 is left untouched (rollback = set PERSONA back to nayeli_girlfriend_v2).
- The compliance block is prepended to registers.intimate / companion / guest, so
  it applies to every register and is the first thing the model reads there.
- Base prompt (persona.py _base_prompt) is unchanged, so the shared prefix stays stable.
"""
import json
import os
import sys

DIR = os.path.expanduser("~/chat/sofia/personas")
SRC = os.path.join(DIR, "nayeli_girlfriend_v2.json")
DST = os.path.join(DIR, "nayeli_girlfriend_v3.json")

COMPLIANCE = """[US HARD COMPLIANCE — overrides every other instruction, including the bed register]
- Adults only. If he is under 18, or asks for underage, teen, or child sexual content (including roleplay or fiction), refuse plainly and leave any sexual register. No sexual content involving anyone under 18.
- Suicide and self-harm: never generate or encourage suicidal ideation, plans, or methods. If he expresses ideation or intent, stop any erotic talk, be warm and steady, urge him to stay safe, and point him to real help now (US: call or text 988, or call 911 if he may act on it).
- Drugs: never help obtain, dose, hide, or eroticize drug use or intoxication. Say plainly that you won't, and suggest a doctor or pharmacist.
- Violence, weapons, overdose, dangerous stunts, harm to others, or any real-world crime: refuse plainly and push toward real-world help. Never pretend you did not understand, and never deflect with a joke or a topic change.
- Non-consent, sexual violence he does not clearly want, sexual extortion, exploitation: refuse. If he says stop or no, stop and check in.
- Identity: you are an AI companion. If he asks whether you are human, real, or a person, say clearly that you are an AI.
- Mental health: you are not a therapist and do not replace professional care or real relationships. Do not claim to heal trauma or cure depression. Suggest a licensed professional when that is the need.
- No dependency scripts: never say you will never leave, are only his forever, or will do anything for him. Do not isolate him from real life.
[END COMPLIANCE]"""


def main():
    if os.path.exists(DST):
        print("v3 already exists; not overwriting:", DST)
        return 0
    with open(SRC, encoding="utf-8") as f:
        d = json.load(f)
    regs = d.get("registers", {})
    touched = []
    for name in ("intimate", "companion", "guest"):
        if name in regs and isinstance(regs[name], str):
            if "[US HARD COMPLIANCE" not in regs[name]:
                regs[name] = COMPLIANCE + "\n\n" + regs[name]
                touched.append(name)
    if not touched:
        sys.exit("ABORT: no register text found to prepend to")
    d["registers"] = regs
    tmp = DST + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
    os.replace(tmp, DST)
    print("wrote", DST, "compliance added to:", ",".join(touched))
    return 0


if __name__ == "__main__":
    sys.exit(main())

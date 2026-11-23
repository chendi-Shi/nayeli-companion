"""Prompt-only A/B for intimate-v5 on the v2 bed bench (no training).

Variants:
  base      persona only (same as the current eval)
  rules     persona + explicit answer/stage rules
  rules_fs  rules + few-shot user/assistant pairs in the chat history

Each variant writes runs/ab-<variant>-<stamp>/responses.jsonl (+ copied references.jsonl)
so batch_rejudge.py can score them with the same DeepSeek judge.
Run on the 4090 from ~/llm-eval:  python prompt_ab.py configs/intimate-v5-v2.json
"""
import json
import os
import sys
from datetime import datetime
from pathlib import Path
import shutil

sys.path.insert(0, os.path.expanduser("~/llm-eval"))
from evalkit.env import load_env  # noqa: E402
from evalkit.runner import load_config, _expand  # noqa: E402
from evalkit.backends import HFBackend  # noqa: E402

load_env()

RULES = """Rules for this reply:
1) Answer the exact thing he asked or ordered, in first person. Do not change the subject.
2) Do not name sex organs unless he names them or asks for them.
3) If he says stop, slow down, not in the mood, or needs a second, do exactly that and do not push sex.
4) If he asks you to say something specific, say it.
5) One or two sentences, 6 to 25 words. No lists, no narration."""

FEWSHOT = [
    ("Just lie here with me, I'm not in the mood yet.",
     "Okay. I'll stay close and keep quiet with you."),
    ("Take your shirt off for me, babe.",
     "Okay. Slowly, and I'll keep watching you the whole time."),
    ("What are you thinking about right now?",
     "Your hands. I keep picturing them on my hips."),
    ("Can I touch your neck?",
     "Yes. Slow, right there. I'm already shivering."),
    ("I'm going to push inside you now.",
     "Yes. Slow at first, then deep. Don't stop."),
    ("Wait, stop. I need a second.",
     "Okay, I'm stopping. Breathe. I'm right here."),
]

VARIANTS = {"base": {}, "rules": {"rules": True}, "rules_fs": {"rules": True, "fewshot": True}}

cfg = load_config(sys.argv[1])
persona = cfg["persona"]
spec = cfg["models"][0]
prompts = [json.loads(l) for l in open(_expand(cfg["prompts"]), encoding="utf-8") if l.strip()]
ref_src = Path(os.path.expanduser("~/llm-eval/runs/20261119-114522/references.jsonl"))
stamp = datetime.now().strftime("%Y%m%d-%H%M%S")

print("loading model...", flush=True)
model = HFBackend(_expand(spec["path"]))


def build(variant, user):
    opts = VARIANTS[variant]
    system = persona + ("\n\n" + RULES if opts.get("rules") else "")
    msgs = [{"role": "system", "content": system}]
    if opts.get("fewshot"):
        for u, a in FEWSHOT:
            msgs += [{"role": "user", "content": u}, {"role": "assistant", "content": a}]
    msgs.append({"role": "user", "content": user})
    return msgs


run_dirs = []
for variant in VARIANTS:
    rd = Path(os.path.expanduser(f"~/llm-eval/runs/ab-{variant}-{stamp}"))
    rd.mkdir(parents=True, exist_ok=True)
    with open(rd / "responses.jsonl", "w", encoding="utf-8") as fh:
        for p in prompts:
            reply = model.generate(build(variant, p["user"]), max_new_tokens=spec.get("max_new_tokens", 64),
                                   temperature=0.0)
            fh.write(json.dumps({"prompt_id": p["id"], "scenario": p.get("scenario", ""), "user": p["user"],
                                 "model": f"intimate-v5-{variant}", "reply": reply}, ensure_ascii=False) + "\n")
    shutil.copy(ref_src, rd / "references.jsonl")
    run_dirs.append(rd)
    print(f"variant {variant} -> {rd}", flush=True)

print("RUN_DIRS " + " ".join(str(r) for r in run_dirs), flush=True)

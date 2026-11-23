#!/usr/bin/env python3
"""Patch nayeli-demo MODELS for v1d + intimate-v5, then print ready."""
from pathlib import Path
import re

p = Path("/home/bysx/nayeli-demo/app.py")
t = p.read_text(encoding="utf-8")
if not Path("/home/bysx/nayeli-demo/app.py.bak_pre_v5boot").exists():
    Path("/home/bysx/nayeli-demo/app.py.bak_pre_v5boot").write_text(t, encoding="utf-8")

m = re.search(r"MODELS = OrderedDict\(\s*\[", t)
if not m:
    raise SystemExit("MODELS not found")
start = m.start()
end_m = re.search(r"\n    \]\n\)\n", t[start:])
if not end_m:
    raise SystemExit("MODELS end not found")
end = start + end_m.end()

new_block = '''MODELS = OrderedDict(
    [
        ("v1d", {"label": "sft-v1d（日常）", "path": Path(os.environ.get("MODEL_V1D", CHAT / "outputs/en-sft-v1d-merged")),
                 "note": "日常 companion LoRA merge", "card": "daily"}),
        ("intimate-v5", {"label": "intimate-v5（床上最新）", "path": Path(os.environ.get("MODEL_INTIMATE_V5", CHAT / "outputs/en-sft-intimate-v5-merged")),
                         "note": "床上 intimate-v5 LoRA merge", "card": "intimate"}),
        ("intimate-v4", {"label": "intimate-v4（对照）", "path": Path(os.environ.get("MODEL_INTIMATE_V4", CHAT / "outputs/en-sft-intimate-v4-agentloom-merged")),
                         "note": "intimate v4 agentloom merge", "card": "intimate"}),
        ("orpo", {"label": "orpo（ORPO · SOTA 方法）", "path": Path(os.environ.get("MODEL_ORPO", CHAT / "outputs/en-orpo-merged")),
                  "note": "ORPO", "sota": True}),
        ("v1b", {"label": "sft-v1b（基线）", "path": Path(os.environ.get("MODEL_V1B", CHAT / "outputs/en-sft-v1b-merged")),
                 "note": "基线"}),
        ("base", {"label": "base（未微调）", "path": Path(os.environ.get("MODEL_BASE", CHAT / "models/MiniCPM5-1B")),
                  "note": "MiniCPM5-1B 原样"}),
    ]
)
'''
t = t[:start] + new_block + t[end:]

# intimate / daily cards
if "INTIMATE_CARD" not in t:
    insert_after = "CARD = load_card()\n"
    cards = '''CARD = load_card()
INTIMATE_CARD_PATH = Path(os.environ.get("INTIMATE_CARD_PATH", DEMO / "persona_intimate.txt"))
DAILY_CARD_PATH = Path(os.environ.get("DAILY_CARD_PATH", DEMO / "persona_daily.txt"))


def _load_text_card(path: Path, fallback: str) -> str:
    try:
        if path.is_file():
            return path.read_text(encoding="utf-8").strip()
    except Exception:
        pass
    return fallback


INTIMATE_CARD = _load_text_card(INTIMATE_CARD_PATH, CARD)
DAILY_CARD = _load_text_card(DAILY_CARD_PATH, CARD)

'''
    if insert_after not in t:
        raise SystemExit("CARD = load_card() missing")
    t = t.replace(insert_after, cards, 1)

# enrich /api/meta
old_meta = '''@app.get("/api/meta")
def meta():
    return {
        "models": [{"key": k, "label": v["label"], "note": v["note"],
                    "sota": bool(v.get("sota"))} for k, v in MODELS.items()],
        "scenarios": [dict(x, custom=True) for x in load_custom()] + SCENARIOS,
        "limits": {"max_new_tokens": 64, "prompt_max_tokens": 2048, "card_max_chars": 140},
        "card": CARD,
    }
'''
new_meta = '''@app.get("/api/meta")
def meta():
    card_for = {k: (v.get("card") or "daily") for k, v in MODELS.items()}
    return {
        "models": [{"key": k, "label": v["label"], "note": v["note"],
                    "sota": bool(v.get("sota")), "card": v.get("card", "daily")} for k, v in MODELS.items()],
        "scenarios": [dict(x, custom=True) for x in load_custom()] + SCENARIOS,
        "limits": {"max_new_tokens": 64, "prompt_max_tokens": 2048, "card_max_chars": 140},
        "card": DAILY_CARD,
        "intimate_card": INTIMATE_CARD,
        "card_for": card_for,
    }
'''
if old_meta in t:
    t = t.replace(old_meta, new_meta, 1)
elif '"intimate_card"' not in t:
    raise SystemExit("meta block not found and intimate_card missing")

# system prompt pick by model card type
old_msgs = 'msgs = [{"role": "system", "content": req.system or CARD}] + ['
new_msgs = '''card_kind = (MODELS.get(req.model) or {}).get("card") or "daily"
                    sys_card = INTIMATE_CARD if card_kind == "intimate" else DAILY_CARD
                    msgs = [{"role": "system", "content": req.system or sys_card}] + ['''
if old_msgs in t and "sys_card" not in t:
    t = t.replace(old_msgs, new_msgs, 1)

p.write_text(t, encoding="utf-8")
compile(t, str(p), "exec")
print("patched OK")
print("keys:", re.findall(r'\("([^"]+)", \{', new_block))

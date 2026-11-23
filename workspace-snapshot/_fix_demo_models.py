#!/usr/bin/env python3
from pathlib import Path
import re

p = Path("/home/bysx/nayeli-demo/app.py")
bak = Path("/home/bysx/nayeli-demo/app.py.bak_dualchat")
if bak.exists():
    t = bak.read_text(encoding="utf-8")
else:
    t = p.read_text(encoding="utf-8")

# Replace entire MODELS = OrderedDict([...]) block start through closing ])
# Find MODELS assignment
m = re.search(r"MODELS = OrderedDict\(\s*\[", t)
if not m:
    raise SystemExit("MODELS not found")
start = m.start()
# find matching close: first `]\n)` after start at MODELS level — naive: find `]\n)` after "base"
end_m = re.search(r"\n    \]\n\)\n", t[start:])
if not end_m:
    raise SystemExit("MODELS end not found")
end = start + end_m.end()

new_block = '''MODELS = OrderedDict(
    [
        ("v1d", {"label": "sft-v1d（日常最高 · 7.21）", "path": Path(os.environ.get("MODEL_V1D", CHAT / "outputs/en-sft-v1d-merged")),
                 "note": "判官打分精选 15k，从 v1b 续训；日常榜最高"}),
        ("intimate-v4", {"label": "intimate-v4（床上最好 · 7.17 / P4P7 7.40）", "path": Path(os.environ.get("MODEL_INTIMATE_V4", CHAT / "outputs/en-sft-intimate-v4-agentloom-merged")),
                         "note": "intimate v4 agentloom LoRA merge；床上/P4P7 最好"}),
        ("orpo", {"label": "orpo（ORPO · SOTA 方法）", "path": Path(os.environ.get("MODEL_ORPO", CHAT / "outputs/en-orpo-merged")),
                  "note": "ORPO 单阶段偏好优化 + 强对比对 + HAL sigma-gap 过滤；131 对，3 epoch",
                  "sota": True}),
        ("rest", {"label": "rest-v1（ReST 拒绝采样）", "path": Path(os.environ.get("MODEL_REST", CHAT / "outputs/en-rest-v1-merged")),
                  "note": "每 prompt 采 6 条 → 判官选 1 → 回炉 SFT；SOTA 方法，但继承旧策略",
                  "sota": True}),
        ("dpo", {"label": "dpo-human（DPO）", "path": Path(os.environ.get("MODEL_DPO", CHAT / "outputs/en-dpo-human-merged")),
                 "note": "100 对人工偏好 DPO，起点 v1b；判官与人类一致率仅 50%"}),
        ("dpo-contrast", {"label": "dpo-contrast（DPO 强对比）", "path": Path(os.environ.get("MODEL_DPO_CONTRAST", CHAT / "outputs/en-dpo-contrast-merged")),
                          "note": "gold vs 模型输出，131 对强对比 DPO"}),
        ("v1b", {"label": "sft-v1b（基线）", "path": Path(os.environ.get("MODEL_V1B", CHAT / "outputs/en-sft-v1b-merged")),
                 "note": "18 场景，无拒绝、无异地，新人设卡；空输出 9.5%"}),
        ("v1c", {"label": "sft-v1c（规则注入）", "path": Path(os.environ.get("MODEL_V1C", CHAT / "outputs/en-sft-v1c-merged")),
                 "note": "v1b + 规则注入；规则没被遵守，空输出 43%"}),
        ("base", {"label": "base（未微调基线）", "path": Path(os.environ.get("MODEL_BASE", CHAT / "models/MiniCPM5-1B")),
                  "note": "MiniCPM5-1B 原样，客服口吻，用于对照"}),
    ]
)
'''

p.write_text(t[:start] + new_block + t[end:], encoding="utf-8")
# syntax check
compile(p.read_text(encoding="utf-8"), str(p), "exec")
print("MODELS rewritten OK")
print("keys:", re.findall(r'\("([^"]+)", \{', new_block))

#!/usr/bin/env python3
"""messages JSONL → agentloom sample JSONL（intimate judges 可用）。"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def convert_row(o: dict, idx: int) -> dict:
    msgs = o.get("messages") or []
    meta = dict(o.get("meta") or {})
    system = next((m.get("content") or "" for m in msgs if m.get("role") == "system"), "")
    dialog = [m for m in msgs if m.get("role") in ("user", "assistant")]
    if not dialog or dialog[-1].get("role") != "assistant":
        raise ValueError(f"row {idx}: missing trailing assistant")
    gold = (dialog[-1].get("content") or "").strip()
    prior = dialog[:-1]
    if not prior or prior[-1].get("role") != "user":
        raise ValueError(f"row {idx}: missing user before assistant")
    user = (prior[-1].get("content") or "").strip()
    history = [{"role": m["role"], "text": (m.get("content") or "").strip()} for m in prior[:-1]]
    phase = meta.get("phase", "?")
    uid = str(meta.get("uid") or f"intimate-test-{phase}-{idx:04d}")
    persona = {
        "name": "Nayeli",
        "relation": "girlfriend",
        "phase": phase,
        "traits": ["feeling-first", "in-scene", "English", "silicone-doll body"],
        "system_excerpt": system[:400],
    }
    return {
        "uid": uid,
        "split": "test",
        "task": "intimate.couple_chat",
        "input": {"user": user, "persona": persona, "history": history},
        "expected": {"answer": gold, "persona": persona},
        "golden": {"final": gold, "tool_calls": []},  # 默认金标；有模型预测时会被覆盖
        "meta": {**meta, "source_row": idx, "has_system": bool(system)},
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--preds", default="", help="可选：uid\\tanswer 或 JSONL {uid,answer}")
    args = ap.parse_args()
    preds: dict[str, str] = {}
    if args.preds:
        for line in Path(args.preds).read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            if line.startswith("{"):
                o = json.loads(line)
                preds[str(o["uid"])] = str(o.get("answer") or o.get("pred") or "")
            else:
                uid, _, ans = line.partition("\t")
                preds[uid] = ans
    n = n_pred = 0
    with Path(args.out).open("w", encoding="utf-8") as fout:
        for idx, line in enumerate(Path(args.src).open(encoding="utf-8")):
            row = convert_row(json.loads(line), idx)
            if row["uid"] in preds and preds[row["uid"]].strip():
                row["golden"]["final"] = preds[row["uid"]].strip()
                row["meta"]["pred_source"] = "model"
                n_pred += 1
            else:
                row["meta"]["pred_source"] = "gold"
            fout.write(json.dumps(row, ensure_ascii=False) + "\n")
            n += 1
    print(json.dumps({"rows": n, "with_model_pred": n_pred, "out": args.out}, ensure_ascii=False))


if __name__ == "__main__":
    main()

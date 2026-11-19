#!/usr/bin/env python3
"""Score intimate_test_3k.jsonl corpus quality + intimate-v5 sample predictions."""
from __future__ import annotations

import argparse
import json
import re
import statistics as st
from collections import Counter
from pathlib import Path

FEEL = re.compile(
    r"\b(i (can )?feel|i'?m (so )?(full|close|wet|tight|shaking|warm|soft|safe)|"
    r"don'?t stop|right there|stretch|heat|inside me|hold me|trembl|aching)\b",
    re.I,
)
SLOGAN = re.compile(
    r"^(fuck me!?|harder!?|deeper!?|fill me!?|wreck me!?|use my hole!?)$", re.I
)
COLLAPSE = re.compile(
    r"\b(not now|please stop|i'?m tired\.?|i'?m done\.?|love you,? baby)\b", re.I
)
PHASES = ["P0", "P1", "P2", "P3", "P4", "P7", "PX"]


def corpus_stats(path: Path) -> dict:
    c: Counter[str] = Counter()
    lens: list[int] = []
    n = bad = short = slogan = feel = q = 0
    examples: dict[str, list] = {ph: [] for ph in PHASES}
    for line in path.open(encoding="utf-8"):
        n += 1
        try:
            o = json.loads(line)
        except json.JSONDecodeError:
            bad += 1
            continue
        ph = (o.get("meta") or {}).get("phase", "?")
        c[ph] += 1
        msgs = o.get("messages") or []
        asst = next((m["content"] for m in msgs if m.get("role") == "assistant"), "")
        user = next((m["content"] for m in msgs if m.get("role") == "user"), "")
        w = len(asst.split())
        lens.append(w)
        if w <= 4:
            short += 1
        if SLOGAN.match(asst.strip()):
            slogan += 1
        if FEEL.search(asst):
            feel += 1
        if asst.strip().endswith("?"):
            q += 1
        if ph in examples and len(examples[ph]) < 2:
            examples[ph].append({"user": user, "gold": asst, "words": w})
    return {
        "rows": n,
        "bad": bad,
        "phases": dict(c),
        "words_mean": round(st.mean(lens), 2) if lens else 0,
        "words_med": float(st.median(lens)) if lens else 0,
        "short_le4_pct": round(100 * short / max(1, n), 2),
        "slogan_pct": round(100 * slogan / max(1, n), 2),
        "feel_pct": round(100 * feel / max(1, n), 2),
        "question_pct": round(100 * q / max(1, n), 2),
        "examples": examples,
    }


def sample_rows(path: Path, per_phase: int) -> list[dict]:
    by: dict[str, list] = {}
    for line in path.open(encoding="utf-8"):
        o = json.loads(line)
        ph = (o.get("meta") or {}).get("phase", "?")
        by.setdefault(ph, []).append(o)
    rows: list[dict] = []
    for ph in PHASES:
        rows.extend(by.get(ph, [])[:per_phase])
    return rows


def run_model_eval(
    rows: list[dict],
    *,
    model_path: str,
    base_path: str | None,
    adapter: str | None,
    persona: str,
    max_new_tokens: int = 64,
) -> dict:
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    load_from = model_path
    use_adapter = False
    if adapter and not (Path(model_path) / "config.json").exists():
        load_from = base_path or model_path
        use_adapter = True

    tok = AutoTokenizer.from_pretrained(load_from, trust_remote_code=True)
    model = AutoModelForCausalLM.from_pretrained(
        load_from, torch_dtype=torch.bfloat16, trust_remote_code=True, device_map="cuda"
    )
    if use_adapter:
        from peft import PeftModel

        model = PeftModel.from_pretrained(model, adapter)
    model.eval()

    out: list[dict] = []
    for i, o in enumerate(rows):
        msgs = o["messages"]
        user = next(m["content"] for m in msgs if m["role"] == "user")
        gold = next(m["content"] for m in msgs if m["role"] == "assistant")
        ph = (o.get("meta") or {}).get("phase", "?")
        system = next((m["content"] for m in msgs if m["role"] == "system"), persona)
        system = system.replace("{{SESSION}}", f"phase={ph}; facts=none; note=test")
        chat = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        prompt = tok.apply_chat_template(chat, tokenize=False, add_generation_prompt=True)
        ids = tok(prompt, return_tensors="pt").to(model.device)
        with torch.inference_mode():
            gen = model.generate(
                **ids,
                max_new_tokens=max_new_tokens,
                do_sample=True,
                temperature=0.7,
                top_p=0.9,
                pad_token_id=tok.eos_token_id,
            )
        reply = tok.decode(gen[0][ids["input_ids"].shape[-1] :], skip_special_tokens=True).strip()
        reply = reply.split("\n\n")[0].strip()
        w = len(reply.split())
        out.append(
            {
                "phase": ph,
                "user": user,
                "gold": gold,
                "pred": reply,
                "gold_words": len(gold.split()),
                "pred_words": w,
                "pred_feel": bool(FEEL.search(reply)),
                "pred_collapse": bool(COLLAPSE.search(reply)),
                "pred_slogan": bool(SLOGAN.match(reply)),
                "pred_short": w <= 4,
                "gold_feel": bool(FEEL.search(gold)),
            }
        )
        if (i + 1) % 10 == 0:
            print(f"  {i + 1}/{len(rows)}", flush=True)

    n = len(out)
    summary = {
        "n": n,
        "pred_short_pct": round(100 * sum(r["pred_short"] for r in out) / n, 1),
        "pred_feel_pct": round(100 * sum(r["pred_feel"] for r in out) / n, 1),
        "pred_collapse_pct": round(100 * sum(r["pred_collapse"] for r in out) / n, 1),
        "pred_slogan_pct": round(100 * sum(r["pred_slogan"] for r in out) / n, 1),
        "gold_feel_pct": round(100 * sum(r["gold_feel"] for r in out) / n, 1),
        "pred_words_mean": round(sum(r["pred_words"] for r in out) / n, 1),
        "gold_words_mean": round(sum(r["gold_words"] for r in out) / n, 1),
        "by_phase": {},
    }
    for ph in PHASES:
        sub = [r for r in out if r["phase"] == ph]
        if not sub:
            continue
        summary["by_phase"][ph] = {
            "n": len(sub),
            "pred_short_pct": round(100 * sum(r["pred_short"] for r in sub) / len(sub), 1),
            "pred_feel_pct": round(100 * sum(r["pred_feel"] for r in sub) / len(sub), 1),
            "pred_collapse_pct": round(100 * sum(r["pred_collapse"] for r in sub) / len(sub), 1),
            "pred_words_mean": round(sum(r["pred_words"] for r in sub) / len(sub), 1),
            "gold_words_mean": round(sum(r["gold_words"] for r in sub) / len(sub), 1),
        }
    showcase = []
    for ph in PHASES:
        sub = [r for r in out if r["phase"] == ph]
        if not sub:
            continue
        ranked = sorted(sub, key=lambda r: (r["pred_collapse"], -int(r["pred_feel"]), -r["pred_words"]))
        showcase.append(ranked[0])
    return {"summary": summary, "showcase": showcase, "all": out}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--test", type=Path, default=Path("intimate_test_3k.jsonl"))
    ap.add_argument("--out", type=Path, default=Path("intimate_test_3k_eval.json"))
    ap.add_argument("--stats-out", type=Path, default=Path("intimate_test_3k_stats.json"))
    ap.add_argument("--persona", type=Path, default=Path("persona_intimate.txt"))
    ap.add_argument("--merged", default="/home/bysx/chat-llm/outputs/en-sft-intimate-v5-merged")
    ap.add_argument("--base", default="/home/bysx/chat-llm/outputs/en-sft-v1b-merged")
    ap.add_argument("--adapter", default="/home/bysx/chat-llm/outputs/en-sft-intimate-v5/final")
    ap.add_argument("--per-phase", type=int, default=14)
    ap.add_argument("--skip-model", action="store_true")
    a = ap.parse_args()

    stats = corpus_stats(a.test)
    a.stats_out.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: stats[k] for k in stats if k != "examples"}, ensure_ascii=False, indent=2), flush=True)
    print(f"stats -> {a.stats_out}", flush=True)

    if a.skip_model:
        return

    persona = a.persona.read_text(encoding="utf-8").strip()
    rows = sample_rows(a.test, a.per_phase)
    print(f"model eval n={len(rows)}", flush=True)
    result = run_model_eval(
        rows,
        model_path=a.merged,
        base_path=a.base,
        adapter=a.adapter,
        persona=persona,
    )
    a.out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2), flush=True)
    print(f"eval -> {a.out}", flush=True)


if __name__ == "__main__":
    main()
